#!/usr/bin/env python3
"""基于可编辑 DOCX 模板原位生成投标文件。

关键行为：
* 留空符直接在原 w:t/run 内替换，不用新段落覆盖模板；
* 律师简历从素材库 XML 片段 deepcopy 后插入，并迁移图片、编号与样式；
* 图片使用原始文件字节，不截图、不转码；
* TOC 是 Word 可更新的 TOC 域，级别限定为 2 或 3。
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import re
import sys
import uuid
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt
from docx.text.paragraph import Paragraph
from lxml import etree


W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
BID = "urn:bid-skill:fragment"
NS = {"w": W, "r": R, "a": A, "bid": BID}
R_ID = f"{{{R}}}id"
R_EMBED = f"{{{R}}}embed"
R_LINK = f"{{{R}}}link"
W_VAL = f"{{{W}}}val"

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
LABEL_RE = re.compile(r"([\u4e00-\u9fffA-Za-z0-9][\u4e00-\u9fffA-Za-z0-9/／、（）()·\- ]{1,28})[：:]\s*$")
_XPATH_CACHE: dict[Any, Any] = {}


def utc_now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def canonical(path: Path) -> Path:
    return path.expanduser().resolve()


def xp(element: Any, expression: str, namespaces: dict[str, str] | None = None) -> Any:
    """对 lxml 与 python-docx 自定义元素使用同一 XPath 求值器。"""

    namespace_map = namespaces or NS
    key = (expression, tuple(sorted(namespace_map.items())))
    evaluator = _XPATH_CACHE.get(key)
    if evaluator is None:
        evaluator = etree.XPath(expression, namespaces=namespace_map)
        _XPATH_CACHE[key] = evaluator
    return evaluator(element)


def resolve_path(value: str, base: Path) -> Path:
    path = Path(value).expanduser()
    return canonical(path if path.is_absolute() else base / path)


def safe_component(name: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", name).strip(" .")
    if not cleaned or cleaned in {".", ".."}:
        raise ValueError(f"名称 {name!r} 不能用作安全文件名。")
    return cleaned[:80]


def load_config(path: Path) -> dict[str, Any]:
    raw = path.read_text(encoding="utf-8-sig")
    try:
        if path.suffix.lower() == ".json":
            payload = json.loads(raw)
        else:
            import yaml

            payload = yaml.safe_load(raw)
    except Exception as exc:
        raise ValueError(f"配置无法解析：{exc}") from exc
    if not isinstance(payload, dict):
        raise ValueError("构建配置顶层必须是对象/字典。")
    return payload


@dataclass
class ParagraphSegment:
    node: Any
    begin: int
    end: int


@dataclass
class Slot:
    slot_id: str
    paragraph: Any
    location: str
    kind: str
    key: str
    label: str
    marker: str
    start: int
    end: int
    text: str
    segments: list[ParagraphSegment]


def paragraph_nodes_with_locations(body: Any) -> list[tuple[Any, str]]:
    records: list[tuple[Any, str]] = []

    def visit(container: Any, path: str) -> None:
        paragraph_index = 0
        table_index = 0
        for child in container:
            local = etree.QName(child).localname
            if local == "p":
                records.append((child, f"{path}/p[{paragraph_index}]"))
                paragraph_index += 1
            elif local == "tbl":
                table_path = f"{path}/tbl[{table_index}]"
                rows = child.findall(qn("w:tr"))
                for row_index, row in enumerate(rows):
                    for cell_index, cell in enumerate(row.findall(qn("w:tc"))):
                        visit(cell, f"{table_path}/tr[{row_index}]/tc[{cell_index}]")
                table_index += 1

    visit(body, "body")
    return records


def paragraph_text(paragraph: Any) -> str:
    return "".join(node.text or "" for node in xp(paragraph, ".//w:t"))


def paragraph_segments(paragraph: Any) -> tuple[str, list[ParagraphSegment]]:
    pieces: list[str] = []
    segments: list[ParagraphSegment] = []
    offset = 0
    for node in xp(paragraph, ".//w:t"):
        text = node.text or ""
        if not text:
            continue
        segments.append(ParagraphSegment(node=node, begin=offset, end=offset + len(text)))
        pieces.append(text)
        offset += len(text)
    return "".join(pieces), segments


def label_before(text: str, start: int) -> str:
    prefix = text[max(0, start - 42) : start]
    match = LABEL_RE.search(prefix)
    return re.sub(r"\s+", " ", match.group(1)).strip() if match else ""


def collect_slots(document: Any) -> list[Slot]:
    slots: list[Slot] = []
    for paragraph, location in paragraph_nodes_with_locations(document._element.body):
        text, segments = paragraph_segments(paragraph)
        if not text:
            continue
        candidates: list[dict[str, Any]] = []
        for kind, pattern in PLACEHOLDER_PATTERNS:
            for match in pattern.finditer(text):
                candidates.append(
                    {
                        "kind": kind,
                        "start": match.start(),
                        "end": match.end(),
                        "marker": match.group(0),
                        "key": match.group(1).strip() if match.lastindex else "",
                    }
                )
        candidates.sort(key=lambda item: (item["start"], -(item["end"] - item["start"])))
        occupied_until = -1
        for candidate in candidates:
            if candidate["start"] < occupied_until:
                continue
            identifier = hashlib.sha1(
                f"{location}|{candidate['start']}|{candidate['end']}|{candidate['kind']}|{candidate['marker']}".encode(
                    "utf-8"
                )
            ).hexdigest()[:14]
            slots.append(
                Slot(
                    slot_id=f"slot_{identifier}",
                    paragraph=paragraph,
                    location=location,
                    kind=candidate["kind"],
                    key=candidate["key"],
                    label=label_before(text, candidate["start"]),
                    marker=candidate["marker"],
                    start=candidate["start"],
                    end=candidate["end"],
                    text=text,
                    segments=segments,
                )
            )
            occupied_until = candidate["end"]
    return slots


def set_space_preserve(node: Any, text: str) -> None:
    node.text = text
    xml_space = "{http://www.w3.org/XML/1998/namespace}space"
    if text[:1].isspace() or text[-1:].isspace():
        node.set(xml_space, "preserve")
    elif xml_space in node.attrib:
        del node.attrib[xml_space]


def add_value_after_start(
    start_node: Any,
    prefix: str,
    value: str,
    strip_underline: bool,
) -> int:
    parent = start_node.getparent()
    lines = value.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    set_space_preserve(start_node, prefix)
    insertion_index = parent.index(start_node) + 1
    for line_index, line in enumerate(lines):
        if line_index:
            break_node = OxmlElement("w:br")
            parent.insert(insertion_index, break_node)
            insertion_index += 1
        for token_index, chunk in enumerate(line.split("\t")):
            if token_index:
                tab_node = OxmlElement("w:tab")
                parent.insert(insertion_index, tab_node)
                insertion_index += 1
            if chunk:
                text_node = copy.deepcopy(start_node)
                set_space_preserve(text_node, chunk)
                parent.insert(insertion_index, text_node)
                insertion_index += 1
    if strip_underline:
        run = start_node.getparent()
        if etree.QName(run).localname == "r":
            underline = run.find(f"{qn('w:rPr')}/{qn('w:u')}")
            if underline is not None:
                underline.getparent().remove(underline)
    return insertion_index


def replace_range(
    paragraph: Any,
    text: str,
    segments: list[ParagraphSegment],
    start: int,
    end: int,
    value: str,
    strip_underline: bool,
) -> None:
    affected = [segment for segment in segments if segment.begin < end and segment.end > start]
    if not affected:
        raise ValueError("待替换文本未落在任何 w:t 节点中。")
    first = affected[0]
    last = affected[-1]
    start_offset = start - first.begin
    end_offset = end - last.begin
    start_node_text = first.node.text or ""
    prefix = start_node_text[:start_offset]
    suffix = start_node_text[end_offset:] if last.node is first.node else ""
    for segment in affected[1:-1]:
        segment.node.text = ""
    if last.node is not first.node:
        last.node.text = (last.node.text or "")[end_offset:]
    insertion_index = add_value_after_start(first.node, prefix, value, strip_underline)
    if last.node is first.node and suffix:
        parent = first.node.getparent()
        suffix_node = copy.deepcopy(first.node)
        set_space_preserve(suffix_node, suffix)
        parent.insert(insertion_index, suffix_node)


def apply_text_replacements(
    replacements: list[dict[str, Any]],
) -> None:
    grouped: dict[int, list[dict[str, Any]]] = {}
    paragraph_by_id: dict[int, Any] = {}
    for replacement in replacements:
        key = id(replacement["paragraph"])
        grouped.setdefault(key, []).append(replacement)
        paragraph_by_id[key] = replacement["paragraph"]
    for key, items in grouped.items():
        paragraph = paragraph_by_id[key]
        text, segments = paragraph_segments(paragraph)
        ordered = sorted(items, key=lambda item: item["start"], reverse=True)
        previous_start = len(text) + 1
        for item in ordered:
            if item["end"] > previous_start:
                raise ValueError(f"填充范围重叠：{text[item['start']:item['end']]!r}")
            if item["start"] < 0 or item["end"] > len(text):
                raise ValueError("填充位置超出段落文本范围。")
            replace_range(
                paragraph,
                text,
                segments,
                item["start"],
                item["end"],
                str(item["value"]),
                bool(item.get("strip_underline", False)),
            )
            previous_start = item["start"]


def select_slot(
    slots: list[Slot], plan: dict[str, Any]
) -> tuple[Slot | None, str]:
    if plan.get("slot_id"):
        hits = [slot for slot in slots if slot.slot_id == plan["slot_id"]]
        if hits:
            return hits[0], ""
        return None, f"未找到 slot_id {plan['slot_id']}"
    field = ""
    value = ""
    if plan.get("key") is not None:
        field = "key"
        value = str(plan["key"]).strip()
        hits = [slot for slot in slots if slot.key.strip() == value]
    elif plan.get("label") is not None:
        field = "label"
        value = re.sub(r"\s+", " ", str(plan["label"])).strip()
        hits = [slot for slot in slots if slot.label == value]
    else:
        return None, "留空符填充项必须提供 slot_id、key 或 label"
    if not hits:
        return None, f"未找到 {field}={value!r} 的留空符"
    occurrence = plan.get("occurrence")
    if occurrence is None:
        if len(hits) > 1:
            return None, f"{field}={value!r} 匹配 {len(hits)} 处，请指定 occurrence（从 1 开始）或 slot_id"
        return hits[0], ""
    if not isinstance(occurrence, int) or occurrence < 1 or occurrence > len(hits):
        return None, f"{field}={value!r} 的 occurrence={occurrence!r} 无效，共匹配 {len(hits)} 处"
    return hits[occurrence - 1], ""


def find_literal_occurrences(document: Any, needle: str) -> list[tuple[Any, str, list[ParagraphSegment], int]]:
    hits: list[tuple[Any, str, list[ParagraphSegment], int]] = []
    if not needle:
        raise ValueError("find 文本不能为空。")
    for paragraph, location in paragraph_nodes_with_locations(document._element.body):
        text, segments = paragraph_segments(paragraph)
        cursor = 0
        while True:
            position = text.find(needle, cursor)
            if position < 0:
                break
            hits.append((paragraph, location, segments, position))
            cursor = position + len(needle)
    return hits


def prepare_fills(document: Any, config: dict[str, Any]) -> tuple[list[dict[str, Any]], list[str]]:
    slots = collect_slots(document)
    replacements: list[dict[str, Any]] = []
    used_slot_ids: set[str] = set()
    warnings: list[str] = []
    for index, plan in enumerate(config.get("fills", [])):
        if not isinstance(plan, dict):
            raise ValueError(f"fills[{index}] 必须是对象。")
        if "value" not in plan:
            raise ValueError(f"fills[{index}] 缺少 value；要清空原文请写空字符串。")
        required = plan.get("required", True)
        value = plan.get("value")
        if value is None:
            value = ""
        value = str(value)
        if plan.get("find") is not None:
            needle = str(plan["find"])
            hits = find_literal_occurrences(document, needle)
            occurrence = plan.get("occurrence")
            if not hits:
                if required:
                    raise ValueError(f"fills[{index}] 未找到固定文本：{needle!r}")
                warnings.append(f"可选固定文本未找到：{needle!r}")
                continue
            if occurrence is None:
                if len(hits) > 1:
                    raise ValueError(f"固定文本 {needle!r} 出现 {len(hits)} 次，请指定 occurrence 或改用 slot_id。")
                chosen = hits[0]
            elif not isinstance(occurrence, int) or not 1 <= occurrence <= len(hits):
                raise ValueError(f"固定文本 {needle!r} 的 occurrence={occurrence!r} 无效。")
            else:
                chosen = hits[occurrence - 1]
            paragraph, location, segments, start = chosen
            replacements.append(
                {
                    "paragraph": paragraph,
                    "start": start,
                    "end": start + len(needle),
                    "value": value,
                    "strip_underline": False,
                    "audit": {"mode": "find", "find": needle, "location": location},
                }
            )
            continue
        slot, error = select_slot(slots, plan)
        if slot is None:
            if required:
                raise ValueError(f"fills[{index}]：{error}")
            warnings.append(f"可选填充未应用：{error}")
            continue
        if slot.slot_id in used_slot_ids:
            raise ValueError(f"同一留空符被重复填充：{slot.slot_id}")
        used_slot_ids.add(slot.slot_id)
        replacements.append(
            {
                "paragraph": slot.paragraph,
                "start": slot.start,
                "end": slot.end,
                "value": value,
                "strip_underline": (
                    slot.kind in {"underline_blank", "paren_blank", "square_blank", "lenticular_blank"}
                    and not plan.get("preserve_underline", False)
                ),
                "audit": {
                    "mode": "slot",
                    "slot_id": slot.slot_id,
                    "location": slot.location,
                    "marker": slot.marker,
                    "kind": slot.kind,
                },
            }
        )
    return replacements, warnings


def load_vault_manifest(vault: Path) -> dict[str, Any]:
    path = vault / "manifest.json"
    if not path.is_file():
        raise ValueError(f"素材库缺少 manifest.json：{vault}")
    manifest = json.loads(path.read_text(encoding="utf-8"))
    if manifest.get("schema_version") != 1:
        raise ValueError("素材库 manifest.json 版本不受支持。")
    return manifest


def find_vault_lawyer(manifest: dict[str, Any], name: str) -> dict[str, Any]:
    for record in manifest.get("lawyers", []):
        if record.get("name") == name:
            return record
    raise ValueError(f"素材库中未登记律师：{name}")


def verify_inside(path: Path, root: Path, message: str) -> Path:
    resolved = canonical(path)
    try:
        resolved.relative_to(canonical(root))
    except ValueError as exc:
        raise ValueError(message) from exc
    if not resolved.is_file():
        raise ValueError(f"文件不存在：{resolved}")
    return resolved


def import_numbering(document: Any, fragment: Any) -> dict[str, int]:
    source_abstracts = xp(fragment, "./bid:numbering/w:abstractNum")
    source_nums = xp(fragment, "./bid:numbering/w:num")
    if not source_abstracts and not source_nums:
        return {}
    root = document.part.numbering_part.element
    existing_abstract = root.findall(qn("w:abstractNum"))
    existing_nums = root.findall(qn("w:num"))
    next_abstract = max(
        [int(node.get(qn("w:abstractNumId"), "0")) for node in existing_abstract] + [0]
    ) + 1
    next_num = max([int(node.get(qn("w:numId"), "0")) for node in existing_nums] + [0]) + 1
    abstract_map: dict[str, int] = {}
    first_num = root.find(qn("w:num"))
    abstract_cursor = list(root).index(first_num) if first_num is not None else len(root)
    for source in source_abstracts:
        clone = copy.deepcopy(source)
        old_id = clone.get(qn("w:abstractNumId"), str(next_abstract))
        abstract_map[old_id] = next_abstract
        clone.set(qn("w:abstractNumId"), str(next_abstract))
        root.insert(abstract_cursor, clone)
        abstract_cursor += 1
        next_abstract += 1
    num_map: dict[str, int] = {}
    cleanup = root.find(qn("w:numIdMacAtCleanup"))
    for source in source_nums:
        clone = copy.deepcopy(source)
        old_num = clone.get(qn("w:numId"), str(next_num))
        num_map[old_num] = next_num
        clone.set(qn("w:numId"), str(next_num))
        abstract_ref = clone.find(qn("w:abstractNumId"))
        if abstract_ref is not None:
            old_abstract = abstract_ref.get(qn("w:val"))
            if old_abstract in abstract_map:
                abstract_ref.set(qn("w:val"), str(abstract_map[old_abstract]))
        if cleanup is not None:
            root.insert(root.index(cleanup), clone)
        else:
            root.append(clone)
        next_num += 1
    return num_map


def canonical_xml(element: Any) -> bytes:
    return etree.tostring(element, method="c14n", exclusive=False, with_comments=False)


def import_styles(
    document: Any, fragment: Any, number_map: dict[str, int]
) -> dict[str, str]:
    source_styles = xp(fragment, "./bid:styles/w:style")
    if not source_styles:
        return {}
    destination_root = document.styles.element
    destination = {
        node.get(qn("w:styleId")): node
        for node in destination_root.findall(qn("w:style"))
        if node.get(qn("w:styleId"))
    }
    mapping: dict[str, str] = {}
    new_styles: list[tuple[Any, str]] = []
    for source in source_styles:
        clone = copy.deepcopy(source)
        old_id = clone.get(qn("w:styleId"))
        if not old_id:
            continue
        if old_id not in destination:
            new_id = old_id
            mapping[old_id] = new_id
            target = clone
        elif canonical_xml(destination[old_id]) == canonical_xml(clone):
            mapping[old_id] = old_id
            continue
        else:
            digest = hashlib.sha1(canonical_xml(clone)).hexdigest()[:12]
            new_id = f"bidx{digest}"
            suffix = 1
            while new_id in destination or any(new_id == item[1] for item in new_styles):
                new_id = f"bidx{digest}_{suffix}"
                suffix += 1
            mapping[old_id] = new_id
            target = clone
        target.set(qn("w:styleId"), mapping[old_id])
        if target.get(qn("w:default")) is not None:
            del target.attrib[qn("w:default")]
        for num_id in xp(target, ".//w:numPr/w:numId"):
            old_num = num_id.get(qn("w:val"))
            if old_num in number_map:
                num_id.set(qn("w:val"), str(number_map[old_num]))
        new_styles.append((target, mapping[old_id]))
    for target, new_id in new_styles:
        for node in xp(target, "./w:basedOn | ./w:next | ./w:link"):
            old_value = node.get(qn("w:val"))
            if old_value in mapping:
                node.set(qn("w:val"), mapping[old_value])
        destination_root.append(target)
        destination[new_id] = target
    return mapping


def next_drawing_id(document: Any) -> int:
    values = [
        int(value)
        for value in xp(
            document._element,
            ".//wp:docPr/@id",
            {"wp": "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"},
        )
        if str(value).isdigit()
    ]
    return max(values + [0]) + 1


def unique_drawing_ids(document: Any, elements: list[Any]) -> None:
    next_id = next_drawing_id(document)
    for element in elements:
        for node in xp(
            element,
            ".//wp:docPr",
            {"wp": "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"},
        ):
            node.set("id", str(next_id))
            next_id += 1


def unwrap_orphan_hyperlinks(elements: list[Any], relationships: dict[str, str]) -> None:
    for element in elements:
        hyperlinks = xp(element, ".//w:hyperlink[@r:id]")
        for hyperlink in hyperlinks:
            rel_id = hyperlink.get(R_ID)
            if rel_id in relationships:
                continue
            parent = hyperlink.getparent()
            if parent is None:
                continue
            index = parent.index(hyperlink)
            for child in list(hyperlink):
                hyperlink.remove(child)
                parent.insert(index, child)
                index += 1
            parent.remove(hyperlink)


def materialize_fragment(
    document: Any,
    vault: Path,
    lawyer_record: dict[str, Any],
    requested_name: str,
) -> tuple[list[Any], list[str], list[dict[str, str]]]:
    folder = canonical(vault / lawyer_record["folder"])
    try:
        folder.relative_to(canonical(vault))
    except ValueError as exc:
        raise ValueError("律师目录不安全。") from exc
    if not folder.is_dir():
        raise ValueError(f"律师目录不存在：{folder}")
    fragment_path = verify_inside(folder / "resume_fragment.xml", folder, "简历 XML 越过律师目录。")
    fragment = etree.parse(str(fragment_path)).getroot()
    if fragment.tag != f"{{{BID}}}fragment":
        raise ValueError(f"不是有效的标书简历片段：{fragment_path}")
    meta_name = xp(fragment, "string(./bid:meta/@lawyer_name)")
    if meta_name != requested_name or lawyer_record.get("name") != requested_name:
        raise ValueError(
            f"检测到姓名串稿：请求 {requested_name!r}，素材库登记 {lawyer_record.get('name')!r}，"
            f"XML 片段实际为 {meta_name!r}。"
        )
    image_rel_map: dict[str, str] = {}
    imported_assets: list[dict[str, str]] = []
    for item in xp(fragment, "./bid:relationships/bid:image"):
        old_id = item.get("source_rel_id")
        relative = item.get("asset")
        if not old_id or not relative:
            continue
        asset_path = verify_inside(folder / relative, folder, f"片段图片路径越界：{relative}")
        new_id, _ = document.part.get_or_add_image(str(asset_path))
        image_rel_map[old_id] = new_id
        imported_assets.append(
            {
                "asset": relative,
                "source_sha256": sha256_file(asset_path),
                "source_path": str(asset_path),
            }
        )
    clones = [copy.deepcopy(child) for child in xp(fragment, "./bid:content/*")]
    for clone in clones:
        for node in xp(clone, ".//a:blip"):
            for attribute in (R_EMBED, R_LINK):
                old_id = node.get(attribute)
                if old_id in image_rel_map:
                    node.set(R_EMBED, image_rel_map[old_id])
                    if R_LINK in node.attrib:
                        del node.attrib[R_LINK]
        for node in xp(clone, ".//v:imagedata", {"v": "urn:schemas-microsoft-com:vml"}):
            old_id = node.get(R_ID)
            if old_id in image_rel_map:
                node.set(R_ID, image_rel_map[old_id])
    unwrap_orphan_hyperlinks(clones, image_rel_map)
    number_map = import_numbering(document, fragment)
    for clone in clones:
        for num_id in xp(clone, ".//w:numPr/w:numId"):
            old_value = num_id.get(W_VAL)
            if old_value in number_map:
                num_id.set(W_VAL, str(number_map[old_value]))
    style_map = import_styles(document, fragment, number_map)
    for clone in clones:
        for node in xp(clone, ".//w:pStyle | .//w:rStyle | .//w:tblStyle"):
            old_value = node.get(W_VAL)
            if old_value in style_map:
                node.set(W_VAL, style_map[old_value])
    unique_drawing_ids(document, clones)
    return clones, [], imported_assets


def make_page_break_paragraph() -> Any:
    paragraph = OxmlElement("w:p")
    run = OxmlElement("w:r")
    page_break = OxmlElement("w:br")
    page_break.set(qn("w:type"), "page")
    run.append(page_break)
    paragraph.append(run)
    return paragraph


def locate_anchor(
    document: Any, anchor: str, occurrence: int | None
) -> tuple[Any, str, int, int]:
    hits = find_literal_occurrences(document, anchor)
    if not hits:
        raise ValueError(f"未找到插入锚点：{anchor!r}")
    if occurrence is None:
        if len(hits) > 1:
            raise ValueError(f"插入锚点 {anchor!r} 出现 {len(hits)} 次，请配置 occurrence。")
        chosen = hits[0]
    else:
        if not isinstance(occurrence, int) or not 1 <= occurrence <= len(hits):
            raise ValueError(f"锚点 {anchor!r} 的 occurrence={occurrence!r} 无效，共 {len(hits)} 处。")
        chosen = hits[occurrence - 1]
    paragraph, location, segments, start = chosen
    return paragraph, location, start, start + len(anchor)


def insert_after_or_replace(
    anchor_paragraph: Any,
    elements: list[Any],
    replace_anchor: bool,
    position: str = "after",
) -> None:
    parent = anchor_paragraph.getparent()
    index = parent.index(anchor_paragraph)
    insertion_index = index if replace_anchor or position == "before" else index + 1
    for element in elements:
        parent.insert(insertion_index, element)
        insertion_index += 1
    if replace_anchor:
        parent.remove(anchor_paragraph)


def process_resume_insertions(
    document: Any,
    config: dict[str, Any],
    vault: Path,
    report: dict[str, Any],
) -> None:
    manifest = load_vault_manifest(vault)
    specs = config.get("resume_insertions", [])
    if not isinstance(specs, list):
        raise ValueError("resume_insertions 必须是列表。")
    for spec_index, spec in enumerate(specs):
        if not isinstance(spec, dict):
            raise ValueError(f"resume_insertions[{spec_index}] 必须是对象。")
        names = spec.get("names")
        if names is None and spec.get("name"):
            names = [spec["name"]]
        if not isinstance(names, list) or not names or any(not str(name).strip() for name in names):
            raise ValueError(f"resume_insertions[{spec_index}] 缺少非空 names 列表。")
        anchor = str(spec.get("anchor", "")).strip()
        if not anchor:
            raise ValueError(f"resume_insertions[{spec_index}] 缺少 anchor。")
        anchor_paragraph, location, start, end = locate_anchor(
            document, anchor, spec.get("occurrence")
        )
        parent = anchor_paragraph.getparent()
        insert_index = parent.index(anchor_paragraph)
        replace_anchor = bool(spec.get("replace_anchor", True))
        position = str(spec.get("position", "after"))
        if position not in {"after", "before"}:
            raise ValueError("resume position 只能是 after 或 before。")
        if replace_anchor or position == "before":
            insert_index = parent.index(anchor_paragraph)
        else:
            insert_index = parent.index(anchor_paragraph) + 1
        all_clones: list[Any] = []
        for name_index, raw_name in enumerate(names):
            name = str(raw_name).strip()
            record = find_vault_lawyer(manifest, name)
            clones, warnings, assets = materialize_fragment(document, vault, record, name)
            if name_index and spec.get("page_break_between", True):
                parent.insert(insert_index, make_page_break_paragraph())
                insert_index += 1
            for clone in clones:
                parent.insert(insert_index, clone)
                insert_index += 1
            all_clones.extend(clones)
            report["resume_assets"].extend(assets)
            report["warnings"].extend(warnings)
        if replace_anchor:
            parent.remove(anchor_paragraph)
        report["resume_insertions"].append(
            {
                "anchor": anchor,
                "location": location,
                "names": names,
                "elements_inserted": len(all_clones),
                "replaced_anchor": replace_anchor,
            }
        )


def resolve_asset_from_vault(
    vault: Path, manifest: dict[str, Any], asset_id: str
) -> tuple[Path, str]:
    for item in manifest.get("firm_assets", []):
        if item.get("asset_id") == asset_id:
            path = verify_inside(vault / str(item.get("path", "")), vault, "律所素材路径越界。")
            digest = sha256_file(path)
            if digest != item.get("sha256"):
                raise ValueError(f"律所素材 {asset_id} 的 SHA-256 与 manifest 不符。")
            return path, digest
    raise ValueError(f"素材库中没有 asset_id={asset_id!r}。")


def process_images(
    document: Any,
    config: dict[str, Any],
    config_dir: Path,
    vault: Path | None,
    report: dict[str, Any],
) -> None:
    specs = config.get("images", [])
    if not isinstance(specs, list):
        raise ValueError("images 必须是列表。")
    manifest = load_vault_manifest(vault) if vault else None
    for spec_index, spec in enumerate(specs):
        if not isinstance(spec, dict):
            raise ValueError(f"images[{spec_index}] 必须是对象。")
        anchor = str(spec.get("anchor", "")).strip()
        if not anchor:
            raise ValueError(f"images[{spec_index}] 缺少 anchor。")
        anchor_paragraph, location, start, end = locate_anchor(
            document, anchor, spec.get("occurrence")
        )
        path_value = spec.get("path")
        asset_id = spec.get("asset_id")
        if path_value:
            image_path = resolve_path(str(path_value), config_dir)
            if not image_path.is_file():
                raise ValueError(f"图片不存在：{image_path}")
            digest = sha256_file(image_path)
        elif asset_id:
            if not vault or manifest is None:
                raise ValueError("使用 asset_id 时必须提供 --vault。")
            image_path, digest = resolve_asset_from_vault(vault, manifest, str(asset_id))
        else:
            raise ValueError(f"images[{spec_index}] 必须提供 path 或 asset_id。")
        parent = anchor_paragraph.getparent()
        index = parent.index(anchor_paragraph)
        insert_index = index if spec.get("replace_anchor", True) or spec.get("position", "after") == "before" else index + 1
        width = float(spec["width_cm"]) if spec.get("width_cm") is not None else None
        height = float(spec["height_cm"]) if spec.get("height_cm") is not None else None
        if width is not None and width <= 0 or height is not None and height <= 0:
            raise ValueError("图片宽高必须大于 0。")
        before_count = len(document.paragraphs)
        shape = document.add_picture(
            str(image_path),
            width=Cm(width) if width is not None else None,
            height=Cm(height) if height is not None else None,
        )
        if len(document.paragraphs) <= before_count:
            raise RuntimeError("无法取得刚插入图片的段落。")
        picture_paragraph = document.paragraphs[-1]._p
        parent.remove(picture_paragraph)
        picture_paragraph_parent = docx_body(document)
        if picture_paragraph.getparent() is not picture_paragraph_parent and picture_paragraph.getparent() is not None:
            picture_paragraph.getparent().remove(picture_paragraph)
        parent.insert(insert_index, picture_paragraph)
        insert_index += 1
        wrapper = Paragraph(picture_paragraph, document._body)
        wrapper.alignment = {
            "left": WD_ALIGN_PARAGRAPH.LEFT,
            "center": WD_ALIGN_PARAGRAPH.CENTER,
            "right": WD_ALIGN_PARAGRAPH.RIGHT,
        }.get(str(spec.get("align", "center")), WD_ALIGN_PARAGRAPH.CENTER)
        caption = str(spec.get("caption", "")).strip()
        if caption:
            caption_paragraph = OxmlElement("w:p")
            properties = OxmlElement("w:pPr")
            justification = OxmlElement("w:jc")
            justification.set(qn("w:val"), "center")
            properties.append(justification)
            caption_paragraph.append(properties)
            run = OxmlElement("w:r")
            text_node = OxmlElement("w:t")
            text_node.text = caption
            run.append(text_node)
            caption_paragraph.append(run)
            parent.insert(insert_index, caption_paragraph)
            insert_index += 1
        if spec.get("replace_anchor", True):
            parent.remove(anchor_paragraph)
        report["direct_images"].append(
            {
                "anchor": anchor,
                "location": location,
                "source_path": str(image_path),
                "source_sha256": digest,
                "width_cm": width,
                "height_cm": height,
                "caption": caption,
            }
        )


def docx_body(document: Any) -> Any:
    return document._body._element


def add_title_paragraph(document: Any, anchor_paragraph: Any, title: str) -> Any:
    title_paragraph = OxmlElement("w:p")
    properties = OxmlElement("w:pPr")
    justification = OxmlElement("w:jc")
    justification.set(qn("w:val"), "center")
    properties.append(justification)
    title_paragraph.append(properties)
    run = OxmlElement("w:r")
    run_properties = OxmlElement("w:rPr")
    bold = OxmlElement("w:b")
    size = OxmlElement("w:sz")
    size.set(qn("w:val"), "32")
    fonts = OxmlElement("w:rFonts")
    fonts.set(qn("w:eastAsia"), "黑体")
    run_properties.extend((bold, fonts, size))
    run.append(run_properties)
    text = OxmlElement("w:t")
    text.text = title
    run.append(text)
    title_paragraph.append(run)
    return title_paragraph


def build_toc_field(level_count: int, display_text: str) -> list[Any]:
    runs: list[Any] = []

    def field_run(kind: str | None = None, instruction: str | None = None) -> Any:
        run = OxmlElement("w:r")
        if kind:
            field = OxmlElement("w:fldChar")
            field.set(qn("w:fldCharType"), kind)
            if kind == "begin":
                field.set(qn("w:dirty"), "true")
            run.append(field)
        elif instruction is not None:
            node = OxmlElement("w:instrText")
            node.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
            node.text = instruction
            run.append(node)
        else:
            node = OxmlElement("w:t")
            node.text = display_text
            run.append(node)
        return run

    runs.append(field_run(kind="begin"))
    runs.append(field_run(instruction=f' TOC \\o "1-{level_count}" \\h \\z \\u '))
    runs.append(field_run(kind="separate"))
    runs.append(field_run())
    runs.append(field_run(kind="end"))
    return runs


def clear_paragraph_content(paragraph: Any) -> None:
    for child in list(paragraph):
        if etree.QName(child).localname != "pPr":
            paragraph.remove(child)


def process_toc(document: Any, config: dict[str, Any], report: dict[str, Any]) -> None:
    specs = config.get("toc")
    if specs is None:
        return
    if isinstance(specs, dict):
        specs = [specs]
    if not isinstance(specs, list):
        raise ValueError("toc 必须是对象或列表。")
    for spec_index, spec in enumerate(specs):
        if not isinstance(spec, dict):
            raise ValueError(f"toc[{spec_index}] 必须是对象。")
        levels = spec.get("levels", 3)
        if levels not in {2, 3}:
            raise ValueError("TOC levels 只允许 2 或 3。2 级生成 1-2 级目录，3 级生成 1-3 级目录。")
        placeholder = str(spec.get("placeholder", spec.get("anchor", "{{目录}}"))).strip()
        paragraph, location, start, end = locate_anchor(
            document, placeholder, spec.get("occurrence")
        )
        original = paragraph_text(paragraph)
        before = original[:start]
        after = original[end:]
        clear_paragraph_content(paragraph)
        if before:
            run = OxmlElement("w:r")
            text = OxmlElement("w:t")
            text.text = before
            run.append(text)
            paragraph.append(run)
        for run in build_toc_field(levels, str(spec.get("display_text", "目录将在打开文档后更新"))):
            paragraph.append(run)
        if after:
            run = OxmlElement("w:r")
            text = OxmlElement("w:t")
            text.text = after
            run.append(text)
            paragraph.append(run)
        if spec.get("title"):
            parent = paragraph.getparent()
            parent.insert(parent.index(paragraph), add_title_paragraph(document, paragraph, str(spec["title"])))
        settings = document.settings.element
        update_fields = settings.find(qn("w:updateFields"))
        if update_fields is None:
            update_fields = OxmlElement("w:updateFields")
            settings.append(update_fields)
        update_fields.set(qn("w:val"), "true")
        report["toc_fields"].append(
            {"location": location, "levels": levels, "placeholder": placeholder}
        )


def audit_embedded_images(output: Path, report: dict[str, Any]) -> None:
    embedded_hashes: set[str] = set()
    with zipfile.ZipFile(output) as archive:
        for name in archive.namelist():
            if name.startswith("word/media/") and not name.endswith("/"):
                payload = archive.read(name)
                embedded_hashes.add(hashlib.sha256(payload).hexdigest())
    expected = {
        item["source_sha256"]
        for item in [*report["resume_assets"], *report["direct_images"]]
        if item.get("source_sha256")
    }
    missing = sorted(expected - embedded_hashes)
    report["embedded_image_bytes_match"] = not missing
    report["missing_original_image_hashes"] = missing
    if missing:
        raise ValueError(
            "生成的 DOCX 未逐字节保留全部原图（可能是 python-docx 对图片格式进行了规范化）；"
            f"缺失哈希：{', '.join(item[:12] for item in missing)}"
        )


def scan_remaining_slots(document: Any) -> list[dict[str, Any]]:
    return [
        {
            "slot_id": slot.slot_id,
            "location": slot.location,
            "kind": slot.kind,
            "key": slot.key or None,
            "label": slot.label or None,
            "marker": slot.marker,
        }
        for slot in collect_slots(document)
    ]


def build_bid(args: argparse.Namespace) -> dict[str, Any]:
    config_path = canonical(Path(args.config))
    if not config_path.is_file():
        raise ValueError(f"配置文件不存在：{config_path}")
    config = load_config(config_path)
    config_dir = config_path.parent
    template_value = args.template or config.get("template")
    if not template_value:
        raise ValueError("未指定模板：请使用 --template 或配置 template。")
    template_path = canonical(Path(template_value)) if args.template else resolve_path(str(template_value), config_dir)
    output_value = args.output or config.get("output")
    if not output_value:
        raise ValueError("未指定输出：请使用 --output 或配置 output。")
    output_path = canonical(Path(output_value)) if args.output else resolve_path(str(output_value), config_dir)
    if template_path.suffix.lower() != ".docx":
        raise ValueError("模板必须是可编辑 .docx；PDF 图像页请先取得可编辑 Word 模板。")
    if output_path.suffix.lower() != ".docx":
        raise ValueError("输出文件扩展名必须是 .docx。")
    if not template_path.is_file():
        raise ValueError(f"模板不存在：{template_path}")
    if output_path == template_path:
        raise ValueError("输出路径不能覆盖模板；请另存新文件。")
    if output_path.exists() and not args.overwrite:
        raise ValueError(f"输出文件已存在：{output_path}。请使用 --overwrite。")
    vault = canonical(Path(args.vault)) if args.vault else (
        resolve_path(str(config["vault"]), config_dir) if config.get("vault") else None
    )
    document = Document(str(template_path))
    report: dict[str, Any] = {
        "schema_version": 1,
        "generated_at": utc_now(),
        "template": str(template_path),
        "template_sha256": sha256_file(template_path),
        "output": str(output_path),
        "fills": [],
        "resume_insertions": [],
        "direct_images": [],
        "resume_assets": [],
        "toc_fields": [],
        "warnings": [],
    }
    replacements, fill_warnings = prepare_fills(document, config)
    report["warnings"].extend(fill_warnings)
    apply_text_replacements(replacements)
    report["fills"] = [item["audit"] for item in replacements]
    process_resume_insertions(document, config, vault, report) if config.get("resume_insertions") else None
    process_images(document, config, config_dir, vault, report)
    process_toc(document, config, report)
    remaining = scan_remaining_slots(document)
    report["remaining_slots"] = remaining
    output_path.parent.mkdir(parents=True, exist_ok=True)
    temporary = output_path.with_name(f".{output_path.name}.{uuid.uuid4().hex}.writing")
    try:
        document.save(str(temporary))
        with zipfile.ZipFile(temporary) as archive:
            bad_entry = archive.testzip()
            if bad_entry:
                raise ValueError(f"生成文件压缩包校验失败：{bad_entry}")
        Document(str(temporary))
        audit_embedded_images(temporary, report)
        os.replace(temporary, output_path)
    finally:
        temporary.unlink(missing_ok=True)
    report["output_sha256"] = sha256_file(output_path)
    report["output_bytes"] = output_path.stat().st_size
    report["completed_at"] = utc_now()
    return report


def write_report(path: Path, report: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".writing")
    temporary.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def create_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="原位填充 DOCX 留空符、XML 深拷贝律师简历、插入高清原图并生成可更新 TOC 域。"
    )
    parser.add_argument("--template", help="可编辑模板 DOCX；未给时读取配置 template")
    parser.add_argument("--config", required=True, help="JSON 或 YAML 构建配置")
    parser.add_argument("--output", help="输出 DOCX；未给时读取配置 output")
    parser.add_argument("--vault", help="长期素材库目录；未给时读取配置 vault 或 Skill 自带 knowledge_base")
    parser.add_argument("--overwrite", action="store_true", help="允许替换已有输出文件（绝不覆盖模板）")
    parser.add_argument("--report", help="构建审计 JSON 路径；默认不在磁盘写入额外报告")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = create_parser()
    args = parser.parse_args(argv)
    if not args.vault:
        default_vault = Path(__file__).resolve().parent.parent / "knowledge_base"
        args.vault = str(default_vault)
    try:
        report = build_bid(args)
        if args.report:
            report_path = canonical(Path(args.report))
            write_report(report_path, report)
            report_location = str(report_path)
        else:
            report_location = "未写入（使用 --report 可保存）"
    except Exception as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2
    print(
        f"已生成：{report['output']}\n"
        f"原位填充 {len(report['fills'])} 处；插入律师 {sum(len(item['names']) for item in report['resume_insertions'])} 人次；"
        f"高清图片 {len(report['direct_images'])} 张；TOC 域 {len(report['toc_fields'])} 个。"
    )
    if report["remaining_slots"]:
        print(f"提示：输出仍保留 {len(report['remaining_slots'])} 处未填留空符，可能是有意留空，请核对。")
    if report["warnings"]:
        print(f"告警 {len(report['warnings'])} 条，详见构建报告。")
    print(f"审计报告：{report_location}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
