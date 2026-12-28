#!/usr/bin/env python3
"""通用投标文件草稿质量门禁。

脚本面向任意 DOCX 标书草稿，检查结构、占位符、目录/页码域、表格跨页、
旧项目串稿词、修订/批注以及配置化的必需章节和关键词。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import zipfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml
from docx import Document
from docx.oxml.ns import qn
from lxml import etree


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
DATE_PLACEHOLDER_RE = re.compile(
    r"^(?:年\s*月\s*日|20\d{2}\s*年\s*(?:\d{0,2})?\s*月\s*(?:\d{1,2}|[_＿]{2,})?\s*日)$"
)

DEFAULT_QA: dict[str, Any] = {
    "banned_strings": [],
    "required_strings": [],
    "required_headings": [],
    "forbidden_headings": [],
    "required_keywords_by_heading": {},
    "max_placeholders": 0,
    "max_date_placeholders": None,
    "max_pending_confirmations": None,
    "max_blank_table_cells": None,
    "expected_headings_by_level": {},
    "min_tables": 0,
    "min_direct_images": 0,
    "min_media_files": 0,
    "min_sections": 1,
    "min_characters": 0,
    "require_toc": False,
    "require_update_fields": False,
    "require_footer_page_field": False,
    "require_cant_split": False,
    "require_repeat_header": False,
    "repeat_header_min_rows": 2,
    "forbid_tracked_changes": False,
    "forbid_comments": False,
    "forbid_hidden_text": False,
    "strict_plan_headings": False,
    "strict": False,
}


def utc_now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def compact(value: Any) -> str:
    return re.sub(r"\s+", "", str(value or ""))


def norm(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def paragraph_level(paragraph: Any) -> tuple[int | None, str]:
    try:
        style_name = paragraph.style.name if paragraph.style is not None else ""
    except Exception:
        style_name = ""
    ppr = paragraph._p.find(f"{W}pPr")
    if ppr is not None:
        outline = ppr.find(f"{W}outlineLvl")
        if outline is not None and str(outline.get(f"{W}val", "")).isdigit():
            return int(outline.get(f"{W}val")) + 1, style_name
    match = re.match(r"(?:Heading|标题)\s*([1-9])$", style_name.strip(), re.I)
    if match:
        return int(match.group(1)), style_name
    return None, style_name


def node_text(element: Any) -> str:
    return norm("".join(node.text or "" for node in element.iter(f"{W}t")))


def has_visual_object(element: Any) -> bool:
    for node in element.iter():
        if etree.QName(node).localname in {"drawing", "pict", "object"}:
            return True
    return False


def load_config(path: Path | None) -> dict[str, Any]:
    config = json.loads(json.dumps(DEFAULT_QA, ensure_ascii=False))
    if path is None:
        return config
    raw = path.read_text(encoding="utf-8-sig")
    payload = json.loads(raw) if path.suffix.lower() == ".json" else yaml.safe_load(raw)
    if payload is None:
        return config
    if not isinstance(payload, dict):
        raise ValueError("QA 配置顶层必须是对象。")
    for key, value in payload.items():
        if isinstance(value, dict) and isinstance(config.get(key), dict):
            config[key].update(value)
        else:
            config[key] = value
    return config


def plan_headings(plan: dict[str, Any]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for section in plan.get("sections", []) or []:
        if not isinstance(section, dict):
            continue
        title = str(section.get("title", section.get("heading", ""))).strip()
        if title:
            result.append({"level": int(section.get("level", 1)), "title": title})
        for block in section.get("blocks", []) or []:
            if not isinstance(block, dict):
                continue
            kind = str(block.get("type", "")).lower()
            if kind in {"subheading", "heading"}:
                block_title = str(block.get("text", "")).strip()
                if block_title:
                    result.append(
                        {
                            "level": int(block.get("level", min(int(section.get("level", 1)) + 1, 4))),
                            "title": block_title,
                        }
                    )
    return result


def analyze_docx(path: Path) -> dict[str, Any]:
    document = Document(path)
    entries: list[dict[str, Any]] = []
    heading_entries: list[dict[str, Any]] = []
    section_texts: list[dict[str, Any]] = []
    tables_info: list[dict[str, Any]] = []
    ordered_items: list[dict[str, Any]] = []
    blank_cells: list[dict[str, Any]] = []
    missing_cant_split: list[dict[str, Any]] = []
    missing_repeat_header: list[dict[str, Any]] = []
    paragraph_counter = 0
    table_counter = 0

    for child in document.element.body.iterchildren():
        tag = etree.QName(child).localname
        if tag == "p":
            p = document.paragraphs[paragraph_counter]
            location = f"P{paragraph_counter}"
            paragraph_counter += 1
            text = norm(p.text)
            if not text:
                continue
            level, style = paragraph_level(p)
            entry = {
                "location": location,
                "kind": "paragraph",
                "style": style,
                "text": text,
            }
            entries.append(entry)
            if level is not None:
                heading = {
                    "location": location,
                    "level": level,
                    "style": style,
                    "title": text,
                }
                heading_entries.append(heading)
                section_texts.append({"heading": heading, "texts": []})
            if section_texts:
                section_texts[-1]["texts"].append(text)
            ordered_items.append(
                {
                    "kind": "heading" if level is not None else "paragraph",
                    "level": level,
                    "text": text,
                }
            )
        elif tag == "tbl":
            location = f"T{table_counter}"
            table_index = table_counter
            table_counter += 1
            rows = child.findall(f"{W}tr")
            row_count = len(rows)
            col_count = max((len(row.findall(f"{W}tc")) for row in rows), default=0)
            missing_split = 0
            for r_index, row in enumerate(rows, start=1):
                tr_pr = row.find(f"{W}trPr")
                if tr_pr is None or tr_pr.find(f"{W}cantSplit") is None:
                    missing_split += 1
                    missing_cant_split.append(
                        {"location": f"{location}R{r_index}", "table": location}
                    )
                for c_index, tc in enumerate(row.findall(f"{W}tc"), start=1):
                    text = node_text(tc)
                    if text:
                        entries.append(
                            {
                                "location": f"{location}R{r_index}C{c_index}",
                                "kind": "table_cell",
                                "style": "",
                                "text": text,
                            }
                        )
                        ordered_items.append({"kind": "table_text", "level": None, "text": text})
                        if section_texts:
                            section_texts[-1]["texts"].append(text)
                    elif not has_visual_object(tc):
                        blank_cells.append(
                            {"location": f"{location}R{r_index}C{c_index}", "table": location}
                        )
            has_repeat_header = bool(rows) and any(
                tr.find(f"{W}trPr/{W}tblHeader") is not None for tr in rows[:1]
            )
            tables_info.append(
                {
                    "location": location,
                    "rows": row_count,
                    "cols": col_count,
                    "missing_cant_split_rows": missing_split,
                    "repeat_header": has_repeat_header,
                }
            )
            if row_count >= 2 and not has_repeat_header:
                missing_repeat_header.append({"location": location})

    # 页眉、页脚文本也纳入防串稿检索。
    header_footer_texts: list[dict[str, Any]] = []
    for s_index, section in enumerate(document.sections, start=1):
        for label, part in (("HEADER", section.header), ("FOOTER", section.footer)):
            texts = [norm(p.text) for p in part.paragraphs if norm(p.text)]
            for t_index, text in enumerate(texts, start=1):
                item = {
                    "location": f"{label}-S{s_index}-P{t_index}",
                    "kind": label.lower(),
                    "style": "",
                    "text": text,
                }
                entries.append(item)
                header_footer_texts.append(item)

    with zipfile.ZipFile(path) as archive:
        names = set(archive.namelist())
        document_root = etree.fromstring(archive.read("word/document.xml"))
        settings_root = etree.fromstring(archive.read("word/settings.xml"))
        instr_texts = [norm(node.text) for node in document_root.iter(f"{W}instrText")]
        toc_instructions = [text for text in instr_texts if text.upper().startswith("TOC")]
        footer_page_fields: list[str] = []
        for name in sorted(names):
            if re.fullmatch(r"word/footer\d+\.xml", name):
                root = etree.fromstring(archive.read(name))
                text = " ".join(norm(node.text) for node in root.iter(f"{W}instrText"))
                if re.search(r"\bPAGE\b", text):
                    footer_page_fields.append(name)
        update_fields = settings_root.find(f"{W}updateFields")
        update_fields_value = (
            update_fields.get(f"{W}val") if update_fields is not None else None
        )
        comments = 0
        if "word/comments.xml" in names:
            comments_root = etree.fromstring(archive.read("word/comments.xml"))
            comments = len(comments_root.findall(f"{W}comment"))
        tracked_changes = {
            "insertions": len(list(document_root.iter(f"{W}ins"))),
            "deletions": len(list(document_root.iter(f"{W}del"))),
            "move_from": len(list(document_root.iter(f"{W}moveFrom"))),
            "move_to": len(list(document_root.iter(f"{W}moveTo"))),
        }
        hidden_text = len(list(document_root.iter(f"{W}vanish")))
        media_files = [
            name
            for name in names
            if name.startswith("word/media/") and not name.endswith("/")
        ]

    corpus = "\n".join(entry["text"] for entry in entries)
    pending_confirmations = sorted(
        {norm(match) for match in PENDING_RE.findall(corpus) if norm(match)}
    )
    placeholder_hits: list[dict[str, Any]] = []
    date_placeholder_hits: list[dict[str, Any]] = []
    for entry in entries:
        for match in PLACEHOLDER_RE.finditer(entry["text"]):
            placeholder_hits.append(
                {"location": entry["location"], "marker": match.group(0)}
            )
        if DATE_PLACEHOLDER_RE.fullmatch(entry["text"]):
            date_placeholder_hits.append(
                {"location": entry["location"], "text": entry["text"]}
            )

    return {
        "entries": entries,
        "corpus": corpus,
        "headings": heading_entries,
        "heading_counts": dict(Counter(str(item["level"]) for item in heading_entries)),
        "section_texts": section_texts,
        "tables": tables_info,
        "blank_table_cells": blank_cells,
        "missing_cant_split": missing_cant_split,
        "missing_repeat_header": missing_repeat_header,
        "header_footer_texts": header_footer_texts,
        "toc_instructions": toc_instructions,
        "update_fields": update_fields_value,
        "footer_page_fields": footer_page_fields,
        "tracked_changes": tracked_changes,
        "comments": comments,
        "hidden_text": hidden_text,
        "media_files": len(media_files),
        "inline_shapes": len(document.inline_shapes),
        "sections": len(document.sections),
        "paragraphs": len(document.paragraphs),
        "tables_count": len(document.tables),
        "characters": len(corpus),
        "pending_confirmations": pending_confirmations,
        "placeholder_hits": placeholder_hits,
        "date_placeholder_hits": date_placeholder_hits,
    }


def section_text_for_heading(analysis: dict[str, Any], heading_title: str) -> str | None:
    sections = analysis["section_texts"]
    target = compact(heading_title)
    for idx, section in enumerate(sections):
        heading = section["heading"]
        if compact(heading["title"]) != target:
            continue
        level = heading["level"]
        pieces = list(section["texts"])
        for later in sections[idx + 1 :]:
            if later["heading"]["level"] <= level:
                break
            pieces.append(later["heading"]["title"])
            pieces.extend(later["texts"])
        return "\n".join(pieces)
    return None


def evaluate(
    docx_path: Path,
    config: dict[str, Any],
    plan: dict[str, Any] | None,
) -> dict[str, Any]:
    analysis = analyze_docx(docx_path)
    errors: list[str] = []
    warnings: list[str] = []
    checks: dict[str, Any] = {}

    heading_titles = [compact(item["title"]) for item in analysis["headings"]]
    for required in config.get("required_headings", []) or []:
        if compact(required) not in heading_titles:
            errors.append(f"缺少必需标题：{required}")
    checks["required_headings"] = {
        "expected": len(config.get("required_headings", []) or []),
        "missing": [
            item
            for item in config.get("required_headings", []) or []
            if compact(item) not in heading_titles
        ],
    }

    forbidden_hits = [
        item
        for item in config.get("forbidden_headings", []) or []
        if compact(item) in heading_titles
    ]
    for item in forbidden_hits:
        errors.append(f"出现禁用标题：{item}")
    checks["forbidden_headings"] = forbidden_hits

    banned_results: dict[str, list[dict[str, Any]]] = {}
    for banned in config.get("banned_strings", []) or []:
        needle = str(banned)
        if not needle:
            continue
        hits = [
            {"location": entry["location"], "excerpt": entry["text"][:180]}
            for entry in analysis["entries"]
            if needle.lower() in entry["text"].lower()
        ]
        if hits:
            banned_results[needle] = hits
            errors.append(f"命中禁用串稿词“{needle}”：{len(hits)} 处")
    checks["banned_strings"] = banned_results

    missing_required: list[str] = []
    for required in config.get("required_strings", []) or []:
        if compact(required) not in compact(analysis["corpus"]):
            missing_required.append(str(required))
            errors.append(f"缺少必需文本：{required}")
    checks["required_strings"] = {"missing": missing_required}

    keyword_results: dict[str, Any] = {}
    for heading, keywords in (config.get("required_keywords_by_heading") or {}).items():
        section_text = section_text_for_heading(analysis, str(heading))
        if section_text is None:
            keyword_results[str(heading)] = {"heading_found": False, "missing": list(keywords or [])}
            errors.append(f"关键词检查找不到章节：{heading}")
            continue
        missing = [kw for kw in (keywords or []) if compact(kw) not in compact(section_text)]
        keyword_results[str(heading)] = {"heading_found": True, "missing": missing}
        if missing:
            errors.append(f"章节“{heading}”缺少关键词：{'、'.join(missing)}")
    checks["required_keywords_by_heading"] = keyword_results

    # plan 标题顺序：默认要求为有序子序列；strict 时要求完全一致。
    if plan is not None:
        expected_headings = plan_headings(plan)
        expected_titles = [compact(item["title"]) for item in expected_headings]
        cursor = 0
        unmatched: list[str] = []
        for title in expected_titles:
            while cursor < len(heading_titles) and heading_titles[cursor] != title:
                cursor += 1
            if cursor >= len(heading_titles):
                unmatched.append(title)
            else:
                cursor += 1
        extra = []
        if config.get("strict_plan_headings"):
            extra = [h["title"] for h in analysis["headings"] if compact(h["title"]) not in set(expected_titles)]
            if len(analysis["headings"]) != len(expected_titles) or extra:
                errors.append("文档标题与 plan 不完全一致。")
        if unmatched:
            errors.append(f"plan 中 {len(unmatched)} 个标题未按顺序出现。")
        checks["plan_headings"] = {
            "expected": len(expected_headings),
            "missing_or_out_of_order": unmatched,
            "extra": extra,
        }

    placeholder_count = len(analysis["placeholder_hits"])
    max_placeholders = config.get("max_placeholders")
    if max_placeholders is not None and placeholder_count > int(max_placeholders):
        errors.append(
            f"未处理占位符 {placeholder_count} 处，超过上限 {max_placeholders}。"
        )
    elif placeholder_count:
        warnings.append(f"检测到 {placeholder_count} 处未处理占位符。")
    checks["placeholders"] = analysis["placeholder_hits"]

    date_count = len(analysis["date_placeholder_hits"])
    if config.get("max_date_placeholders") is not None and date_count > int(
        config["max_date_placeholders"]
    ):
        errors.append(f"空白日期占位 {date_count} 处，超过上限。")
    elif date_count:
        warnings.append(f"检测到 {date_count} 处空白日期占位。")
    checks["date_placeholders"] = analysis["date_placeholder_hits"]

    pending_count = len(analysis["pending_confirmations"])
    if config.get("max_pending_confirmations") is not None and pending_count > int(
        config["max_pending_confirmations"]
    ):
        errors.append(
            f"待确认事项 {pending_count} 项，超过上限 {config['max_pending_confirmations']}。"
        )
    elif pending_count:
        warnings.append(f"保留 {pending_count} 项待确认事项。")

    blank_count = len(analysis["blank_table_cells"])
    if config.get("max_blank_table_cells") is not None and blank_count > int(
        config["max_blank_table_cells"]
    ):
        errors.append(f"表格空白单元格 {blank_count} 个，超过上限。")
    elif blank_count:
        warnings.append(f"检测到 {blank_count} 个无图文的表格空白单元格。")

    expected_levels = config.get("expected_headings_by_level") or {}
    level_mismatches: dict[str, Any] = {}
    for level, expected in expected_levels.items():
        actual = int(
            analysis["heading_counts"].get(str(level), analysis["heading_counts"].get(level, 0))
        )
        if actual != int(expected):
            level_mismatches[str(level)] = {"expected": int(expected), "actual": actual}
            errors.append(f"Heading {level} 数量为 {actual}，期望 {expected}。")
    checks["expected_headings_by_level"] = level_mismatches

    threshold_checks = [
        ("min_tables", analysis["tables_count"], "表格数"),
        ("min_direct_images", analysis["inline_shapes"], "DOCX 内嵌图像对象数"),
        ("min_media_files", analysis["media_files"], "媒体文件数"),
        ("min_sections", analysis["sections"], "分节数"),
        ("min_characters", analysis["characters"], "可检索字符数"),
    ]
    for key, actual, label in threshold_checks:
        expected = int(config.get(key, 0) or 0)
        if actual < expected:
            errors.append(f"{label} {actual} 低于下限 {expected}。")
    checks["minimums"] = {
        key: {"actual": actual, "expected_min": int(config.get(key, 0) or 0)}
        for key, actual, _ in threshold_checks
    }

    if config.get("require_toc") and not analysis["toc_instructions"]:
        errors.append("缺少 Word TOC 域。")
    if config.get("require_update_fields") and str(analysis["update_fields"]).lower() not in {
        "true",
        "1",
        "on",
    }:
        errors.append("settings.xml 未设置 updateFields=true。")
    if config.get("require_footer_page_field") and not analysis["footer_page_fields"]:
        errors.append("页脚中缺少 PAGE 域。")

    if config.get("require_cant_split") and analysis["missing_cant_split"]:
        errors.append(
            f"{len(analysis['missing_cant_split'])} 个表格行未设置 cantSplit。"
        )
    elif analysis["missing_cant_split"]:
        warnings.append(
            f"{len(analysis['missing_cant_split'])} 个表格行未设置 cantSplit。"
        )
    min_rows = int(config.get("repeat_header_min_rows", 2))
    repeat_needed = [
        table["location"]
        for table in analysis["tables"]
        if table["rows"] >= min_rows and not table["repeat_header"]
    ]
    if config.get("require_repeat_header") and repeat_needed:
        errors.append(f"{len(repeat_needed)} 张多行表未设置重复表头。")
    elif repeat_needed:
        warnings.append(f"{len(repeat_needed)} 张多行表未设置重复表头。")
    checks["tables"] = analysis["tables"]

    tracked_total = sum(analysis["tracked_changes"].values())
    if config.get("forbid_tracked_changes") and tracked_total:
        errors.append(f"文档仍含修订痕迹：{analysis['tracked_changes']}。")
    if config.get("forbid_comments") and analysis["comments"]:
        errors.append(f"文档仍含批注 {analysis['comments']} 条。")
    if config.get("forbid_hidden_text") and analysis["hidden_text"]:
        errors.append(f"文档仍含隐藏文字 {analysis['hidden_text']} 处。")

    stats = {
        "characters": analysis["characters"],
        "paragraphs": analysis["paragraphs"],
        "tables": analysis["tables_count"],
        "headings": len(analysis["headings"]),
        "heading_counts": analysis["heading_counts"],
        "inline_shapes": analysis["inline_shapes"],
        "media_files": analysis["media_files"],
        "sections": analysis["sections"],
        "toc_instructions": analysis["toc_instructions"],
        "update_fields": analysis["update_fields"],
        "footer_page_fields": analysis["footer_page_fields"],
        "placeholders": placeholder_count,
        "date_placeholders": date_count,
        "pending_confirmations": pending_count,
        "blank_table_cells": blank_count,
        "missing_cant_split_rows": len(analysis["missing_cant_split"]),
        "tables_without_repeat_header": len(repeat_needed),
        "tracked_changes": analysis["tracked_changes"],
        "comments": analysis["comments"],
        "hidden_text": analysis["hidden_text"],
    }
    if config.get("strict") and warnings:
        errors.extend(f"严格模式：{warning}" for warning in warnings)
    return {
        "schema_version": 1,
        "generated_at": utc_now(),
        "docx": str(docx_path),
        "sha256": sha256_file(docx_path),
        "config": config,
        "stats": stats,
        "checks": checks,
        "pending_confirmations": analysis["pending_confirmations"],
        "errors": errors,
        "warnings": warnings,
        "passed": not errors,
    }


def render_markdown(report: dict[str, Any]) -> str:
    status = "PASS" if report["passed"] else "FAIL"
    lines = [
        f"# 投标文件质量门禁报告：{status}",
        "",
        f"- 文件：`{report['docx']}`",
        f"- SHA-256：`{report['sha256']}`",
        f"- 生成时间：{report['generated_at']}",
        "",
        "## 统计",
        "",
    ]
    for key, value in report["stats"].items():
        lines.append(f"- `{key}`：{value}")
    lines.extend(["", "## 错误", ""])
    if report["errors"]:
        lines.extend(f"- {item}" for item in report["errors"])
    else:
        lines.append("- 无")
    lines.extend(["", "## 告警", ""])
    if report["warnings"]:
        lines.extend(f"- {item}" for item in report["warnings"])
    else:
        lines.append("- 无")
    if report["pending_confirmations"]:
        lines.extend(["", "## 待确认事项", ""])
        lines.extend(f"- {item}" for item in report["pending_confirmations"])
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="通用投标文件 DOCX 质量门禁")
    parser.add_argument("--docx", required=True, type=Path, help="待检查的 DOCX")
    parser.add_argument("--config", type=Path, help="QA 配置 YAML/JSON")
    parser.add_argument("--plan", type=Path, help="可选 bid_plan YAML/JSON，用于核对标题顺序")
    parser.add_argument("--output", type=Path, help="输出 JSON 报告")
    parser.add_argument("--markdown", type=Path, help="输出 Markdown 报告")
    parser.add_argument("--fail-on-warning", action="store_true", help="将告警视为失败")
    args = parser.parse_args()

    docx_path = args.docx.expanduser().resolve()
    if not docx_path.is_file():
        print(f"错误：找不到 DOCX：{docx_path}", file=sys.stderr)
        return 2
    config = load_config(args.config.expanduser().resolve() if args.config else None)
    if args.fail_on_warning:
        config["strict"] = True
    plan = None
    if args.plan:
        plan_path = args.plan.expanduser().resolve()
        raw = plan_path.read_text(encoding="utf-8-sig")
        plan = json.loads(raw) if plan_path.suffix.lower() == ".json" else yaml.safe_load(raw)
    report = evaluate(docx_path, config, plan)
    if args.output:
        output = args.output.expanduser().resolve()
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    if args.markdown:
        markdown = args.markdown.expanduser().resolve()
        markdown.parent.mkdir(parents=True, exist_ok=True)
        markdown.write_text(render_markdown(report), encoding="utf-8")
    print(f"QUALITY_GATE={'PASS' if report['passed'] else 'FAIL'}")
    print(f"ERRORS={len(report['errors'])} WARNINGS={len(report['warnings'])}")
    for item in report["errors"]:
        print(f"[ERROR] {item}")
    for item in report["warnings"]:
        print(f"[WARN] {item}")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
