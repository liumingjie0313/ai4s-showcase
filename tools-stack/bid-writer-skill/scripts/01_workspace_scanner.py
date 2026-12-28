#!/usr/bin/env python3
"""扫描投标工作区、绑定用户声明的角色，并识别可编辑模板中的留空位置。

设计约束：
* 文件角色只采用用户明确声明，不根据文件名擅自猜测。
* PDF 截取只渲染指定页；DOCX 留空位置由 OOXML 文本节点识别，坐标可回查。
* 扫描过程不改写用户资料，输出只有一个 JSON 索引（以及可选的模板页图像/图像 DOCX）。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import mimetypes
import os
import re
import sys
import zipfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable
from xml.etree import ElementTree as ET

from lxml import etree


SKILL_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_KB = SKILL_ROOT / "knowledge_base"
W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
NS = {"w": W_NS}
ALLOWED_ROLES = (
    "template",
    "requirements",
    "historical_bid",
    "lawyer_material",
    "firm_asset",
    "reference",
    "output",
)
SKIP_DIRS = {
    ".git",
    ".hg",
    ".svn",
    ".tmp",
    "__pycache__",
    "node_modules",
    ".venv",
    "venv",
    ".bidwork",
}
TEXT_OCR_LIMIT = 12000

PLACEHOLDER_PATTERNS = (
    ("curly_field", re.compile(r"\{\{\s*([^{}\r\n]{1,60}?)\s*\}\}")),
    (
        "explicit_bracket",
        re.compile(r"【\s*(?:待填写|待填|填写|待补充|待定)\s*[:：]?\s*([^】\r\n]{0,60})】"),
    ),
    ("double_bracket_field", re.compile(r"\[\[\s*([^\[\]\r\n]{1,60}?)\s*\]\]")),
    ("underline_blank", re.compile(r"[_＿]{2,}")),
    ("paren_blank", re.compile(r"[（(]\s*[）)]")),
    ("square_blank", re.compile(r"\[\s*\]")),
    ("lenticular_blank", re.compile(r"【\s*】")),
)
AGGRESSIVE_BRACKET_PATTERN = (
    "explicit_hint",
    re.compile(r"[（(【\[]\s*(?:请填写|请补全|待填|待定|留空)\s*[）)】\]]"),
)
LABEL_RE = re.compile(r"([\u4e00-\u9fffA-Za-z0-9][\u4e00-\u9fffA-Za-z0-9/／、（）()·\- ]{1,28})[：:]\s*$")


def utc_now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def json_write(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".writing")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    os.replace(temporary, path)


def canonical(path: Path) -> Path:
    return path.expanduser().resolve()


def is_within(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def iter_workspace_files(workspace: Path, excluded: set[Path]) -> Iterable[Path]:
    for current, dirnames, filenames in os.walk(workspace, followlinks=False):
        current_path = Path(current)
        kept_dirs: list[str] = []
        for name in sorted(dirnames):
            candidate = current_path / name
            if name in SKIP_DIRS or name.startswith(".~lock.") or candidate.is_symlink():
                continue
            if any(is_within(candidate.resolve(), item) for item in excluded):
                continue
            kept_dirs.append(name)
        dirnames[:] = kept_dirs
        for filename in sorted(filenames):
            file_path = current_path / filename
            if file_path.is_symlink() or filename == ".DS_Store" or filename.startswith("~$"):
                continue
            if any(is_within(file_path.resolve(), item) for item in excluded):
                continue
            yield file_path


def parse_bindings(
    raw_bindings: list[str], workspace: Path, allow_external: bool
) -> tuple[list[dict[str, Any]], list[str]]:
    bindings: list[dict[str, Any]] = []
    errors: list[str] = []
    for raw in raw_bindings:
        if "=" not in raw:
            errors.append(f"绑定格式错误（应为 role=路径）：{raw}")
            continue
        role, raw_path = raw.split("=", 1)
        role = role.strip()
        if role not in ALLOWED_ROLES:
            errors.append(f"未知角色 {role!r}；可用角色：{', '.join(ALLOWED_ROLES)}")
            continue
        candidate = Path(raw_path).expanduser()
        if not candidate.is_absolute():
            candidate = workspace / candidate
        resolved = candidate.resolve()
        if not resolved.exists():
            errors.append(f"绑定路径不存在：{raw_path}")
            continue
        if not allow_external and not is_within(resolved, workspace):
            errors.append(f"绑定路径位于工作区外；如确需绑定，请加 --allow-external-bind：{raw_path}")
            continue
        bindings.append(
            {
                "role": role,
                "path": str(resolved),
                "workspace_relative": (
                    resolved.relative_to(workspace).as_posix()
                    if is_within(resolved, workspace)
                    else None
                ),
                "is_directory": resolved.is_dir(),
            }
        )
    return bindings, errors


def _docx_stats(path: Path) -> dict[str, Any]:
    result: dict[str, Any] = {"format": "docx", "warnings": []}
    try:
        with zipfile.ZipFile(path) as archive:
            names = archive.namelist()
            media = [
                item
                for item in archive.infolist()
                if item.filename.startswith("word/media/") and not item.is_dir()
            ]
            result["media_count"] = len(media)
            result["media_uncompressed_bytes"] = sum(item.file_size for item in media)
            result["has_macros"] = "word/vbaProject.bin" in names
            if "word/vbaProject.bin" in names:
                result["warnings"].append("检测到宏工程；批量 XML 改写不会执行宏，建议先另存为 .docx。")
            with archive.open("word/document.xml") as document_handle:
                tree = etree.parse(document_handle)
            text_nodes = tree.xpath("//w:body//w:t", namespaces=NS)
            result["text_characters"] = sum(len(node.text or "") for node in text_nodes)
            result["table_count"] = len(tree.xpath("//w:body//w:tbl", namespaces=NS))
            result["paragraph_count"] = len(tree.xpath("//w:body//w:p", namespaces=NS))
    except (zipfile.BadZipFile, KeyError, etree.XMLSyntaxError, OSError) as exc:
        result["error"] = f"DOCX 结构无法读取：{exc}"
    return result


def _pdf_stats(path: Path, text_limit: int = 0) -> dict[str, Any]:
    result: dict[str, Any] = {"format": "pdf", "warnings": []}
    try:
        import fitz

        with fitz.open(path) as document:
            if document.needs_pass:
                result["error"] = "PDF 已加密，需先输入密码解密。"
                return result
            result["page_count"] = document.page_count
            result["title"] = (document.metadata or {}).get("title", "")
            if text_limit:
                samples: list[dict[str, Any]] = []
                remaining = text_limit
                for page_number in range(document.page_count):
                    if remaining <= 0:
                        break
                    text = document.load_page(page_number).get_text("text").strip()
                    sample = text[:remaining]
                    if sample:
                        samples.append({"page": page_number + 1, "text": sample})
                        remaining -= len(sample)
                result["text_sample"] = samples
    except Exception as exc:
        result["error"] = f"PDF 结构无法读取：{exc}"
    return result


def _image_stats(path: Path) -> dict[str, Any]:
    result: dict[str, Any] = {"format": "image", "warnings": []}
    try:
        from PIL import Image

        with Image.open(path) as image:
            result.update(
                {
                    "width": image.width,
                    "height": image.height,
                    "image_mode": image.mode,
                    "image_format": image.format,
                    "dpi": list(image.info["dpi"]) if "dpi" in image.info else None,
                }
            )
            frame_count = getattr(image, "n_frames", 1)
            if frame_count > 1:
                result["frame_count"] = frame_count
    except Exception as exc:
        result["error"] = f"图片无法读取：{exc}"
    return result


def describe_file(path: Path, workspace: Path) -> dict[str, Any]:
    suffix = path.suffix.lower()
    stat = path.stat()
    entry: dict[str, Any] = {
        "path": str(path.resolve()),
        "workspace_relative": path.resolve().relative_to(workspace).as_posix(),
        "name": path.name,
        "extension": suffix,
        "mime_type": mimetypes.guess_type(path.name)[0] or "application/octet-stream",
        "bytes": stat.st_size,
        "sha256": sha256_file(path),
        "modified_at": datetime.fromtimestamp(stat.st_mtime).astimezone().isoformat(timespec="seconds"),
        "roles": [],
    }
    if suffix == ".docx":
        entry.update(_docx_stats(path))
    elif suffix == ".docm":
        entry.update(_docx_stats(path))
        entry["format"] = "docm"
    elif suffix == ".pdf":
        entry.update(_pdf_stats(path))
    elif suffix in {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp"}:
        entry.update(_image_stats(path))
    elif suffix in {".xlsx", ".xlsm", ".pptx", ".doc", ".wps"}:
        entry["format"] = suffix.lstrip(".")
        entry["warnings"] = [
            "该格式无法由内置 XML 编辑器原位保留样式填充；请转换/另存为 .docx 后用于模板构建。"
        ]
    else:
        entry["format"] = suffix.lstrip(".") or "unknown"
    return entry


def paragraph_nodes_with_locations(body: etree._Element) -> list[tuple[etree._Element, str]]:
    """按文档流递归枚举正文、表格单元格内的段落，位置键与 04 脚本保持一致。"""

    records: list[tuple[etree._Element, str]] = []

    def visit(container: etree._Element, path: str) -> None:
        paragraph_index = 0
        table_index = 0
        for child in container:
            local = etree.QName(child).localname
            if local == "p":
                records.append((child, f"{path}/p[{paragraph_index}]"))
                paragraph_index += 1
            elif local == "tbl":
                table_path = f"{path}/tbl[{table_index}]"
                for row_index, row in enumerate(child.findall(f"{{{W_NS}}}tr")):
                    for cell_index, cell in enumerate(row.findall(f"{{{W_NS}}}tc")):
                        visit(cell, f"{table_path}/tr[{row_index}]/tc[{cell_index}]")
                table_index += 1

    visit(body, "body")
    return records


def text_segments(paragraph: etree._Element) -> tuple[str, list[tuple[etree._Element, int, int]]]:
    segments: list[tuple[etree._Element, int, int]] = []
    pieces: list[str] = []
    offset = 0
    for node in paragraph.xpath(".//w:t", namespaces=NS):
        text = node.text or ""
        if not text:
            continue
        segments.append((node, offset, offset + len(text)))
        pieces.append(text)
        offset += len(text)
    return "".join(pieces), segments


def _label_before(text: str, start: int) -> str:
    prefix = text[max(0, start - 42) : start]
    match = LABEL_RE.search(prefix)
    return re.sub(r"\s+", " ", match.group(1)).strip() if match else ""


def find_slots_in_paragraph(
    paragraph: etree._Element, location: str, aggressive_brackets: bool = False
) -> list[dict[str, Any]]:
    text, segments = text_segments(paragraph)
    if not text:
        return []
    candidates: list[dict[str, Any]] = []
    patterns = list(PLACEHOLDER_PATTERNS)
    if aggressive_brackets:
        patterns.append(AGGRESSIVE_BRACKET_PATTERN)
    for kind, pattern in patterns:
        for match in pattern.finditer(text):
            candidates.append(
                {
                    "kind": kind,
                    "start": match.start(),
                    "end": match.end(),
                    "marker": match.group(0),
                    "key": (match.group(1).strip() if match.lastindex else ""),
                }
            )
    candidates.sort(key=lambda item: (item["start"], -(item["end"] - item["start"])))
    accepted: list[dict[str, Any]] = []
    occupied_until = -1
    for candidate in candidates:
        if candidate["start"] < occupied_until:
            continue
        slot_hash = hashlib.sha1(
            f"{location}|{candidate['start']}|{candidate['end']}|{candidate['kind']}|{candidate['marker']}".encode(
                "utf-8"
            )
        ).hexdigest()[:14]
        node_spans = [
            {
                "text_node_index": segments.index(next(seg for seg in segments if seg[0] is node)),
                "start": max(candidate["start"], begin) - begin,
                "end": min(candidate["end"], end) - begin,
            }
            for node, begin, end in segments
            if begin < candidate["end"] and end > candidate["start"]
        ]
        accepted.append(
            {
                "slot_id": f"slot_{slot_hash}",
                "location": location,
                "kind": candidate["kind"],
                "key": candidate["key"] or None,
                "label": _label_before(text, candidate["start"]) or None,
                "marker": candidate["marker"],
                "char_start": candidate["start"],
                "char_end": candidate["end"],
                "text_node_spans": node_spans,
                "context": text[max(0, candidate["start"] - 24) : min(len(text), candidate["end"] + 24)],
            }
        )
        occupied_until = candidate["end"]
    return accepted


def scan_docx_slots(path: Path, aggressive_brackets: bool) -> tuple[list[dict[str, Any]], list[str]]:
    slots: list[dict[str, Any]] = []
    warnings: list[str] = []
    try:
        with zipfile.ZipFile(path) as archive:
            root = etree.fromstring(archive.read("word/document.xml"))
    except Exception as exc:
        return slots, [f"未能读取 DOCX 正文：{exc}"]
    body = root.find(f"{{{W_NS}}}body")
    if body is None:
        return slots, ["DOCX 缺少 w:body。"]
    for paragraph, location in paragraph_nodes_with_locations(body):
        for slot in find_slots_in_paragraph(paragraph, location, aggressive_brackets):
            slot["source_docx"] = str(path)
            slots.append(slot)
    if not slots:
        warnings.append("未识别到留空符。下划线至少需连续两个字符；也可用 {{字段}} 明确标注。")
    return slots, warnings


def scan_pdf_page_slots(page: Any) -> list[dict[str, Any]]:
    text = page.get_text("text")
    slots: list[dict[str, Any]] = []
    for kind, pattern in PLACEHOLDER_PATTERNS:
        for match in pattern.finditer(text):
            marker = match.group(0)
            rects = page.search_for(marker, quads=False)
            slots.append(
                {
                    "kind": kind,
                    "key": (match.group(1).strip() if match.lastindex else "") or None,
                    "label": _label_before(text, match.start()) or None,
                    "marker": marker,
                    "bbox": [round(value, 2) for value in rects[0]] if rects else None,
                    "context": text[max(0, match.start() - 28) : min(len(text), match.end() + 28)].replace(
                        "\n", " "
                    ),
                    "editable": False,
                }
            )
    return sorted(slots, key=lambda item: (item["bbox"][1], item["bbox"][0]) if item["bbox"] else (0, 0))


def render_pdf_template(
    pdf_path: Path,
    start_page: int,
    end_page: int | None,
    output_dir: Path,
    dpi: int,
    make_docx: bool,
) -> dict[str, Any]:
    import fitz

    output_dir.mkdir(parents=True, exist_ok=True)
    pages: list[dict[str, Any]] = []
    with fitz.open(pdf_path) as document:
        if document.needs_pass:
            raise ValueError("PDF 已加密，无法截取模板页。")
        final_page = end_page or document.page_count
        if start_page < 1 or final_page > document.page_count or start_page > final_page:
            raise ValueError(
                f"页范围无效：请求 {start_page}-{final_page}，文档共 {document.page_count} 页。"
            )
        matrix = fitz.Matrix(dpi / 72.0, dpi / 72.0)
        for page_number in range(start_page, final_page + 1):
            page = document.load_page(page_number - 1)
            pixmap = page.get_pixmap(matrix=matrix, alpha=False, colorspace=fitz.csRGB)
            image_path = output_dir / f"template-page-{page_number:04d}.png"
            pixmap.save(image_path)
            text = page.get_text("text")
            if len(text) > TEXT_OCR_LIMIT:
                text = text[:TEXT_OCR_LIMIT]
            pages.append(
                {
                    "source_page": page_number,
                    "image": image_path.name,
                    "image_sha256": sha256_file(image_path),
                    "render_dpi": dpi,
                    "width_px": pixmap.width,
                    "height_px": pixmap.height,
                    "text_layer": text.strip(),
                    "needs_ocr": len(text.strip()) < 20,
                    "editable_slots": scan_pdf_page_slots(page),
                }
            )
    documentx_path: str | None = None
    if make_docx:
        try:
            from docx import Document
            from docx.enum.section import WD_SECTION
            from docx.shared import Cm

            rendered_doc = Document()
            section = rendered_doc.sections[0]
            usable_width = section.page_width - section.left_margin - section.right_margin
            for index, page_info in enumerate(pages):
                if index:
                    rendered_doc.add_section(WD_SECTION.NEW_PAGE)
                paragraph = rendered_doc.add_paragraph()
                paragraph.alignment = 1
                paragraph.add_run().add_picture(
                    str(output_dir / page_info["image"]), width=min(usable_width, Cm(17))
                )
            target = output_dir / "template-pages.docx"
            rendered_doc.save(target)
            documentx_path = target.name
        except Exception as exc:
            pages.append({"warning": f"模板图像 DOCX 未生成：{exc}"})
    result = {
        "source_pdf": str(pdf_path),
        "source_pdf_sha256": sha256_file(pdf_path),
        "start_page": start_page,
        "end_page": end_page or len(pages),
        "render_dpi": dpi,
        "pages": pages,
        "image_docx": documentx_path,
        "note": "这是视觉截取件；图像化页面不能由 04 脚本原位改写。正式可编辑模板应提供 DOCX。",
    }
    json_write(output_dir / "template_pages.json", result)
    return result


def build_scan(args: argparse.Namespace) -> dict[str, Any]:
    workspace = canonical(Path(args.workspace))
    if not workspace.is_dir():
        raise ValueError(f"工作区不存在或不是目录：{workspace}")
    output = canonical(Path(args.output))
    bindings, binding_errors = parse_bindings(args.bind or [], workspace, args.allow_external_bind)
    if binding_errors:
        raise ValueError("\n".join(binding_errors))
    excluded: set[Path] = set()
    excluded.add(output)
    try:
        output.parent.relative_to(workspace)
    except ValueError:
        excluded.add(output.parent)
    else:
        if output.parent != workspace:
            excluded.add(output.parent)
    if args.template_output_dir:
        template_excluded = canonical(Path(args.template_output_dir))
        try:
            template_relative = template_excluded.relative_to(workspace)
        except ValueError:
            template_relative = None
        else:
            if template_relative is not None and template_excluded != workspace:
                excluded.add(template_excluded)
    if args.exclude:
        excluded.update(canonical(Path(item)) for item in args.exclude)
    inventory = [describe_file(path, workspace) for path in iter_workspace_files(workspace, excluded)]
    role_counts: Counter[str] = Counter()
    for binding in bindings:
        bound_path = Path(binding["path"])
        for item in inventory:
            item_path = Path(item["path"])
            applies = item_path == bound_path or (
                bound_path.is_dir() and is_within(item_path, bound_path)
            )
            if applies:
                if binding["role"] not in item["roles"]:
                    item["roles"].append(binding["role"])
                role_counts[binding["role"]] += 1
    template_slots: list[dict[str, Any]] = []
    template_warnings: list[str] = []
    for item in inventory:
        if "template" in item["roles"] and Path(item["path"]).suffix.lower() == ".docx":
            slots, warnings = scan_docx_slots(Path(item["path"]), args.aggressive_brackets)
            template_slots.extend(slots)
            template_warnings.extend(f"{item['name']}：{warning}" for warning in warnings)
    result: dict[str, Any] = {
        "schema_version": 1,
        "generated_at": utc_now(),
        "workspace": str(workspace),
        "role_policy": "仅采用 --bind role=路径 的用户声明；未绑定文件 roles 为空。",
        "bindings": bindings,
        "role_counts": dict(role_counts),
        "inventory": inventory,
        "template_slots": template_slots,
        "template_source_docx": args.template_source or next(
            (
                item["path"]
                for item in inventory
                if "template" in item["roles"] and item["extension"] in {".docx", ".docm"}
            ),
            None,
        ),
        "warnings": template_warnings,
    }
    if args.template_pdf:
        pdf_path = canonical(Path(args.template_pdf))
        if not pdf_path.is_file():
            raise ValueError(f"模板 PDF 不存在：{pdf_path}")
        if args.start_page is None:
            raise ValueError("使用 --template-pdf 时必须同时指定 --start-page（从 1 开始）。")
        template_dir = canonical(Path(args.template_output_dir)) if args.template_output_dir else output.parent / "template_pages"
        result["pdf_template"] = render_pdf_template(
            pdf_path,
            args.start_page,
            args.end_page,
            template_dir,
            max(72, min(args.dpi, 400)),
            args.make_template_docx,
        )
    elif args.start_page is not None and not args.template_pdf:
        raise ValueError("--start-page 只能与 --template-pdf 一起使用。")
    return result


def create_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="扫描标书工作区、按用户声明绑定角色、识别 DOCX 留空符并按需截取 PDF 模板页。"
    )
    parser.add_argument("--workspace", required=True, help="工作区目录；所有相对绑定路径以它为基准")
    parser.add_argument("--output", default="scan.json", help="扫描索引 JSON 输出路径（默认 scan.json）")
    parser.add_argument(
        "--bind",
        action="append",
        metavar="ROLE=PATH",
        help="声明文件/目录角色，可重复；角色见 --help 上方说明或 README",
    )
    parser.add_argument("--allow-external-bind", action="store_true", help="允许绑定工作区外路径")
    parser.add_argument("--exclude", action="append", help="额外排除目录，可重复")
    parser.add_argument(
        "--template-pdf",
        help="需要截取模板页的 PDF；建议同时给对应可编辑 DOCX，PDF 图像页只作参照",
    )
    parser.add_argument("--template-source", help="template 角色对应、供 04 脚本使用的可编辑 DOCX 路径")
    parser.add_argument("--start-page", type=int, help="模板 PDF 起始页，1 起始、包含该页")
    parser.add_argument("--end-page", type=int, help="模板 PDF 结束页，包含该页；默认到末页")
    parser.add_argument("--template-output-dir", help="PDF 模板页与索引输出目录")
    parser.add_argument("--dpi", type=int, default=220, help="PDF 模板页渲染分辨率（72-400，默认 220）")
    parser.add_argument("--make-template-docx", action="store_true", help="把截取页另存为仅用于看版的图像 DOCX")
    parser.add_argument(
        "--aggressive-brackets",
        action="store_true",
        help="同时把“（请填写）/（待填）/（留空）”识别为括号留空",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = create_parser()
    args = parser.parse_args(argv)
    try:
        result = build_scan(args)
        json_write(canonical(Path(args.output)), result)
    except Exception as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2
    print(
        f"已扫描 {len(result['inventory'])} 个文件；绑定角色 {len(result['bindings'])} 项；"
        f"识别 DOCX 留空位置 {len(result['template_slots'])} 处。"
    )
    if "pdf_template" in result:
        print(
            f"已截取 PDF 第 {result['pdf_template']['start_page']}-"
            f"{result['pdf_template']['end_page']} 页，共 {len(result['pdf_template']['pages'])} 页图像。"
        )
    print(f"索引：{canonical(Path(args.output))}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
