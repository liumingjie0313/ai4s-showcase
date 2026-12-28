#!/usr/bin/env python3
"""无损解包历史 DOCX，以律师姓名为锚点打包原图、简历 XML 与轻量索引。

输出分三层：
1. unpacked/<doc_id>/：原始 DOCX 容器解包后的文件，媒体文件逐字节保留；
2. packages/<doc_id>/<姓名>/：某位律师的原始高清图片、独立预览 DOCX、可复用 XML 片段；
3. bid_assets_index.json：仅含路径、哈希、计数与摘要的轻量索引。
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import re
import shutil
import sys
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Iterable

from lxml import etree


W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
REL = "http://schemas.openxmlformats.org/package/2006/relationships"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
WP = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
PIC = "http://schemas.openxmlformats.org/drawingml/2006/picture"
V = "urn:schemas-microsoft-com:vml"
BID = "urn:bid-skill:fragment"
NS = {"w": W, "r": R, "a": A, "wp": WP, "pic": PIC, "v": V, "rel": REL, "bid": BID}
R_ID = f"{{{R}}}id"
R_EMBED = f"{{{R}}}embed"
R_LINK = f"{{{R}}}link"

MAX_ARCHIVE_FILES = 30000
MAX_ARCHIVE_BYTES = 2 * 1024 * 1024 * 1024
MAX_COMPRESSION_RATIO = 500

RESUME_SIGNAL = re.compile(
    r"简历|简介|律师介绍|律师团队|合伙人|执业证|资格证书|法律职业资格|业务领域|擅长|专业领域|教育背景|工作经历|工作语言|联系方式|电话|邮箱|头像|照片|执业机构|执业年限"
)
RESUME_HEADING = re.compile(r"^(?:律师)?(?:个人)?(?:简历|简介|介绍)$")
PERSON_HEADING = re.compile(
    r"^[\u4e00-\u9fff·]{2,4}\s*(?:(?:律师|合伙人)(?:简历|简介|介绍)?|[（(](?:律师|合伙人)[）)])$"
)
SECTION_BOUNDARY = re.compile(
    r"^(?:(?:第[一二三四五六七八九十0-9]+|[一二三四五六七八九十]+)[、章节部分]|报价|投标报价|服务方案|技术方案|实施方案|项目团队总览|团队总览|其他人员|附件清单|承诺函|授权委托书|法定代表人身份证明|营业执照|律师事务所执业许可证)"
)
TRAILING_SECTION_BOUNDARY = re.compile(
    r"(?:承诺函|投标函|响应函|授权委托书|报价函|服务承诺书)(?:[》〉】\)\]]|$)"
)
LICENSE_CONTEXT = re.compile(r"律师执业证|执业证号|执业证|法律职业资格|法律职业资格证书|资格证书")
AVATAR_CONTEXT = re.compile(r"照片|证件照|头像|个人照")


def utc_now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".writing")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def safe_component(name: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", name).strip(" .")
    if not cleaned or cleaned in {".", ".."}:
        raise ValueError(f"无法把名称 {name!r} 转为安全目录名。")
    return cleaned[:80]


def canonical(path: Path) -> Path:
    return path.expanduser().resolve()


def collect_docx_inputs(values: list[str]) -> list[Path]:
    found: list[Path] = []
    seen: set[Path] = set()
    for raw in values:
        path = canonical(Path(raw))
        if not path.exists():
            raise ValueError(f"输入不存在：{raw}")
        candidates = [path] if path.is_file() else sorted(path.rglob("*.docx"))
        for candidate in candidates:
            if candidate.name.startswith("~$") or candidate in seen:
                continue
            if candidate.suffix.lower() != ".docx":
                continue
            seen.add(candidate)
            found.append(candidate)
    if not found:
        raise ValueError("没有找到可处理的 .docx 文件。")
    return found


def collect_names(
    explicit: list[str], name_files: list[str], vault_paths: list[str]
) -> list[str]:
    names: list[str] = []
    for name in explicit or []:
        cleaned = name.strip()
        if cleaned and cleaned not in names:
            names.append(cleaned)
    for raw in name_files:
        path = canonical(Path(raw))
        if not path.is_file():
            raise ValueError(f"姓名文件不存在：{raw}")
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            cleaned = line.strip().split("\t", 1)[0].strip()
            if cleaned and not cleaned.startswith("#") and cleaned not in names:
                names.append(cleaned)
    for raw in vault_paths:
        manifest_path = canonical(Path(raw)) / "manifest.json"
        if not manifest_path.is_file():
            raise ValueError(f"素材库缺少 manifest.json：{manifest_path}")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        for item in manifest.get("lawyers", []):
            cleaned = str(item.get("name", "")).strip()
            if cleaned and cleaned not in names:
                names.append(cleaned)
    if not names:
        raise ValueError("必须用 --name、--name-file 或 --vault 提供至少一名律师姓名锚点。")
    return names


def safe_unpack_docx(source: Path, destination: Path) -> dict[str, Any]:
    """逐项校验并写入，不信任 ZIP 中的路径、大小声明或压缩比。"""

    if destination.exists():
        marker = destination / ".extraction.json"
        if marker.is_file():
            marker_data = json.loads(marker.read_text(encoding="utf-8"))
            if marker_data.get("source_sha256") == sha256_file(source):
                return marker_data
        raise ValueError(f"解包目录已存在且不是同一输入，请使用 --overwrite：{destination}")
    destination.mkdir(parents=True)
    files: list[dict[str, Any]] = []
    total = 0
    try:
        with zipfile.ZipFile(source) as archive:
            infos = archive.infolist()
            if len(infos) > MAX_ARCHIVE_FILES:
                raise ValueError(f"DOCX 包含文件过多（{len(infos)} > {MAX_ARCHIVE_FILES}）。")
            total_uncompressed = sum(info.file_size for info in infos)
            if total_uncompressed > MAX_ARCHIVE_BYTES:
                raise ValueError("DOCX 解包体积超过 2 GiB 安全上限。")
            root = destination.resolve()
            for info in infos:
                pure = PurePosixPath(info.filename.replace("\\", "/"))
                if pure.is_absolute() or ".." in pure.parts:
                    raise ValueError(f"检测到不安全的 ZIP 路径：{info.filename}")
                if info.is_dir():
                    (destination / Path(*pure.parts)).mkdir(parents=True, exist_ok=True)
                    continue
                compressed = max(info.compress_size, 1)
                if info.file_size / compressed > MAX_COMPRESSION_RATIO and info.file_size > 8 * 1024 * 1024:
                    raise ValueError(f"压缩比异常，拒绝解包：{info.filename}")
                target = (destination / Path(*pure.parts)).resolve()
                try:
                    target.relative_to(root)
                except ValueError as exc:
                    raise ValueError(f"ZIP 路径越过输出目录：{info.filename}") from exc
                target.parent.mkdir(parents=True, exist_ok=True)
                temporary = target.with_name(target.name + ".extracting")
                with archive.open(info, "r") as source_handle, temporary.open("wb") as target_handle:
                    shutil.copyfileobj(source_handle, target_handle, length=1024 * 1024)
                if temporary.stat().st_size != info.file_size:
                    temporary.unlink(missing_ok=True)
                    raise ValueError(f"ZIP 条目长度校验失败：{info.filename}")
                os.replace(temporary, target)
                total += info.file_size
                digest = sha256_file(target)
                files.append(
                    {
                        "archive_path": pure.as_posix(),
                        "bytes": info.file_size,
                        "sha256": digest,
                        "compressed_bytes": info.compress_size,
                    }
                )
    except Exception:
        shutil.rmtree(destination, ignore_errors=True)
        raise
    marker_data = {
        "schema_version": 1,
        "source_file": str(source),
        "source_sha256": sha256_file(source),
        "unpacked_at": utc_now(),
        "file_count": len(files),
        "uncompressed_bytes": total,
        "files": files,
    }
    write_json(destination / ".extraction.json", marker_data)
    return marker_data


def load_relationships(unpacked: Path) -> dict[str, dict[str, str]]:
    rels_path = unpacked / "word" / "_rels" / "document.xml.rels"
    result: dict[str, dict[str, str]] = {}
    if not rels_path.is_file():
        return result
    root = etree.parse(str(rels_path)).getroot()
    for rel in root:
        rel_id = rel.get("Id")
        if not rel_id:
            continue
        result[rel_id] = {
            "type": rel.get("Type", ""),
            "target": rel.get("Target", ""),
            "mode": rel.get("TargetMode", ""),
        }
    return result


def resolve_relationship_asset(
    relationships: dict[str, dict[str, str]], rel_id: str, unpacked: Path
) -> Path | None:
    relationship = relationships.get(rel_id)
    if not relationship or relationship.get("mode", "").lower() == "external":
        return None
    target = relationship.get("target", "").replace("\\", "/")
    if target.startswith("/"):
        candidate = unpacked / target.lstrip("/")
    else:
        candidate = unpacked / "word" / target
    resolved = candidate.resolve()
    try:
        resolved.relative_to(unpacked.resolve())
    except ValueError:
        return None
    return resolved if resolved.is_file() else None


@dataclass
class ParagraphRecord:
    paragraph: etree._Element
    container: etree._Element
    direct_child: etree._Element
    location: str
    text: str
    style_id: str
    order: int


def all_text(paragraph: etree._Element) -> str:
    return "".join((node.text or "") for node in paragraph.xpath(".//w:t", namespaces=NS)).strip()


def style_id(paragraph: etree._Element) -> str:
    values = paragraph.xpath("./w:pPr/w:pStyle/@w:val", namespaces=NS)
    return values[0] if values else ""


def heading_level(paragraph: etree._Element) -> int | None:
    outline = paragraph.xpath("./w:pPr/w:outlineLvl/@w:val", namespaces=NS)
    if outline and str(outline[0]).isdigit():
        return int(outline[0]) + 1
    identifier = style_id(paragraph)
    match = re.search(r"(?:heading|标题)\s*([1-6])", identifier, re.I)
    return int(match.group(1)) if match else None


def paragraph_records(body: etree._Element) -> list[ParagraphRecord]:
    records: list[ParagraphRecord] = []

    def visit(container: etree._Element, path: str) -> None:
        paragraph_index = 0
        table_index = 0
        for child in container:
            local = etree.QName(child).localname
            if local == "p":
                records.append(
                    ParagraphRecord(
                        paragraph=child,
                        container=container,
                        direct_child=child,
                        location=f"{path}/p[{paragraph_index}]",
                        text=all_text(child),
                        style_id=style_id(child),
                        order=len(records),
                    )
                )
                paragraph_index += 1
            elif local == "tbl":
                table_path = f"{path}/tbl[{table_index}]"
                for row_index, row in enumerate(child.findall(f"{{{W}}}tr")):
                    for cell_index, cell in enumerate(row.findall(f"{{{W}}}tc")):
                        visit(cell, f"{table_path}/tr[{row_index}]/tc[{cell_index}]")
                table_index += 1

    visit(body, "body")
    return records


def image_ids(element: etree._Element) -> list[str]:
    ids: list[str] = []
    for node in element.xpath(".//a:blip | .//v:imagedata", namespaces=NS):
        rel_id = node.get(R_EMBED) or node.get(R_ID)
        if rel_id and rel_id not in ids:
            ids.append(rel_id)
    return ids


def next_anchor_boundary(
    records: list[ParagraphRecord],
    start_record: ParagraphRecord,
    names: list[str],
    current_name: str,
) -> ParagraphRecord | None:
    container_children = list(start_record.container)
    direct_index = container_children.index(start_record.direct_child)
    subsequent_children = set(container_children[direct_index + 1 :])

    def child_in_start_container(record: ParagraphRecord) -> etree._Element | None:
        current: etree._Element | None = record.direct_child
        while current is not None and current is not start_record.container:
            parent = current.getparent()
            if parent is start_record.container:
                return current
            current = parent
        return None

    start_heading_level = heading_level(start_record.paragraph)
    for record in records[start_record.order + 1 :]:
        boundary_child = child_in_start_container(record)
        if boundary_child is None or boundary_child not in subsequent_children:
            continue
        text = re.sub(r"\s+", "", record.text)
        compact = text.strip("：:")
        other_name_hit = any(name != current_name and name in record.text for name in names)
        if other_name_hit and (
            len(record.text) <= 80
            or RESUME_SIGNAL.search(record.text)
            or PERSON_HEADING.match(compact)
        ):
            return record
        if PERSON_HEADING.match(compact) and current_name not in compact:
            return record
        if SECTION_BOUNDARY.match(compact):
            return record
        if len(compact) <= 50 and TRAILING_SECTION_BOUNDARY.search(compact):
            return record
        candidate_heading_level = heading_level(record.paragraph)
        if (
            compact
            and candidate_heading_level is not None
            and current_name not in compact
            and not RESUME_SIGNAL.search(compact)
            and (
                start_heading_level is None
                and candidate_heading_level == 1
                or start_heading_level is not None
                and candidate_heading_level <= start_heading_level
            )
        ):
            return record
    return None


def is_explicit_resume_title(text: str, name: str) -> bool:
    compact = re.sub(r"\s+", "", text)
    if name not in compact or len(compact) > 30:
        return False
    if "简历" in compact or "简介" in compact:
        return True
    return bool(
        re.match(
            rf"^(?:\d+[.、]){re.escape(name)}(?:律师|合伙人)$",
            compact,
        )
    )


def score_anchor(
    records: list[ParagraphRecord],
    record: ParagraphRecord,
    names: list[str],
    name: str,
) -> int:
    text = record.text.strip()
    compact = re.sub(r"\s+", "", text)
    score = 0
    if is_explicit_resume_title(text, name):
        score += 45
    if compact == name or compact in {f"{name}律师", f"{name}合伙人"}:
        score += 12
    if text.startswith(name) and len(text) <= 40:
        score += 5
    if RESUME_SIGNAL.search(text):
        score += 7
    if RESUME_HEADING.match(compact):
        score += 5
    if record.style_id.lower().startswith(("heading", "标题", "title")):
        score += 4
    if re.search(r"执业证|资格证|学历证明|证明材料|身份证明", compact):
        score -= 24
    nearby = records[record.order + 1 : record.order + 7]
    if any(RESUME_SIGNAL.search(item.text) for item in nearby):
        score += 5
    lookahead_end = record.order + 20
    for item in records[record.order + 1 : lookahead_end]:
        if any(other != name and other in item.text for other in names):
            break
        score += min(2, len(image_ids(item.paragraph)))
    if sum(1 for other in names if other in text) > 1:
        score -= 8
    return score


def choose_anchor(
    records: list[ParagraphRecord], names: list[str], name: str
) -> tuple[ParagraphRecord | None, list[dict[str, Any]], list[str]]:
    warnings: list[str] = []
    candidates = [record for record in records if name in record.text]
    scored = [
        {
            "location": record.location,
            "paragraph_preview": record.text[:120],
            "score": score_anchor(records, record, names, name),
        }
        for record in candidates
    ]
    valid = [
        record
        for record in candidates
        if record.text.strip() == name
        or re.sub(r"\s+", "", record.text) == f"{name}律师"
        or is_explicit_resume_title(record.text, name)
        or RESUME_SIGNAL.search(record.text)
        or record.style_id.lower().startswith(("heading", "标题", "title"))
        or len(candidates) == 1
    ]
    if not valid:
        warnings.append(f"姓名“{name}”只出现在团队名单/普通句子中，未作为简历锚点打包。")
        return None, scored, warnings
    ranked = sorted(
        valid,
        key=lambda record: (-score_anchor(records, record, names, name), record.order),
    )
    selected = ranked[0]
    if len(valid) > 1:
        warnings.append(
            f"姓名“{name}”出现 {len(valid)} 个候选锚点，已选择评分最高且靠前的 {selected.location}；"
            "请查看独立预览确认范围。"
        )
    return selected, scored, warnings


def capture_elements(
    selected: ParagraphRecord,
    records: list[ParagraphRecord],
    names: list[str],
    name: str,
) -> list[etree._Element]:
    boundary = next_anchor_boundary(records, selected, names, name)
    children = list(selected.container)
    start_index = children.index(selected.direct_child)
    stop_index = len(children)
    if boundary:
        boundary_child: etree._Element | None = boundary.direct_child
        while (
            boundary_child is not None
            and boundary_child.getparent() is not selected.container
        ):
            boundary_child = boundary_child.getparent()
        if boundary_child is not None and boundary_child in children:
            boundary_stop = children.index(boundary_child)
            if boundary_stop > start_index:
                stop_index = boundary_stop
    captured = [
        copy.deepcopy(element)
        for element in children[start_index:stop_index]
        if etree.QName(element).localname != "sectPr"
    ]
    if not captured:
        captured = [copy.deepcopy(selected.direct_child)]
    for element in captured:
        # 简历是插入新文档的正文块，原标书的节属性、页眉页脚关系和分节符不能随之带入。
        for section_properties in element.xpath("./w:pPr/w:sectPr | .//w:pPr/w:sectPr", namespaces=NS):
            parent = section_properties.getparent()
            if parent is not None:
                parent.remove(section_properties)
    return captured


def iter_descendant_paragraphs(element: etree._Element) -> Iterable[etree._Element]:
    if etree.QName(element).localname == "p":
        yield element
        return
    yield from element.xpath(".//w:p", namespaces=NS)


def extract_blocks(
    elements: list[etree._Element],
) -> list[dict[str, Any]]:
    blocks: list[dict[str, Any]] = []
    for element in elements:
        for paragraph in iter_descendant_paragraphs(element):
            text = all_text(paragraph)
            ids = image_ids(paragraph)
            if text or ids:
                blocks.append({"type": "paragraph", "text": text, "image_rel_ids": ids})
    return blocks


def collect_used_styles(elements: list[etree._Element], unpacked: Path) -> list[etree._Element]:
    styles_path = unpacked / "word" / "styles.xml"
    if not styles_path.is_file():
        return []
    root = etree.parse(str(styles_path)).getroot()
    style_map = {
        node.get(f"{{{W}}}styleId"): node
        for node in root.findall(f"{{{W}}}style")
        if node.get(f"{{{W}}}styleId")
    }
    used: list[str] = []
    for element in elements:
        for value in element.xpath(
            ".//@w:val", namespaces={**NS, "w": W}
        ):
            if value in style_map and value not in used:
                used.append(value)
    for value in elements:
        for attr in value.xpath(".//@w:pStyle | .//@w:rStyle | .//@w:tblStyle", namespaces=NS):
            if attr not in used:
                used.append(attr)
    index = 0
    while index < len(used):
        node = style_map.get(used[index])
        index += 1
        if node is None:
            continue
        for ref in node.xpath(
            "./w:basedOn/@w:val | ./w:next/@w:val | ./w:link/@w:val", namespaces=NS
        ):
            if ref in style_map and ref not in used:
                used.append(ref)
    return [copy.deepcopy(style_map[item]) for item in used if item in style_map]


def collect_used_numbering(
    elements: list[etree._Element], styles: list[etree._Element], unpacked: Path
) -> tuple[list[etree._Element], list[etree._Element]]:
    numbering_path = unpacked / "word" / "numbering.xml"
    if not numbering_path.is_file():
        return [], []
    root = etree.parse(str(numbering_path)).getroot()
    nums = {
        node.get(f"{{{W}}}numId"): node
        for node in root.findall(f"{{{W}}}num")
        if node.get(f"{{{W}}}numId") is not None
    }
    abstracts = {
        node.get(f"{{{W}}}abstractNumId"): node
        for node in root.findall(f"{{{W}}}abstractNum")
        if node.get(f"{{{W}}}abstractNumId") is not None
    }
    used_num_ids: list[str] = []
    search_roots = [*elements, *styles]
    for element in search_roots:
        for value in element.xpath(".//w:numPr/w:numId/@w:val", namespaces=NS):
            if value != "0" and value not in used_num_ids:
                used_num_ids.append(value)
    used_abstract_ids: list[str] = []
    num_nodes: list[etree._Element] = []
    for num_id in used_num_ids:
        node = nums.get(num_id)
        if node is None:
            continue
        num_nodes.append(copy.deepcopy(node))
        abstract_id = node.xpath("./w:abstractNumId/@w:val", namespaces=NS)
        if abstract_id and abstract_id[0] not in used_abstract_ids:
            used_abstract_ids.append(abstract_id[0])
    abstract_nodes = [
        copy.deepcopy(abstracts[item]) for item in used_abstract_ids if item in abstracts
    ]
    return abstract_nodes, num_nodes


def make_fragment(
    source: Path,
    name: str,
    elements: list[etree._Element],
    asset_map: dict[str, str],
    unpacked: Path,
) -> etree._Element:
    root = etree.Element(f"{{{BID}}}fragment", nsmap={"bid": BID, "w": W, "r": R, "a": A, "wp": WP, "pic": PIC, "v": V})
    meta = etree.SubElement(root, f"{{{BID}}}meta")
    meta.set("schema_version", "1")
    meta.set("lawyer_name", name)
    meta.set("source_docx", str(source))
    styles = collect_used_styles(elements, unpacked)
    abstracts, nums = collect_used_numbering(elements, styles, unpacked)
    relationships_node = etree.SubElement(root, f"{{{BID}}}relationships")
    for rel_id, asset_path in sorted(asset_map.items()):
        item = etree.SubElement(relationships_node, f"{{{BID}}}image")
        item.set("source_rel_id", rel_id)
        item.set("asset", asset_path)
    numbering_node = etree.SubElement(root, f"{{{BID}}}numbering")
    for abstract in abstracts:
        numbering_node.append(abstract)
    for num in nums:
        numbering_node.append(num)
    styles_node = etree.SubElement(root, f"{{{BID}}}styles")
    for style in styles:
        styles_node.append(style)
    content = etree.SubElement(root, f"{{{BID}}}content")
    for element in elements:
        content.append(element)
    return root


def set_run_fonts(run: Any, latin: str = "Times New Roman", east_asia: str = "宋体") -> None:
    from docx.oxml.ns import qn

    run.font.name = latin
    properties = run._element.get_or_add_rPr()
    fonts = properties.rFonts
    if fonts is None:
        fonts = properties.get_or_add_rFonts()
    fonts.set(qn("w:eastAsia"), east_asia)


def create_preview_docx(
    target: Path,
    name: str,
    blocks: list[dict[str, Any]],
    rel_to_asset_path: dict[str, str],
    package_dir: Path,
) -> None:
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Cm, Pt

    document = Document()
    section = document.sections[0]
    section.top_margin = Cm(1.8)
    section.bottom_margin = Cm(1.8)
    section.left_margin = Cm(2.0)
    section.right_margin = Cm(2.0)
    normal = document.styles["Normal"]
    normal.font.name = "Times New Roman"
    normal.font.size = Pt(10.5)
    heading = document.add_paragraph()
    heading.alignment = WD_ALIGN_PARAGRAPH.CENTER
    title_run = heading.add_run(f"{name}｜律师简历与执业材料")
    title_run.bold = True
    title_run.font.size = Pt(18)
    set_run_fonts(title_run, east_asia="黑体")
    usable_width = section.page_width - section.left_margin - section.right_margin
    for block in blocks:
        text = block.get("text", "").strip()
        if text:
            paragraph = document.add_paragraph()
            paragraph.paragraph_format.space_after = Pt(5)
            paragraph.paragraph_format.line_spacing = 1.25
            run = paragraph.add_run(text)
            set_run_fonts(run)
        for rel_id in block.get("image_rel_ids", []):
            asset = rel_to_asset_path.get(rel_id)
            if not asset:
                continue
            image_path = package_dir / asset
            if not image_path.is_file():
                continue
            paragraph = document.add_paragraph()
            paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
            try:
                paragraph.add_run().add_picture(str(image_path), width=min(usable_width, Cm(16)))
            except Exception:
                paragraph.add_run(f"[无法在预览中渲染的图片：{asset}]").italic = True
    document.core_properties.title = f"{name} 律师简历素材包"
    document.save(target)


def package_lawyer(
    source: Path,
    name: str,
    selected: ParagraphRecord,
    records: list[ParagraphRecord],
    names: list[str],
    unpacked: Path,
    relationships: dict[str, dict[str, str]],
    package_dir: Path,
) -> tuple[dict[str, Any], list[str]]:
    warnings: list[str] = []
    elements = capture_elements(selected, records, names, name)
    blocks = extract_blocks(elements)
    source_asset_to_asset: dict[Path, str] = {}
    rel_to_asset: dict[str, str] = {}
    assets: list[dict[str, Any]] = []
    flattened: list[dict[str, Any]] = []
    for block_index, block in enumerate(blocks):
        for rel_id in block.get("image_rel_ids", []):
            if rel_id in rel_to_asset:
                continue
            asset_source = resolve_relationship_asset(relationships, rel_id, unpacked)
            if asset_source is None:
                warnings.append(f"关系 {rel_id} 的外部/丢失图片未打包，已跳过。")
                continue
            if asset_source in source_asset_to_asset:
                rel_to_asset[rel_id] = source_asset_to_asset[asset_source]
                continue
            digest = sha256_file(asset_source)
            current_text = str(block.get("text", "")).strip()
            previous_text = next(
                (
                    str(item.get("text", "")).strip()
                    for item in reversed(blocks[:block_index])
                    if str(item.get("text", "")).strip()
                ),
                "",
            )
            following_text = next(
                (
                    str(item.get("text", "")).strip()
                    for item in blocks[block_index + 1 :]
                    if str(item.get("text", "")).strip()
                ),
                "",
            )
            # 图片常夹在“执业证/个人照片”等标签之间。先看同段文字，再优先采用紧邻的前置
            # 标签，避免下一张头像的说明覆盖当前证照类别。
            context = current_text or previous_text or following_text
            if AVATAR_CONTEXT.search(context):
                category = "avatar"
            elif LICENSE_CONTEXT.search(context):
                category = "license"
            else:
                category = "resume"
            original_name = asset_source.name or f"image-{digest[:8]}"
            filename = f"{digest[:12]}_{safe_component(original_name)}"
            relative_asset = f"assets/{category}/{filename}"
            target = package_dir / relative_asset
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(asset_source, target)
            if sha256_file(target) != digest:
                raise OSError(f"原图复制后哈希不一致：{asset_source}")
            source_asset_to_asset[asset_source] = relative_asset
            rel_to_asset[rel_id] = relative_asset
            asset_record = {
                "asset": relative_asset,
                "category": category,
                "original_name": original_name,
                "bytes": target.stat().st_size,
                "sha256": digest,
                "source_path_in_docx": asset_source.relative_to(unpacked).as_posix(),
            }
            assets.append(asset_record)
            flattened.append({"type": "image", "asset": relative_asset, "sha256": digest})
        if block.get("text", "").strip():
            flattened.append({"type": "text", "text": block["text"].strip()})
    if not blocks:
        warnings.append("锚点后未捕获到正文或图片，请人工确认模板结构。")
    if any(block.get("image_rel_ids") for block in blocks) and not assets:
        warnings.append("简历区域存在图片关系，但没有可打包的本地媒体。")
    fragment = make_fragment(source, name, elements, rel_to_asset, unpacked)
    fragment_path = package_dir / "resume_fragment.xml"
    fragment_path.write_bytes(
        etree.tostring(
            fragment,
            encoding="UTF-8",
            xml_declaration=True,
            pretty_print=True,
        )
    )
    preview_path = package_dir / "resume_preview.docx"
    create_preview_docx(preview_path, name, blocks, rel_to_asset, package_dir)
    package = {
        "schema_version": 1,
        "generated_at": utc_now(),
        "name": name,
        "source_docx": str(source),
        "anchor": {
            "location": selected.location,
            "paragraph_text": selected.text,
            "scope": "table_cell" if etree.QName(selected.container).localname == "tc" else "document_body",
        },
        "blocks": blocks,
        "content_flow": flattened,
        "assets": assets,
        "relationships": rel_to_asset,
        "fragment": fragment_path.name,
        "preview_docx": preview_path.name,
        "summary": {
            "captured_element_count": len(elements),
            "paragraph_count": len(blocks),
            "image_count": len(assets),
            "text_characters": sum(len(block.get("text", "")) for block in blocks),
        },
        "warnings": warnings,
    }
    write_json(package_dir / "package.json", package)
    return package, warnings


def process_document(
    source: Path,
    names: list[str],
    output: Path,
    overwrite: bool,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    source_hash = sha256_file(source)
    stem = safe_component(source.stem)
    doc_id = f"{stem}-{source_hash[:10]}"
    unpacked = output / "unpacked" / doc_id
    package_root = output / "packages" / doc_id
    if overwrite:
        for target in (unpacked, package_root):
            if target.exists():
                shutil.rmtree(target)
    extraction = safe_unpack_docx(source, unpacked)
    document_path = unpacked / "word" / "document.xml"
    if not document_path.is_file():
        raise ValueError(f"DOCX 缺少 word/document.xml：{source}")
    root = etree.parse(str(document_path)).getroot()
    body = root.find(f"{{{W}}}body")
    if body is None:
        raise ValueError(f"DOCX 缺少 w:body：{source}")
    records = paragraph_records(body)
    relationships = load_relationships(unpacked)
    packages: list[dict[str, Any]] = []
    document_warnings: list[str] = []
    for name in names:
        selected, candidates, anchor_warnings = choose_anchor(records, names, name)
        document_warnings.extend(f"{name}：{warning}" for warning in anchor_warnings)
        if selected is None:
            packages.append({"name": name, "status": "not_found", "candidates": candidates})
            continue
        package_dir = package_root / safe_component(name)
        package_dir.mkdir(parents=True, exist_ok=True)
        package, package_warnings = package_lawyer(
            source,
            name,
            selected,
            records,
            names,
            unpacked,
            relationships,
            package_dir,
        )
        package["status"] = "packaged"
        package["package_path"] = str(package_dir)
        package["anchor_candidates"] = candidates
        package["document_unpacked_path"] = str(unpacked)
        write_json(package_dir / "package.json", package)
        packages.append(package)
        document_warnings.extend(f"{name}：{warning}" for warning in package_warnings)
    media_files = [
        item for item in extraction.get("files", []) if item["archive_path"].startswith("word/media/")
    ]
    document_record = {
        "doc_id": doc_id,
        "source_docx": str(source),
        "source_sha256": source_hash,
        "bytes": source.stat().st_size,
        "unpacked_path": str(unpacked),
        "media_directory": str(unpacked / "word" / "media"),
        "media_count": len(media_files),
        "media_bytes": sum(item["bytes"] for item in media_files),
        "media_manifest": [
            {
                "path": item["archive_path"],
                "bytes": item["bytes"],
                "sha256": item["sha256"],
            }
            for item in media_files
        ],
        "lawyer_packages": [item for item in packages],
        "warnings": document_warnings,
    }
    return document_record, packages


def lightweight_index(documents: list[dict[str, Any]]) -> dict[str, Any]:
    documents_summary: list[dict[str, Any]] = []
    lawyers: list[dict[str, Any]] = []
    for document in documents:
        compact_packages: list[dict[str, Any]] = []
        for package in document["lawyer_packages"]:
            if package.get("status") != "packaged":
                compact_packages.append(
                    {
                        "name": package["name"],
                        "status": package.get("status"),
                        "candidates": package.get("candidates", []),
                    }
                )
                continue
            compact = {
                "name": package["name"],
                "status": "packaged",
                "doc_id": document["doc_id"],
                "package_path": package["package_path"],
                "fragment": str(Path(package["package_path"]) / package["fragment"]),
                "preview_docx": str(Path(package["package_path"]) / package["preview_docx"]),
                "summary": package["summary"],
                "assets": package["assets"],
                "warnings": package["warnings"],
            }
            compact_packages.append(compact)
            lawyers.append(compact)
        documents_summary.append(
            {
                "doc_id": document["doc_id"],
                "source_docx": document["source_docx"],
                "source_sha256": document["source_sha256"],
                "unpacked_path": document["unpacked_path"],
                "media_directory": document["media_directory"],
                "media_count": document["media_count"],
                "media_bytes": document["media_bytes"],
                "packages": compact_packages,
                "warnings": document["warnings"],
            }
        )
    return {
        "schema_version": 1,
        "generated_at": utc_now(),
        "policy": "索引不嵌入正文、图片或 Base64；完整文本与图文顺序保存在各 package.json。",
        "documents": documents_summary,
        "lawyers": lawyers,
    }


def create_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="从历史 DOCX 无损提取 word/media 原图，并按律师姓名锚点打包简历与执业证。"
    )
    parser.add_argument("--input", action="append", required=True, help="历史标书 DOCX 或包含 DOCX 的目录，可重复")
    parser.add_argument("--output", default="bid_assets", help="输出目录（默认 bid_assets）")
    parser.add_argument("--name", action="append", help="律师姓名锚点，可重复")
    parser.add_argument("--name-file", action="append", help="UTF-8 姓名清单，每行一个姓名", default=[])
    parser.add_argument("--vault", action="append", help="从既有素材库 manifest.json 读取律师姓名", default=[])
    parser.add_argument("--overwrite", action="store_true", help="替换本工具在输出目录中生成的同哈希文档结果")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = create_parser()
    args = parser.parse_args(argv)
    try:
        sources = collect_docx_inputs(args.input)
        names = collect_names(args.name or [], args.name_file, args.vault)
        output = canonical(Path(args.output))
        output.mkdir(parents=True, exist_ok=True)
        documents: list[dict[str, Any]] = []
        packaged_count = 0
        for source in sources:
            document, packages = process_document(source, names, output, args.overwrite)
            documents.append(document)
            packaged_count += sum(1 for item in packages if item.get("status") == "packaged")
            print(
                f"已处理 {source.name}：提取原图 {document['media_count']} 张，"
                f"打包律师 {sum(1 for item in packages if item.get('status') == 'packaged')} 人。"
            )
        index = lightweight_index(documents)
        index_path = output / "bid_assets_index.json"
        write_json(index_path, index)
        full_manifest_path = output / "extraction_manifest.json"
        write_json(full_manifest_path, {"schema_version": 1, "generated_at": utc_now(), "documents": documents})
    except Exception as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2
    print(f"完成：{len(documents)} 份文档，{packaged_count} 个律师素材包。")
    print(f"轻量索引：{index_path}")
    print(f"完整范围与告警：{full_manifest_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
