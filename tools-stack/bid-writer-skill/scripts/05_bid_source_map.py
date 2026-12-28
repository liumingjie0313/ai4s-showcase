#!/usr/bin/env python3
"""把招标文件、投标要点、模板等资料转成可引用的 source map。

本脚本不替代法律判断，也不自动编造结论。它为后续 `bid_plan.yaml` 提供：
* 段落 / 表格单元格的稳定坐标；
* 标题层级与候选投标格式；
* 资格、评分、否决、报价、业绩等信号的原文摘录；
* 输入文件 SHA-256 与基础统计。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from docx import Document
from docx.table import Table
from docx.text.paragraph import Paragraph
from lxml import etree

try:
    import pymupdf as fitz
except Exception:  # pragma: no cover - 兼容旧 PyMuPDF
    import fitz  # type: ignore


W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
W = f"{{{W_NS}}}"
SUPPORTED_SUFFIXES = {".docx", ".pdf"}
SIGNAL_KEYWORDS = [
    "资格",
    "评分",
    "评标",
    "实质性",
    "否决",
    "废标",
    "最高限价",
    "控制价",
    "报价",
    "保证金",
    "服务期",
    "投标有效期",
    "截止时间",
    "业绩",
    "项目负责人",
    "人员配备",
    "承诺",
    "格式",
    "签章",
    "盖章",
    "份数",
    "联合体",
    "分包",
    "澄清",
    "保密",
    "利益冲突",
]
FORM_HINT_RE = re.compile(
    r"投标文件格式|投标函|承诺函|承诺书|身份证明|授权委托书|资格审查|实施方案|格式[一二三四五六七八九十0-9]*$"
)


def utc_now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def norm(text: str, limit: int | None = None) -> str:
    value = re.sub(r"\s+", " ", text or "").strip()
    if limit is not None and len(value) > limit:
        return value[:limit] + "…"
    return value


def node_text(element: Any) -> str:
    return "".join(node.text or "" for node in element.iter(f"{W}t"))


def paragraph_style_name(paragraph: Paragraph) -> str:
    try:
        return paragraph.style.name if paragraph.style is not None else ""
    except Exception:
        return ""


def paragraph_outline_level(paragraph: Paragraph, style_name: str) -> int | None:
    ppr = paragraph._p.find(f"{W}pPr")
    if ppr is not None:
        outline = ppr.find(f"{W}outlineLvl")
        if outline is not None and str(outline.get(f"{W}val", "")).isdigit():
            return int(outline.get(f"{W}val")) + 1
    match = re.match(r"(?:Heading|标题)\s*([1-9])$", style_name.strip(), re.I)
    if match:
        return int(match.group(1))
    return None


def extract_docx(path: Path) -> dict[str, Any]:
    document = Document(path)
    blocks: list[dict[str, Any]] = []
    outline: list[dict[str, Any]] = []
    signals: list[dict[str, Any]] = []
    format_candidates: list[dict[str, Any]] = []
    table_catalog: list[dict[str, Any]] = []
    paragraph_index = 0
    table_index = 0
    heading_count = 0
    image_count = len(document.inline_shapes)

    def add_signal(location: str, text: str) -> None:
        plain = norm(text)
        if not plain:
            return
        matched = [keyword for keyword in SIGNAL_KEYWORDS if keyword in plain]
        if matched:
            signals.append(
                {
                    "location": location,
                    "keywords": matched,
                    "excerpt": norm(plain, 260),
                }
            )

    for child in document.element.body.iterchildren():
        local = etree.QName(child).localname
        if local == "p":
            paragraph = Paragraph(child, document._body)
            location = f"P{paragraph_index}"
            paragraph_index += 1
            text = paragraph.text.strip()
            textboxes = [
                norm(" ".join(part.text or "" for part in tx.iter(f"{W}t")))
                for tx in child.iter(f"{W}txbxContent")
            ]
            textboxes = [item for item in textboxes if item]
            combined = "\n".join([item for item in [text, *textboxes] if item])
            if not combined:
                continue
            style = paragraph_style_name(paragraph)
            level = paragraph_outline_level(paragraph, style)
            block = {
                "id": location,
                "kind": "paragraph",
                "style": style,
                "text": combined,
            }
            if level is not None:
                block["level"] = level
                heading_count += 1
                outline.append(
                    {
                        "location": location,
                        "level": level,
                        "style": style,
                        "text": norm(combined),
                    }
                )
                if FORM_HINT_RE.search(combined):
                    format_candidates.append(
                        {
                            "location": location,
                            "level": level,
                            "text": norm(combined),
                        }
                    )
            blocks.append(block)
            add_signal(location, combined)
        elif local == "tbl":
            table = Table(child, document._body)
            location = f"T{table_index}"
            table_index += 1
            grid: list[list[dict[str, Any]]] = []
            row_texts: list[str] = []
            for row_index, tr in enumerate(child.findall(f"{W}tr"), start=1):
                row: list[dict[str, Any]] = []
                for col_index, tc in enumerate(tr.findall(f"{W}tc"), start=1):
                    cell_text = norm(node_text(tc))
                    tcpr = tc.find(f"{W}tcPr")
                    span = 1
                    if tcpr is not None:
                        grid_span = tcpr.find(f"{W}gridSpan")
                        if grid_span is not None and str(grid_span.get(f"{W}val", "")).isdigit():
                            span = int(grid_span.get(f"{W}val"))
                    row.append(
                        {
                            "id": f"{location}R{row_index}C{col_index}",
                            "text": cell_text,
                            "grid_span": span,
                        }
                    )
                grid.append(row)
                row_text = " | ".join(cell["text"] for cell in row if cell["text"])
                if row_text:
                    row_texts.append(row_text)
                    add_signal(f"{location}R{row_index}", row_text)
            preview_rows = [
                [cell["text"] for cell in row]
                for row in grid[:2]
            ]
            block = {
                "id": location,
                "kind": "table",
                "rows": len(grid),
                "cols": max((len(row) for row in grid), default=0),
                "grid": grid,
            }
            blocks.append(block)
            table_catalog.append(
                {
                    "location": location,
                    "rows": len(grid),
                    "cols": max((len(row) for row in grid), default=0),
                    "preview_rows": preview_rows,
                }
            )

    return {
        "format": "docx",
        "stats": {
            "paragraphs": paragraph_index,
            "tables": table_index,
            "headings": heading_count,
            "inline_images": image_count,
            "nonempty_blocks": len(blocks),
        },
        "outline": outline,
        "format_candidates": format_candidates,
        "table_catalog": table_catalog,
        "signals": signals,
        "blocks": blocks,
    }


def extract_pdf(path: Path) -> dict[str, Any]:
    document = fitz.open(path)
    blocks: list[dict[str, Any]] = []
    signals: list[dict[str, Any]] = []
    total_chars = 0
    for page_number, page in enumerate(document, start=1):
        text = page.get_text("text") or ""
        total_chars += len(text)
        for line_number, raw in enumerate(text.splitlines(), start=1):
            plain = norm(raw)
            if not plain:
                continue
            location = f"PDF-P{page_number}-L{line_number}"
            blocks.append(
                {
                    "id": location,
                    "kind": "pdf_line",
                    "page": page_number,
                    "line": line_number,
                    "text": plain,
                }
            )
            matched = [keyword for keyword in SIGNAL_KEYWORDS if keyword in plain]
            if matched:
                signals.append(
                    {
                        "location": location,
                        "keywords": matched,
                        "excerpt": norm(plain, 260),
                    }
                )
    pages = len(document)
    document.close()
    return {
        "format": "pdf",
        "stats": {"pages": pages, "characters": total_chars, "nonempty_lines": len(blocks)},
        "outline": [],
        "format_candidates": [],
        "table_catalog": [],
        "signals": signals,
        "blocks": blocks,
    }


def expand_binding(role: str, raw_path: str) -> tuple[list[tuple[Path, str]], list[dict[str, Any]]]:
    path = Path(raw_path).expanduser().resolve()
    if not path.exists():
        raise FileNotFoundError(f"绑定路径不存在：{path}")
    candidates: list[Path] = []
    skipped: list[dict[str, Any]] = []
    if path.is_dir():
        for item in sorted(path.rglob("*")):
            if not item.is_file() or item.name.startswith("~$") or item.name.startswith("."):
                continue
            if item.suffix.lower() in SUPPORTED_SUFFIXES:
                candidates.append(item)
            else:
                skipped.append(
                    {
                        "role": role,
                        "path": str(item),
                        "reason": f"暂不支持的格式：{item.suffix or '无后缀'}",
                    }
                )
    elif path.suffix.lower() in SUPPORTED_SUFFIXES:
        candidates.append(path)
    else:
        skipped.append(
            {
                "role": role,
                "path": str(path),
                "reason": f"暂不支持的格式：{path.suffix or '无后缀'}；请先转换为 DOCX 或 PDF。",
            }
        )
    return [(path, role) for path in candidates], skipped


def build_source_map(bindings: list[str]) -> dict[str, Any]:
    documents: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    sequence = 0
    for binding in bindings:
        if "=" not in binding:
            raise ValueError(f"--bind 必须是 ROLE=PATH：{binding!r}")
        role, raw_path = binding.split("=", 1)
        role = role.strip()
        if not role:
            raise ValueError(f"--bind 缺少角色：{binding!r}")
        candidates, ignored = expand_binding(role, raw_path)
        skipped.extend(ignored)
        for path, item_role in candidates:
            sequence += 1
            payload = extract_docx(path) if path.suffix.lower() == ".docx" else extract_pdf(path)
            documents.append(
                {
                    "id": f"{item_role}_{sequence:02d}",
                    "role": item_role,
                    "name": path.name,
                    "path": str(path),
                    "sha256": sha256_file(path),
                    **payload,
                }
            )
    return {
        "schema_version": 1,
        "generated_at": utc_now(),
        "policy": "source map 仅提供带坐标的原文与统计，不替代律师对资格、评分、报价和格式的判断。",
        "documents": documents,
        "skipped": skipped,
    }


def render_markdown(source_map: dict[str, Any]) -> str:
    lines = [
        "# 标书资料 source map",
        "",
        f"- 生成时间：{source_map['generated_at']}",
        f"- 文件数：{len(source_map['documents'])}",
        "",
    ]
    for document in source_map["documents"]:
        stats = "，".join(f"{key}={value}" for key, value in document["stats"].items())
        lines.extend(
            [
                f"## {document['id']}｜{document['role']}｜{document['name']}",
                "",
                f"- 格式：{document['format']}；{stats}",
                f"- SHA-256：`{document['sha256']}`",
                "",
            ]
        )
        outline = document.get("outline", [])
        if outline:
            lines.append("### 标题结构")
            lines.append("")
            for heading in outline:
                lines.append(
                    f"- `{heading['location']}` H{heading['level']}：{heading['text']}"
                )
            lines.append("")
        candidates = document.get("format_candidates", [])
        if candidates:
            lines.append("### 候选投标格式标题")
            lines.append("")
            for item in candidates:
                lines.append(f"- `{item['location']}`：{item['text']}")
            lines.append("")
        catalog = document.get("table_catalog", [])
        if catalog:
            lines.append("### 表格目录")
            lines.append("")
            for table in catalog:
                preview = " / ".join(
                    " | ".join(norm(cell, 50) for cell in row if cell)
                    for row in table["preview_rows"]
                )
                lines.append(
                    f"- `{table['location']}` {table['rows']}×{table['cols']}：{norm(preview, 260)}"
                )
            lines.append("")
        signals = document.get("signals", [])
        if signals:
            lines.append("### 关键信号摘录")
            lines.append("")
            for signal in signals[:80]:
                lines.append(
                    f"- `{signal['location']}` [{'、'.join(signal['keywords'])}]：{signal['excerpt']}"
                )
            if len(signals) > 80:
                lines.append(f"- 其余 {len(signals) - 80} 条见 JSON。")
            lines.append("")
    if source_map.get("skipped"):
        lines.append("## 未处理文件")
        lines.append("")
        for item in source_map["skipped"]:
            lines.append(f"- `{item['path']}`：{item['reason']}")
        lines.append("")
    return "\n".join(lines)


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="把招标文件、投标要点、模板等资料转成带坐标的 source map。"
    )
    parser.add_argument(
        "--bind",
        action="append",
        required=True,
        metavar="ROLE=PATH",
        help="资料角色与路径，可重复；角色建议 requirements、bid_points、template、reference。",
    )
    parser.add_argument("--output", required=True, type=Path, help="输出 JSON 路径")
    parser.add_argument("--markdown", type=Path, help="可选 Markdown 摘要路径")
    args = parser.parse_args()

    source_map = build_source_map(args.bind)
    write_json(args.output, source_map)
    if args.markdown:
        args.markdown.parent.mkdir(parents=True, exist_ok=True)
        args.markdown.write_text(render_markdown(source_map), encoding="utf-8")
    print(f"已生成 source map：{args.output}")
    for document in source_map["documents"]:
        print(
            f"- {document['id']} {document['role']} {document['name']}："
            + "，".join(f"{key}={value}" for key, value in document["stats"].items())
        )
    if source_map["skipped"]:
        print(f"跳过 {len(source_map['skipped'])} 个不支持的文件，详见 JSON。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
