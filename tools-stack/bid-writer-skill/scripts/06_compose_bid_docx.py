#!/usr/bin/env python3
"""从结构化 `bid_plan.yaml` 组装完整可编辑投标文件草稿。

本脚本负责文档工程，不负责法律推理：
* 正文、标题、表格内容由计划文件提供；
* 律师简历从同名素材库 XML 片段插入，保持姓名与原图归属；
* 直插图片保留原始字节并校验 SHA-256；
* 生成封面、目录域、分节、正文页脚、分级标题与表格；
* 对未决事项使用 `{{待确认:事项}}` 显式标记，不静默补造事实。
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import re
import sys
import uuid
import zipfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml
from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Emu, Pt, RGBColor


W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
W = f"{{{W_NS}}}"
PENDING_RE = re.compile(r"\{\{\s*待确认\s*[:：]\s*([^{}\r\n]{1,120}?)\s*\}\}")
PLACEHOLDER_RE = re.compile(
    r"\{\{\s*(?!待确认\s*[:：])[^{}\r\n]{1,60}?\s*\}\}"
    r"|【\s*(?:待填写|待填|填写|待补充|待定)\s*[:：]?[^】\r\n]{0,60}】"
    r"|\[\[\s*[^\[\]\r\n]{1,60}?\s*\]\]"
    r"|[_＿]{2,}"
    r"|[（(]\s*[）)]|\[\s*\]|【\s*】"
)

DEFAULTS: dict[str, Any] = {
    "page": {
        "width_cm": 21.0,
        "height_cm": 29.7,
        "margin_top_cm": 2.54,
        "margin_bottom_cm": 2.54,
        "margin_left_cm": 2.8,
        "margin_right_cm": 2.6,
    },
    "fonts": {
        "body_east_asia": "宋体",
        "body_latin": "Times New Roman",
        "body_size_pt": 12,
        "heading_east_asia": "黑体",
        "heading_latin": "Times New Roman",
        "heading_sizes_pt": {"1": 18, "2": 15, "3": 13, "4": 12},
        "table_size_pt": 10.5,
    },
    "toc": {
        "enabled": True,
        "levels": 2,
        "title": "目录",
        "placeholder": "打开文档后更新目录",
    },
    "footer": {"enabled": True, "prefix": "", "suffix": ""},
}


def utc_now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def norm(text: Any) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


def merged(base: dict[str, Any], override: dict[str, Any] | None) -> dict[str, Any]:
    result = json.loads(json.dumps(base, ensure_ascii=False))
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = merged(result[key], value)
        else:
            result[key] = value
    return result


def resolve_path(value: str | Path, base: Path) -> Path:
    path = Path(value).expanduser()
    return (path if path.is_absolute() else base / path).resolve()


def load_config(path: Path) -> dict[str, Any]:
    raw = path.read_text(encoding="utf-8-sig")
    if path.suffix.lower() == ".json":
        payload = json.loads(raw)
    else:
        payload = yaml.safe_load(raw)
    if not isinstance(payload, dict):
        raise ValueError("bid_plan 顶层必须是对象。")
    if int(payload.get("schema_version", 0)) != 1:
        raise ValueError("bid_plan 仅支持 schema_version: 1。")
    return payload


def load_build_module() -> Any:
    path = Path(__file__).with_name("04_build_bid_docx.py")
    if not path.is_file():
        raise RuntimeError(f"缺少同目录构建模块：{path}")
    spec = importlib.util.spec_from_file_location("bid_build_module_04", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"无法加载构建模块：{path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def set_east_asia_font(rpr: Any, east_asia: str, latin: str) -> None:
    fonts = rpr.find(qn("w:rFonts"))
    if fonts is None:
        fonts = OxmlElement("w:rFonts")
        rpr.insert(0, fonts)
    fonts.set(qn("w:ascii"), latin)
    fonts.set(qn("w:hAnsi"), latin)
    fonts.set(qn("w:eastAsia"), east_asia)


def style_font(style: Any, east_asia: str, latin: str, size_pt: float, bold: bool | None = None) -> None:
    style.font.name = latin
    style.font.size = Pt(size_pt)
    style.font.color.rgb = RGBColor(0, 0, 0)
    if bold is not None:
        style.font.bold = bold
    rpr = style.element.get_or_add_rPr()
    set_east_asia_font(rpr, east_asia, latin)


def configure_styles(document: Any, fonts: dict[str, Any]) -> None:
    if "Normal" in [style.name for style in document.styles]:
        normal = document.styles["Normal"]
        style_font(
            normal,
            str(fonts["body_east_asia"]),
            str(fonts["body_latin"]),
            float(fonts["body_size_pt"]),
        )
        normal.paragraph_format.space_before = Pt(0)
        normal.paragraph_format.space_after = Pt(0)
        normal.paragraph_format.line_spacing = 1.25
    heading_sizes = fonts["heading_sizes_pt"]
    for level in range(1, 5):
        name = f"Heading {level}"
        try:
            style = document.styles[name]
        except KeyError:
            continue
        style_font(
            style,
            str(fonts["heading_east_asia"]),
            str(fonts["heading_latin"]),
            float(heading_sizes.get(str(level), heading_sizes.get(level, 12))),
            bold=True,
        )
        style.paragraph_format.keep_with_next = True
        style.paragraph_format.space_before = Pt(12 if level <= 2 else 8)
        style.paragraph_format.space_after = Pt(6 if level <= 2 else 4)


def heading_size(fonts: dict[str, Any], level: int) -> float:
    sizes = fonts["heading_sizes_pt"]
    return float(sizes.get(str(level), sizes.get(level, 12)))


def clear_template_body(document: Any) -> None:
    body = document._body._element
    for child in list(body):
        if child.tag != qn("w:sectPr"):
            body.remove(child)
    sect_pr = body.find(qn("w:sectPr"))
    if sect_pr is not None:
        for tag in ("w:headerReference", "w:footerReference"):
            for item in list(sect_pr.findall(qn(tag))):
                sect_pr.remove(item)


def configure_section(section: Any, page: dict[str, Any]) -> None:
    section.page_width = Cm(float(page["width_cm"]))
    section.page_height = Cm(float(page["height_cm"]))
    section.top_margin = Cm(float(page["margin_top_cm"]))
    section.bottom_margin = Cm(float(page["margin_bottom_cm"]))
    section.left_margin = Cm(float(page["margin_left_cm"]))
    section.right_margin = Cm(float(page["margin_right_cm"]))


def append_raw(document: Any, element: Any) -> None:
    body = document._body._element
    sect_pr = body.find(qn("w:sectPr"))
    if sect_pr is None:
        body.append(element)
    else:
        body.insert(body.index(sect_pr), element)


def page_break(document: Any) -> None:
    paragraph = OxmlElement("w:p")
    run = OxmlElement("w:r")
    br = OxmlElement("w:br")
    br.set(qn("w:type"), "page")
    run.append(br)
    paragraph.append(run)
    append_raw(document, paragraph)


def alignment_value(name: str | None) -> WD_ALIGN_PARAGRAPH:
    mapping = {
        "left": WD_ALIGN_PARAGRAPH.LEFT,
        "center": WD_ALIGN_PARAGRAPH.CENTER,
        "right": WD_ALIGN_PARAGRAPH.RIGHT,
        "justify": WD_ALIGN_PARAGRAPH.JUSTIFY,
        "both": WD_ALIGN_PARAGRAPH.JUSTIFY,
    }
    return mapping.get(str(name or "justify").lower(), WD_ALIGN_PARAGRAPH.JUSTIFY)


def apply_run_font(
    run: Any,
    fonts: dict[str, Any],
    *,
    east_asia: str | None = None,
    latin: str | None = None,
    size_pt: float | None = None,
    bold: bool | None = None,
    italic: bool | None = None,
) -> None:
    east = east_asia or str(fonts["body_east_asia"])
    west = latin or str(fonts["body_latin"])
    run.font.name = west
    run.font.size = Pt(size_pt if size_pt is not None else float(fonts["body_size_pt"]))
    run.font.color.rgb = RGBColor(0, 0, 0)
    if bold is not None:
        run.bold = bold
    if italic is not None:
        run.italic = italic
    rpr = run._element.get_or_add_rPr()
    set_east_asia_font(rpr, east, west)


def add_runs(paragraph: Any, spec: dict[str, Any], fonts: dict[str, Any]) -> None:
    raw_runs = spec.get("runs")
    if raw_runs is None:
        raw_runs = [{"text": str(spec.get("text", ""))}]
    if not isinstance(raw_runs, list):
        raise ValueError("paragraph.runs 必须是列表。")
    for item in raw_runs:
        if isinstance(item, str):
            item = {"text": item}
        text = str(item.get("text", ""))
        run = paragraph.add_run(text)
        apply_run_font(
            run,
            fonts,
            size_pt=item.get("font_size_pt", spec.get("font_size_pt")),
            bold=item.get("bold", spec.get("bold")),
            italic=item.get("italic", spec.get("italic")),
        )
        if item.get("underline", spec.get("underline")):
            run.underline = True


def add_rich_paragraph(document: Any, spec: dict[str, Any], fonts: dict[str, Any]) -> Any:
    requested_style = str(spec.get("style", "Normal") or "Normal")
    try:
        paragraph = document.add_paragraph(style=requested_style)
    except KeyError:
        paragraph = document.add_paragraph(style="Normal")
    paragraph.alignment = alignment_value(spec.get("align"))
    fmt = paragraph.paragraph_format
    if spec.get("page_break_before"):
        fmt.page_break_before = True
    if spec.get("keep_with_next"):
        fmt.keep_with_next = True
    if spec.get("space_before_pt") is not None:
        fmt.space_before = Pt(float(spec["space_before_pt"]))
    if spec.get("space_after_pt") is not None:
        fmt.space_after = Pt(float(spec["space_after_pt"]))
    if spec.get("line_spacing") is not None:
        fmt.line_spacing = float(spec["line_spacing"])
    if spec.get("first_line_indent_cm") is not None:
        fmt.first_line_indent = Cm(float(spec["first_line_indent_cm"]))
    elif spec.get("first_line_indent_chars") is not None:
        size = float(spec.get("font_size_pt", fonts["body_size_pt"]))
        fmt.first_line_indent = Pt(size * float(spec["first_line_indent_chars"]))
    if spec.get("left_indent_cm") is not None:
        fmt.left_indent = Cm(float(spec["left_indent_cm"]))
    add_runs(paragraph, spec, fonts)
    return paragraph


def add_cover(document: Any, plan: dict[str, Any], fonts: dict[str, Any]) -> None:
    document_cfg = plan.get("document", {})
    cover_cfg = plan.get("cover") or {}
    if cover_cfg is False:
        return
    if not isinstance(cover_cfg, dict):
        raise ValueError("cover 必须是对象或 false。")
    title = str(cover_cfg.get("title", document_cfg.get("title", ""))).strip()
    if not title:
        raise ValueError("启用封面时 document.title 或 cover.title 不能为空。")
    for _ in range(int(cover_cfg.get("top_spacing_lines", 3))):
        document.add_paragraph()
    title_p = document.add_paragraph()
    title_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    title_p.paragraph_format.space_after = Pt(18)
    run = title_p.add_run(title)
    apply_run_font(
        run,
        fonts,
        east_asia=str(fonts["heading_east_asia"]),
        size_pt=float(cover_cfg.get("title_size_pt", 24)),
        bold=True,
    )
    doc_kind = str(cover_cfg.get("doc_kind", document_cfg.get("doc_kind", "投 标 文 件")))
    kind_p = document.add_paragraph()
    kind_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    kind_p.paragraph_format.space_before = Pt(24)
    kind_p.paragraph_format.space_after = Pt(12)
    run = kind_p.add_run(doc_kind)
    apply_run_font(
        run,
        fonts,
        east_asia=str(fonts["heading_east_asia"]),
        size_pt=float(cover_cfg.get("doc_kind_size_pt", 34)),
        bold=True,
    )
    copy_label = str(cover_cfg.get("copy_label", document_cfg.get("copy_label", ""))).strip()
    if copy_label:
        p = document.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = p.add_run(copy_label)
        apply_run_font(run, fonts, size_pt=float(cover_cfg.get("copy_label_size_pt", 16)))
    for _ in range(int(cover_cfg.get("middle_spacing_lines", 3))):
        document.add_paragraph()

    lines = cover_cfg.get("lines")
    if lines is None:
        lines = []
        if document_cfg.get("bidder"):
            lines.append(
                {
                    "runs": [
                        {"text": str(cover_cfg.get("bidder_label", "投标人：")), "bold": True},
                        {"text": str(document_cfg["bidder"])},
                    ]
                }
            )
        if document_cfg.get("representative") or cover_cfg.get("show_representative", True):
            lines.append(
                {
                    "runs": [
                        {"text": str(cover_cfg.get("representative_label", "法定代表人或其委托代理人：")), "bold": True},
                        {"text": str(document_cfg.get("representative", "") or "                    ")},
                    ]
                }
            )
        if document_cfg.get("date"):
            lines.append({"text": str(document_cfg["date"])})
    if not isinstance(lines, list):
        raise ValueError("cover.lines 必须是列表。")
    for line in lines:
        if isinstance(line, str):
            line = {"text": line, "align": "center"}
        paragraph = add_rich_paragraph(
            document,
            {"align": "center", "space_after_pt": 6, **line},
            fonts,
        )
        paragraph.paragraph_format.keep_with_next = False


def add_field(paragraph: Any, instruction: str, placeholder: str, fonts: dict[str, Any]) -> None:
    run = paragraph.add_run()
    begin = OxmlElement("w:fldChar")
    begin.set(qn("w:fldCharType"), "begin")
    begin.set(qn("w:dirty"), "true")
    run._r.append(begin)
    run = paragraph.add_run()
    instr = OxmlElement("w:instrText")
    instr.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    instr.text = instruction
    run._r.append(instr)
    run = paragraph.add_run()
    separate = OxmlElement("w:fldChar")
    separate.set(qn("w:fldCharType"), "separate")
    run._r.append(separate)
    run = paragraph.add_run(placeholder)
    apply_run_font(run, fonts)
    run = paragraph.add_run()
    end = OxmlElement("w:fldChar")
    end.set(qn("w:fldCharType"), "end")
    run._r.append(end)


def add_toc(document: Any, toc_cfg: dict[str, Any], fonts: dict[str, Any]) -> None:
    if not toc_cfg.get("enabled", True):
        return
    levels = int(toc_cfg.get("levels", 2))
    if levels not in {2, 3}:
        raise ValueError("toc.levels 只允许 2 或 3。")
    title = str(toc_cfg.get("title", "目录"))
    title_p = document.add_paragraph()
    title_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    title_p.paragraph_format.space_after = Pt(12)
    run = title_p.add_run(title)
    apply_run_font(
        run,
        fonts,
        east_asia=str(fonts["heading_east_asia"]),
        size_pt=float(toc_cfg.get("title_size_pt", 16)),
        bold=True,
    )
    toc_p = document.add_paragraph()
    add_field(
        toc_p,
        f' TOC \\o "1-{levels}" \\h \\z \\u ',
        str(toc_cfg.get("placeholder", "打开文档后更新目录")),
        fonts,
    )
    settings = document.settings.element
    update_fields = settings.find(qn("w:updateFields"))
    if update_fields is None:
        update_fields = OxmlElement("w:updateFields")
        settings.append(update_fields)
    update_fields.set(qn("w:val"), "true")


def add_page_footer(section: Any, footer_cfg: dict[str, Any], fonts: dict[str, Any]) -> None:
    if not footer_cfg.get("enabled", True):
        return
    section.footer.is_linked_to_previous = False
    footer = section.footer
    paragraph = footer.paragraphs[0] if footer.paragraphs else footer.add_paragraph()
    for child in list(paragraph._p):
        if child.tag != qn("w:pPr"):
            paragraph._p.remove(child)
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    prefix = str(footer_cfg.get("prefix", ""))
    if prefix:
        run = paragraph.add_run(prefix)
        apply_run_font(run, fonts, size_pt=float(footer_cfg.get("font_size_pt", 9)))
    add_field(paragraph, " PAGE ", "1", fonts)
    suffix = str(footer_cfg.get("suffix", ""))
    if suffix:
        run = paragraph.add_run(suffix)
        apply_run_font(run, fonts, size_pt=float(footer_cfg.get("font_size_pt", 9)))


def set_cell_margins(table: Any) -> None:
    tbl_pr = table._tbl.tblPr
    margins = tbl_pr.find(qn("w:tblCellMar"))
    if margins is None:
        margins = OxmlElement("w:tblCellMar")
        tbl_pr.append(margins)
    for edge, value in (("top", "40"), ("left", "80"), ("bottom", "40"), ("right", "80")):
        node = margins.find(qn(f"w:{edge}"))
        if node is None:
            node = OxmlElement(f"w:{edge}")
            margins.append(node)
        node.set(qn("w:w"), value)
        node.set(qn("w:type"), "dxa")


def set_table_borders(table: Any) -> None:
    tbl_pr = table._tbl.tblPr
    existing = tbl_pr.find(qn("w:tblBorders"))
    if existing is not None:
        tbl_pr.remove(existing)
    borders = OxmlElement("w:tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        node = OxmlElement(f"w:{edge}")
        node.set(qn("w:val"), "single")
        node.set(qn("w:sz"), "4")
        node.set(qn("w:space"), "0")
        node.set(qn("w:color"), "auto")
        borders.append(node)
    tbl_pr.append(borders)


def set_row_flag(row: Any, tag: str) -> None:
    tr_pr = row._tr.get_or_add_trPr()
    node = tr_pr.find(qn(f"w:{tag}"))
    if node is None:
        node = OxmlElement(f"w:{tag}")
        tr_pr.append(node)


def cell_spec(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return dict(value)
    return {"text": "" if value is None else str(value)}


def set_cell_content(
    cell: Any,
    value: Any,
    *,
    fonts: dict[str, Any],
    default_align: str,
    default_bold: bool = False,
    font_size_pt: float | None = None,
) -> None:
    spec = cell_spec(value)
    text = str(spec.get("text", ""))
    # 保留首段，其余清空；合并单元格后也调用本函数重建内容。
    paragraphs = list(cell.paragraphs)
    first = paragraphs[0]
    for extra in paragraphs[1:]:
        cell._tc.remove(extra._p)
    for child in list(first._p):
        if child.tag != qn("w:pPr"):
            first._p.remove(child)
    align = spec.get("align", default_align)
    first.alignment = alignment_value(align)
    first.paragraph_format.space_before = Pt(0)
    first.paragraph_format.space_after = Pt(0)
    first.paragraph_format.line_spacing = 1.0
    lines = text.split("\n")
    for index, line in enumerate(lines):
        run = first.add_run(line)
        apply_run_font(
            run,
            fonts,
            size_pt=spec.get("font_size_pt", font_size_pt or fonts["table_size_pt"]),
            bold=spec.get("bold", default_bold),
            italic=spec.get("italic"),
        )
        if index < len(lines) - 1:
            run.add_break()
    cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER


def add_table(document: Any, spec: dict[str, Any], fonts: dict[str, Any], report: dict[str, Any]) -> Any:
    headers = spec.get("headers")
    rows = spec.get("rows", [])
    if headers is not None and not isinstance(headers, list):
        raise ValueError("table.headers 必须是列表。")
    if not isinstance(rows, list):
        raise ValueError("table.rows 必须是列表。")
    all_rows: list[list[Any]] = []
    if headers is not None:
        all_rows.append(list(headers))
    all_rows.extend(list(row) if isinstance(row, list) else [row] for row in rows)
    if not all_rows:
        raise ValueError("table 至少需要 headers 或 rows。")
    cols = max(len(row) for row in all_rows)
    for index, row in enumerate(all_rows):
        if len(row) < cols:
            all_rows[index] = row + [""] * (cols - len(row))
    table = document.add_table(rows=len(all_rows), cols=cols)
    try:
        table.style = "Table Grid"
    except KeyError:
        pass
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = False
    set_table_borders(table)
    set_cell_margins(table)

    section = document.sections[-1]
    usable_width_emu = (
        int(section.page_width) - int(section.left_margin) - int(section.right_margin)
    )
    page_width_cm = Emu(usable_width_emu).cm
    widths = spec.get("widths_cm")
    if widths is None:
        widths = [round(page_width_cm / cols, 3)] * cols
    if not isinstance(widths, list) or len(widths) != cols:
        raise ValueError(f"table.widths_cm 必须包含 {cols} 个数值。")
    for idx, width in enumerate(widths):
        table.columns[idx].width = Cm(float(width))

    font_size = float(spec.get("font_size_pt", fonts["table_size_pt"]))
    header_bold = bool(spec.get("header_bold", True))
    first_col_bold = bool(spec.get("first_col_bold", False))
    cant_split = bool(spec.get("cant_split", True))
    repeat_header = bool(spec.get("repeat_header", headers is not None))

    for r_idx, row_values in enumerate(all_rows):
        is_header = headers is not None and r_idx == 0
        for c_idx, value in enumerate(row_values):
            spec_item = cell_spec(value)
            default_bold = (is_header and header_bold) or (c_idx == 0 and first_col_bold)
            set_cell_content(
                table.cell(r_idx, c_idx),
                spec_item,
                fonts=fonts,
                default_align="center" if is_header else spec.get("cell_align", "left"),
                default_bold=default_bold,
                font_size_pt=font_size,
            )
        if cant_split:
            set_row_flag(table.rows[r_idx], "cantSplit")
    if repeat_header and headers is not None:
        set_row_flag(table.rows[0], "tblHeader")

    merges = spec.get("merges") or []
    if not isinstance(merges, list):
        raise ValueError("table.merges 必须是列表。")
    for merge in merges:
        if not isinstance(merge, dict) or "start" not in merge or "end" not in merge:
            raise ValueError("table.merges 每项必须包含 start 与 end，例如 start: [0,0]。")
        r1, c1 = [int(x) for x in merge["start"]]
        r2, c2 = [int(x) for x in merge["end"]]
        if not (0 <= r1 <= r2 < len(all_rows) and 0 <= c1 <= c2 < cols):
            raise ValueError(f"合并范围越界：{merge}")
        kept_value = cell_spec(all_rows[r1][c1])
        merged_cell = table.cell(r1, c1).merge(table.cell(r2, c2))
        set_cell_content(
            merged_cell,
            kept_value,
            fonts=fonts,
            default_align=str(spec.get("cell_align", "left")),
            default_bold=(r1 == 0 and headers is not None and header_bold),
            font_size_pt=font_size,
        )

    report["tables"].append(
        {
            "index": len(report["tables"]),
            "rows": len(all_rows),
            "cols": cols,
            "headers": [norm(item if not isinstance(item, dict) else item.get("text")) for item in (headers or [])],
            "source_refs": spec.get("source_refs", []),
        }
    )
    return table


def insert_resumes(
    document: Any,
    spec: dict[str, Any],
    vault: Path | None,
    report: dict[str, Any],
    build_module: Any,
) -> None:
    if vault is None or not vault.is_dir():
        raise ValueError("resume 块必须提供有效的 --vault 或 config.vault。")
    names = spec.get("names", spec.get("name"))
    if isinstance(names, str):
        names = [names]
    if not isinstance(names, list) or not names:
        raise ValueError("resume.names 必须是非空列表。")
    manifest = build_module.load_vault_manifest(vault)
    page_break_between = bool(spec.get("page_break_between", True))
    for index, raw_name in enumerate(names):
        name = str(raw_name).strip()
        record = build_module.find_vault_lawyer(manifest, name)
        if index and page_break_between:
            page_break(document)
        clones, warnings, assets = build_module.materialize_fragment(
            document, vault, record, name
        )
        for clone in clones:
            append_raw(document, clone)
        report["resume_assets"].extend(assets)
        report["warnings"].extend(warnings)
        report["resumes"].append(
            {
                "name": name,
                "elements_inserted": len(clones),
                "assets": len(assets),
                "source_refs": spec.get("source_refs", []),
            }
        )


def resolve_image_source(
    item: dict[str, Any],
    config_dir: Path,
    vault: Path | None,
    build_module: Any,
) -> tuple[Path, str]:
    if item.get("path"):
        path = resolve_path(str(item["path"]), config_dir)
        if not path.is_file():
            raise FileNotFoundError(f"图片不存在：{path}")
        return path, sha256_file(path)
    asset_id = item.get("asset_id")
    if asset_id:
        if vault is None or not vault.is_dir():
            raise ValueError("使用 asset_id 必须提供 --vault 或 config.vault。")
        manifest = build_module.load_vault_manifest(vault)
        path, digest = build_module.resolve_asset_from_vault(vault, manifest, str(asset_id))
        return Path(path), digest
    raise ValueError("image 项必须提供 path 或 asset_id。")


def insert_images(
    document: Any,
    items: list[dict[str, Any]],
    config_dir: Path,
    vault: Path | None,
    fonts: dict[str, Any],
    report: dict[str, Any],
    build_module: Any,
) -> None:
    if not isinstance(items, list):
        raise ValueError("images 必须是列表。")
    for item in items:
        if not isinstance(item, dict):
            raise ValueError("images 每项必须是对象。")
        path, digest = resolve_image_source(item, config_dir, vault, build_module)
        width = Cm(float(item["width_cm"])) if item.get("width_cm") is not None else None
        height = Cm(float(item["height_cm"])) if item.get("height_cm") is not None else None
        paragraph = document.add_paragraph()
        paragraph.alignment = alignment_value(item.get("align", "center"))
        paragraph.add_run().add_picture(str(path), width=width, height=height)
        caption = str(item.get("caption", "")).strip()
        if caption:
            cap = document.add_paragraph()
            cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
            run = cap.add_run(caption)
            apply_run_font(run, fonts, size_pt=9)
        report["direct_images"].append(
            {
                "path": str(path),
                "sha256": digest,
                "width_cm": item.get("width_cm"),
                "height_cm": item.get("height_cm"),
                "caption": caption,
            }
        )


def add_formatted_paragraph(
    document: Any, spec: dict[str, Any], fonts: dict[str, Any], report: dict[str, Any]
) -> None:
    paragraph = add_rich_paragraph(document, spec, fonts)
    report["paragraphs"] += 1
    if spec.get("source_refs"):
        report["source_refs"].append(
            {
                "kind": "paragraph",
                "section": report.get("_current_section", ""),
                "refs": spec.get("source_refs"),
                "text_preview": norm(spec.get("text", ""))[:100],
            }
        )
    if paragraph.text:
        report["text_characters"] += len(paragraph.text)


def normalize_plan_sections(plan: dict[str, Any]) -> list[dict[str, Any]]:
    sections = plan.get("sections", [])
    if not isinstance(sections, list):
        raise ValueError("plan.sections 必须是列表。")
    return sections


def collect_source_ids(source_map: dict[str, Any]) -> set[str]:
    identifiers: set[str] = set()
    for document in source_map.get("documents", []):
        doc_id = str(document.get("id", "")).strip()

        def add(value: Any) -> None:
            raw = str(value or "").strip()
            if not raw:
                return
            identifiers.add(raw)
            if doc_id:
                identifiers.add(f"{doc_id}:{raw}")

        for block in document.get("blocks", []):
            add(block.get("id"))
            for row in block.get("grid", []) or []:
                for cell in row:
                    if isinstance(cell, dict):
                        add(cell.get("id"))
        for heading in document.get("outline", []):
            add(heading.get("location"))
    return identifiers


def validate_source_refs(plan: dict[str, Any], allowed_ids: set[str], report: dict[str, Any]) -> None:
    def walk(value: Any) -> None:
        if isinstance(value, dict):
            refs = value.get("source_refs")
            if isinstance(refs, list):
                missing = [ref for ref in refs if ref not in allowed_ids]
                if missing:
                    raise ValueError(f"source_refs 引用不存在：{missing}")
            for child in value.values():
                walk(child)
        elif isinstance(value, list):
            for child in value:
                walk(child)

    walk(plan)
    report["source_map_validated"] = True


def collect_document_text(document: Any) -> str:
    parts = [paragraph.text for paragraph in document.paragraphs]
    for table in document.tables:
        for row in table.rows:
            parts.extend(cell.text for cell in row.cells)
    return "\n".join(parts)


def embedded_media_hashes(path: Path) -> set[str]:
    hashes: set[str] = set()
    with zipfile.ZipFile(path) as archive:
        for name in archive.namelist():
            if name.startswith("word/media/") and not name.endswith("/"):
                hashes.add(hashlib.sha256(archive.read(name)).hexdigest())
    return hashes


def verify_output(path: Path, report: dict[str, Any]) -> None:
    with zipfile.ZipFile(path) as archive:
        bad = archive.testzip()
        if bad:
            raise ValueError(f"生成 DOCX 压缩包损坏：{bad}")
    Document(path)
    expected_hashes = {
        item["sha256"]
        for item in report["direct_images"]
        if item.get("sha256")
    } | {
        item["source_sha256"]
        for item in report["resume_assets"]
        if item.get("source_sha256")
    }
    actual_hashes = embedded_media_hashes(path)
    missing = sorted(expected_hashes - actual_hashes)
    report["embedded_image_bytes_match"] = not missing
    report["missing_original_image_hashes"] = missing
    if missing:
        raise ValueError(
            "生成文档未逐字节保留全部原图，缺失哈希："
            + ", ".join(item[:12] for item in missing)
        )


def compose(args: argparse.Namespace) -> dict[str, Any]:
    config_path = Path(args.config).expanduser().resolve()
    if not config_path.is_file():
        raise FileNotFoundError(f"计划文件不存在：{config_path}")
    plan = load_config(config_path)
    config_dir = config_path.parent
    style_cfg = merged(DEFAULTS, plan.get("style"))
    fonts = style_cfg["fonts"]

    template_value = args.template or plan.get("template")
    template_path = resolve_path(str(template_value), config_dir) if template_value else None
    if template_path and not template_path.is_file():
        raise FileNotFoundError(f"样式模板不存在：{template_path}")
    if template_path:
        document = Document(template_path)
        clear_template_body(document)
    else:
        document = Document()
    configure_styles(document, fonts)
    configure_section(document.sections[0], style_cfg["page"])

    output_value = args.output or plan.get("output")
    if not output_value:
        raise ValueError("必须提供 --output 或 plan.output。")
    output_path = resolve_path(str(output_value), config_dir)
    if template_path and output_path == template_path:
        raise ValueError("输出路径不能覆盖样式模板。")
    if output_path.exists() and not args.overwrite:
        raise FileExistsError(f"输出已存在，如需替换请加 --overwrite：{output_path}")

    vault_value = args.vault or plan.get("vault")
    vault_path = resolve_path(str(vault_value), config_dir) if vault_value else None
    if vault_path is None:
        default_vault = Path(__file__).expanduser().resolve().parents[1] / "knowledge_base"
        vault_path = default_vault if default_vault.is_dir() else None
    if vault_path is not None and not vault_path.is_dir():
        raise FileNotFoundError(f"素材库不存在：{vault_path}")

    build_module = load_build_module()
    report: dict[str, Any] = {
        "schema_version": 1,
        "generated_at": utc_now(),
        "config": str(config_path),
        "config_sha256": sha256_file(config_path),
        "template": str(template_path) if template_path else None,
        "vault": str(vault_path) if vault_path else None,
        "output": str(output_path),
        "paragraphs": 0,
        "text_characters": 0,
        "tables": [],
        "headings": [],
        "resumes": [],
        "resume_assets": [],
        "direct_images": [],
        "source_refs": [],
        "warnings": [],
        "source_map_validated": False,
    }

    if args.source_map:
        source_map = json.loads(Path(args.source_map).read_text(encoding="utf-8"))
        validate_source_refs(plan, collect_source_ids(source_map), report)
    elif any(
        isinstance(block, dict) and block.get("source_refs")
        for section in plan.get("sections", [])
        if isinstance(section, dict)
        for block in ([section] + list(section.get("blocks", []) or []))
    ):
        report["warnings"].append("计划包含 source_refs，但未提供 --source-map 进行核验。")

    cover_cfg = plan.get("cover")
    cover_enabled = cover_cfg is not False and bool(
        (isinstance(cover_cfg, dict) and cover_cfg.get("enabled", True))
        or plan.get("document", {}).get("cover", False)
        or cover_cfg is None
    )
    toc_cfg = merged(DEFAULTS["toc"], plan.get("toc") if isinstance(plan.get("toc"), dict) else None)
    if plan.get("toc") is False:
        toc_cfg["enabled"] = False
    if cover_enabled:
        add_cover(document, plan, fonts)
    if cover_enabled and toc_cfg.get("enabled", True):
        page_break(document)
    if toc_cfg.get("enabled", True):
        add_toc(document, toc_cfg, fonts)

    if cover_enabled or toc_cfg.get("enabled", True):
        body_section = document.add_section(WD_SECTION.NEW_PAGE)
        configure_section(body_section, style_cfg["page"])
    else:
        body_section = document.sections[-1]
    add_page_footer(body_section, merged(DEFAULTS["footer"], style_cfg.get("footer")), fonts)

    sections = normalize_plan_sections(plan)
    for s_index, section in enumerate(sections):
        if not isinstance(section, dict):
            raise ValueError(f"sections[{s_index}] 必须是对象。")
        title = str(section.get("title", section.get("heading", ""))).strip()
        level = int(section.get("level", 1))
        if level not in {1, 2, 3, 4}:
            raise ValueError(f"sections[{s_index}].level 仅支持 1-4。")
        if not title:
            raise ValueError(f"sections[{s_index}] 缺少 title。")
        heading = document.add_paragraph(style=f"Heading {level}")
        heading.paragraph_format.keep_with_next = True
        if section.get("page_break_before"):
            heading.paragraph_format.page_break_before = True
        run = heading.add_run(title)
        apply_run_font(
            run,
            fonts,
            east_asia=str(fonts["heading_east_asia"]),
            size_pt=heading_size(fonts, level),
            bold=True,
        )
        report["headings"].append(
            {
                "level": level,
                "title": title,
                "source_refs": section.get("source_refs", []),
            }
        )
        report["text_characters"] += len(title)
        report["_current_section"] = title
        blocks = section.get("blocks", [])
        if not isinstance(blocks, list):
            raise ValueError(f"sections[{s_index}].blocks 必须是列表。")
        for b_index, block in enumerate(blocks):
            if isinstance(block, str):
                block = {"type": "paragraph", "text": block}
            if not isinstance(block, dict):
                raise ValueError(f"sections[{s_index}].blocks[{b_index}] 必须是对象或字符串。")
            kind = str(block.get("type", "paragraph")).lower()
            if kind in {"paragraph", "text"}:
                add_formatted_paragraph(document, block, fonts, report)
            elif kind in {"subheading", "heading"}:
                block_level = int(block.get("level", min(level + 1, 4)))
                paragraph = add_rich_paragraph(
                    document,
                    {
                        **block,
                        "style": f"Heading {block_level}",
                        "align": block.get("align", "left"),
                        "keep_with_next": block.get("keep_with_next", True),
                    },
                    fonts,
                )
                for run in paragraph.runs:
                    apply_run_font(
                        run,
                        fonts,
                        east_asia=str(fonts["heading_east_asia"]),
                        size_pt=float(
                            block.get("font_size_pt", heading_size(fonts, block_level))
                        ),
                        bold=True,
                    )
                report["headings"].append(
                    {
                        "level": block_level,
                        "title": str(block.get("text", "")),
                        "source_refs": block.get("source_refs", []),
                    }
                )
                report["text_characters"] += len(str(block.get("text", "")))
            elif kind == "table":
                add_table(document, block, fonts, report)
                if block.get("source_refs"):
                    report["source_refs"].append(
                        {
                            "kind": "table",
                            "section": title,
                            "refs": block.get("source_refs"),
                            "table_index": len(report["tables"]) - 1,
                        }
                    )
            elif kind == "resume":
                insert_resumes(document, block, vault_path, report, build_module)
            elif kind in {"images", "image"}:
                items = block.get("items")
                if items is None:
                    items = [block]
                insert_images(
                    document, items, config_dir, vault_path, fonts, report, build_module
                )
            elif kind == "page_break":
                page_break(document)
            else:
                raise ValueError(f"不支持的 block.type：{kind!r}")

    report.pop("_current_section", None)
    for table in document.tables:
        for row in table.rows:
            set_row_flag(row, "cantSplit")
    report["counts"] = {
        "headings": len(report["headings"]),
        "headings_by_level": dict(Counter(str(item["level"]) for item in report["headings"])),
        "paragraphs": report["paragraphs"],
        "tables": len(report["tables"]),
        "resumes": len(report["resumes"]),
        "direct_images": len(report["direct_images"]),
        "sections": len(document.sections),
        "source_refs": len(report["source_refs"]),
    }
    full_text = collect_document_text(document)
    report["pending_confirmations"] = sorted(
        {norm(match) for match in PENDING_RE.findall(full_text) if norm(match)}
    )
    report["remaining_placeholders"] = PLACEHOLDER_RE.findall(full_text)
    if report["remaining_placeholders"]:
        report["warnings"].append(
            f"仍有 {len(report['remaining_placeholders'])} 处非“待确认”占位符，请交付前处理。"
        )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    temporary = output_path.with_name(f".{output_path.stem}.{uuid.uuid4().hex}.tmp.docx")
    try:
        document.save(temporary)
        report["output_sha256"] = sha256_file(temporary)
        report["output_bytes"] = temporary.stat().st_size
        verify_output(temporary, report)
        os.replace(temporary, output_path)
    finally:
        if temporary.exists():
            temporary.unlink()
    report["output"] = str(output_path)
    if args.report:
        report_path = Path(args.report).expanduser().resolve()
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    return report


def create_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="从结构化 bid_plan.yaml 生成可编辑投标文件草稿。"
    )
    parser.add_argument("--config", required=True, help="bid_plan.yaml 或 JSON 计划")
    parser.add_argument("--output", help="输出 DOCX；未给时读取 plan.output")
    parser.add_argument("--template", help="可选样式模板 DOCX；只保留样式/主题，正文会清空")
    parser.add_argument("--vault", help="长期素材库；未给时读取 plan.vault 或 skill knowledge_base")
    parser.add_argument("--source-map", help="可选 source map JSON；用于核验 source_refs")
    parser.add_argument("--report", help="构建报告 JSON 路径")
    parser.add_argument("--overwrite", action="store_true", help="允许替换已有输出")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = create_parser().parse_args(argv)
    report = compose(args)
    print(f"OUTPUT={report['output']}")
    print(
        "COUNTS="
        + json.dumps(report["counts"], ensure_ascii=False, separators=(",", ":"))
    )
    print(f"PENDING_CONFIRMATIONS={len(report['pending_confirmations'])}")
    if report["warnings"]:
        print("WARNINGS:")
        for warning in report["warnings"]:
            print(f"- {warning}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
