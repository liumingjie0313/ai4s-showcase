"""阶段三文书引擎：模板解析、证据上下文、离线/在线撰写与 Word/Markdown 排版。"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import sys
import tempfile
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path, PurePosixPath
from types import ModuleType
from typing import Any, Callable

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK, WD_LINE_SPACING
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

from .pipeline import PipelineError, load_events
from .utils import (
    APP_ROOT,
    EVENTS_NAME,
    STRUCTURED_DIR_NAME,
    atomic_write_text,
    clean_extracted_text,
    is_system_junk_name,
    safe_component,
    safe_read_text,
)
from .workbench_state import WorkbenchStateError, apply_workbench_state

LEGAL_MEMOS_DIR_NAME = "04_legal_memos"
RED_FLAGS_FILENAME = "red_flags.json"
DEFAULT_CONTEXT_CHARS = 52000
DEFAULT_EXCERPT_CHARS = 1800
MAX_STYLE_SAMPLES = 8
MAX_STYLE_SAMPLE_CHARS = 320

SECTION_HEADING_PATTERN = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
EVENT_TOKEN_PATTERN = re.compile(r"EV_\d{8}_\d+")
CITATION_REGION_PATTERN = re.compile(r"\[证据索引[^\]\n]*\]")
CITATION_TOKEN_PATTERN = re.compile(r"\[证据索引:\s*(EV_\d{8}_\d+)\s*\|\s*来源:\s*([^\]\n]+?)\s*\(([^)\n]*)\)\]")

DEFAULT_SECTIONS = (
    (1, "一、当事人基本情况"),
    (2, "（一）主体识别与证据来源"),
    (2, "（二）主体关系待核实事项"),
    (1, "二、基本案情与核心时间脉络"),
    (2, "（一）关键事实与履行经过"),
    (2, "（二）时间断点与异常节点"),
    (1, "三、核心争议焦点与“病灶”剖析"),
    (2, "（一）核心争议焦点"),
    (2, "（二）五大病灶扫描结论"),
    (1, "四、请求权基础与法律风险预判"),
    (2, "（一）请求权基础核对方向"),
    (2, "（二）主要法律风险"),
    (1, "五、证据链缺口与下一步取证／诉讼策略建议"),
    (2, "（一）证据链缺口"),
    (2, "（二）取证与诉讼策略"),
)


class MemoError(RuntimeError):
    """模板、上下文、模型或文书输出失败时的中文错误。"""


@dataclass(frozen=True)
class TemplateSection:
    level: int
    title: str
    source: str = "heading"


@dataclass
class TemplateSpec:
    path: Path
    name: str
    format: str
    title: str
    sections: list[TemplateSection]
    style_samples: list[str] = field(default_factory=list)
    style_profile: dict[str, Any] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)


@dataclass
class MemoContext:
    case_name: str
    events: list[dict[str, Any]]
    event_by_id: dict[str, dict[str, Any]]
    starred_events: list[dict[str, Any]]
    flags: list[dict[str, Any]]
    manual_links: list[dict[str, str]]
    heat_by_event: dict[str, dict[str, Any]]
    timeline_events: list[dict[str, Any]]
    omitted_event_count: int
    evidence_tags: dict[str, str]
    red_flags_mode: str
    warnings: list[str] = field(default_factory=list)


@dataclass
class MemoSection:
    level: int
    title: str
    body: str


@dataclass
class MemoDraft:
    title: str
    sections: list[MemoSection]
    mode: str
    mode_label: str
    template_name: str
    generated_at: str
    citation_count: int
    used_event_ids: list[str]
    warnings: list[str] = field(default_factory=list)


@dataclass
class MemoGenerationResult:
    md_path: Path
    docx_path: Path
    mode: str
    template_name: str
    citation_count: int
    section_count: int
    used_event_ids: list[str]
    warnings: list[str]


_DETECTIVE_MODULE: ModuleType | None = None


def _now_local() -> datetime:
    return datetime.now().replace(microsecond=0)


def _generated_at_text() -> str:
    return _now_local().strftime("%Y-%m-%d %H:%M:%S")


def _load_detective_module() -> ModuleType:
    global _DETECTIVE_MODULE
    if _DETECTIVE_MODULE is not None:
        return _DETECTIVE_MODULE
    module_name = "src.stage3_detective_runtime"
    if module_name in sys.modules:
        _DETECTIVE_MODULE = sys.modules[module_name]
        return _DETECTIVE_MODULE
    script_path = Path(__file__).resolve().parent / "03_anomaly_detective.py"
    spec = importlib.util.spec_from_file_location(module_name, script_path)
    if spec is None or spec.loader is None:
        raise MemoError("无法载入阶段二侦查模块，不能读取模型配置或计算证据热度。")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    _DETECTIVE_MODULE = module
    return module


def _default_style_profile() -> dict[str, Any]:
    return {
        "body_font": "宋体",
        "body_size": 12.0,
        "heading_font": "黑体",
        "heading_sizes": {1: 16.0, 2: 14.0, 3: 12.0},
        "alignment": "JUSTIFY",
        "first_line_indent": 24.0,
        "line_spacing": 1.5,
    }


def _clean_inline_markdown(text: str) -> str:
    cleaned = re.sub(r"`([^`]+)`", r"\1", text)
    cleaned = re.sub(r"\*\*([^*]+)\*\*", r"\1", cleaned)
    cleaned = re.sub(r"__([^_]+)__", r"\1", cleaned)
    return clean_extracted_text(cleaned)


def discover_templates(templates_dir: Path = APP_ROOT / "templates") -> list[Path]:
    """列出 templates 下可用的 DOCX/Markdown 模板，跳过系统临时文件。"""

    if not templates_dir.is_dir():
        return []
    templates: list[Path] = []
    for path in templates_dir.iterdir():
        if not path.is_file() or path.is_symlink():
            continue
        if is_system_junk_name(path.name) or path.name.startswith("."):
            continue
        if path.suffix.casefold() not in {".docx", ".md"}:
            continue
        templates.append(path)
    return sorted(templates, key=lambda item: (item.suffix.casefold() != ".docx", item.stem.casefold()))


def resolve_template_reference(
    reference: str | Path,
    templates_dir: Path = APP_ROOT / "templates",
) -> Path:
    """把模板序号、名称、文件名或完整路径解析为实际文件。"""

    if isinstance(reference, Path):
        candidates = [reference]
        text_value = str(reference)
    else:
        candidates = []
        text_value = str(reference).strip()
    templates = discover_templates(templates_dir)
    if text_value.isdigit():
        index = int(text_value)
        if 1 <= index <= len(templates):
            return templates[index - 1]
        raise MemoError(f"模板序号超出范围，应为 1 至 {len(templates)}。")

    path_value = Path(text_value).expanduser()
    candidates.append(path_value)
    candidates.append(templates_dir / text_value)
    for candidate in candidates:
        if candidate.is_file() and candidate.suffix.casefold() in {".docx", ".md"}:
            return candidate.resolve()
    normalized = text_value.casefold()
    matches = [
        path
        for path in templates
        if path.stem.casefold() == normalized
        or path.name.casefold() == normalized
        or path.stem.casefold().startswith(normalized)
    ]
    if len(matches) == 1:
        return matches[0]
    if not matches:
        raise MemoError(f"未找到模板：{text_value}。请把 DOCX 或 Markdown 模板放入 templates/。")
    names = "、".join(path.name for path in matches)
    raise MemoError(f"模板名称“{text_value}”匹配到多个文件：{names}，请输入更完整的名称。")


def _parse_markdown_template(path: Path) -> TemplateSpec:
    text = safe_read_text(path)
    headings: list[tuple[int, str]] = []
    in_fence = False
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if line.startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        matched = SECTION_HEADING_PATTERN.match(line)
        if matched:
            level = min(3, len(matched.group(1)))
            title = _clean_inline_markdown(matched.group(2)).strip()
            if title:
                headings.append((level, title))

    warnings: list[str] = []
    title = path.stem
    section_headings = headings
    if headings and headings[0][0] == 1:
        title = headings[0][1]
        section_headings = headings[1:]
    sections = [
        TemplateSection(level, section_title, "markdown_heading")
        for level, section_title in section_headings
    ]
    if not sections:
        sections = [
            TemplateSection(level, section_title, "default_fallback")
            for level, section_title in DEFAULT_SECTIONS
        ]
        warnings.append("Markdown 模板未识别到章节标题，已使用内置五部分结构。")

    samples: list[str] = []
    for block in re.split(r"\n\s*\n", text):
        stripped = block.strip()
        if (
            not stripped
            or stripped.startswith(("#", ">", "```", "|", "- ", "* ", "+ "))
            or re.match(r"^\d+[.)]\s+", stripped)
        ):
            continue
        sample = _clean_inline_markdown(" ".join(line.strip() for line in stripped.splitlines()))
        if 12 <= len(sample):
            samples.append(sample[:MAX_STYLE_SAMPLE_CHARS])
        if len(samples) >= MAX_STYLE_SAMPLES:
            break
    return TemplateSpec(
        path=path.resolve(),
        name=path.stem,
        format="md",
        title=title,
        sections=sections,
        style_samples=samples,
        style_profile=_default_style_profile(),
        warnings=warnings,
    )


def _docx_heading_level(paragraph: Any) -> int | None:
    style = paragraph.style
    names = []
    if style is not None:
        names.extend([str(getattr(style, "name", "") or ""), str(getattr(style, "style_id", "") or "")])
    for name in names:
        normalized = name.strip().casefold()
        matched = re.search(r"(?:heading|标题)\s*([1-9])", normalized)
        if matched:
            return min(3, int(matched.group(1)))
        if normalized in {"title", "标题"}:
            return 0
    return None


def _paragraph_all_bold(paragraph: Any) -> bool:
    meaningful_runs = [run for run in paragraph.runs if run.text.strip()]
    if not meaningful_runs:
        return False
    if paragraph.style is not None and str(paragraph.style.name).casefold().startswith("strong"):
        return True
    return all(bool(run.bold) for run in meaningful_runs)


def _east_asia_font(run: Any) -> str:
    r_pr = run._element.rPr
    if r_pr is None or r_pr.rFonts is None:
        return ""
    return str(r_pr.rFonts.get(qn("w:eastAsia")) or "")


def _docx_paragraph_font(paragraph: Any) -> tuple[str, float | None]:
    font_name = ""
    font_size: float | None = None
    for run in paragraph.runs:
        if not run.text.strip():
            continue
        font_name = _east_asia_font(run) or str(run.font.name or "")
        if run.font.size is not None:
            font_size = float(run.font.size.pt)
        if font_name or font_size is not None:
            break
    style = paragraph.style
    if style is not None:
        if not font_name:
            style_rpr = style.element.rPr
            if style_rpr is not None and style_rpr.rFonts is not None:
                font_name = str(style_rpr.rFonts.get(qn("w:eastAsia")) or style.font.name or "")
            if not font_name:
                font_name = str(style.font.name or "")
        if font_size is None and style.font.size is not None:
            font_size = float(style.font.size.pt)
    return font_name, font_size


def _parse_docx_template(path: Path) -> TemplateSpec:
    try:
        document = Document(str(path))
    except Exception as exc:
        raise MemoError("DOCX 模板无法打开，可能已损坏或被加密。") from exc

    sections: list[TemplateSection] = []
    body_paragraphs: list[Any] = []
    title = path.stem
    style_samples: list[str] = []
    title_candidates: list[str] = []
    warnings: list[str] = []

    for paragraph in document.paragraphs:
        text = _clean_inline_markdown(paragraph.text)
        if not text:
            continue
        heading_level = _docx_heading_level(paragraph)
        if heading_level == 0:
            title_candidates.append(text[:120])
            continue
        if heading_level is not None and heading_level > 0:
            sections.append(TemplateSection(heading_level, text[:160], "docx_heading"))
            continue
        if not sections and _paragraph_all_bold(paragraph):
            _title_font, title_size = _docx_paragraph_font(paragraph)
            if title_size is not None and title_size >= 18.0:
                title_candidates.append(text[:120])
                continue
        if _paragraph_all_bold(paragraph) and len(text) <= 100:
            sections.append(TemplateSection(2, text, "docx_bold"))
            continue
        body_paragraphs.append(paragraph)
        if len(style_samples) < MAX_STYLE_SAMPLES and len(text) >= 12:
            style_samples.append(text[:MAX_STYLE_SAMPLE_CHARS])

    if title_candidates:
        title = title_candidates[0]
    if not sections:
        sections = [
            TemplateSection(level, section_title, "default_fallback")
            for level, section_title in DEFAULT_SECTIONS
        ]
        warnings.append("DOCX 模板未识别到 Heading 1/2/3 或加粗段落骨架，已使用内置五部分结构。")

    profile = _default_style_profile()
    if body_paragraphs:
        representative = body_paragraphs[0]
        font_name, font_size = _docx_paragraph_font(representative)
        if font_name:
            profile["body_font"] = font_name
        if font_size is not None:
            profile["body_size"] = min(max(font_size, 9.0), 16.0)
        alignment = representative.alignment
        if alignment is not None:
            profile["alignment"] = str(alignment)
        first_indent = representative.paragraph_format.first_line_indent
        if first_indent is not None:
            profile["first_line_indent"] = min(max(float(first_indent.pt), 0.0), 42.0)
        line_spacing = representative.paragraph_format.line_spacing
        if isinstance(line_spacing, float) and 1.0 <= line_spacing <= 3.0:
            profile["line_spacing"] = line_spacing
        elif representative.paragraph_format.line_spacing_rule == WD_LINE_SPACING.ONE_POINT_FIVE:
            profile["line_spacing"] = 1.5

    heading_sizes = dict(profile["heading_sizes"])
    for level in (1, 2, 3):
        matching = next(
            (
                paragraph
                for paragraph in document.paragraphs
                if _docx_heading_level(paragraph) == level and paragraph.text.strip()
            ),
            None,
        )
        if matching is None:
            continue
        heading_font, heading_size = _docx_paragraph_font(matching)
        if heading_font:
            profile["heading_font"] = heading_font
        if heading_size is not None:
            heading_sizes[level] = min(max(heading_size, 11.0), 22.0)
    profile["heading_sizes"] = heading_sizes
    return TemplateSpec(
        path=path.resolve(),
        name=path.stem,
        format="docx",
        title=title,
        sections=sections,
        style_samples=style_samples,
        style_profile=profile,
        warnings=warnings,
    )


def parse_template(path: Path) -> TemplateSpec:
    """按扩展名解析模板标题骨架、样本段落和排版风格。"""

    suffix = path.suffix.casefold()
    if suffix == ".md":
        return _parse_markdown_template(path)
    if suffix == ".docx":
        return _parse_docx_template(path)
    raise MemoError(f"不支持的模板格式：{path.name}，仅支持 .docx 与 .md。")


def validate_builtin_templates(templates_dir: Path = APP_ROOT / "templates") -> tuple[int, int]:
    """自检入口：解析全部可见模板并返回模板数、章节总数。"""

    templates = discover_templates(templates_dir)
    if not templates:
        raise MemoError("templates/ 中没有可用的 .docx 或 .md 模板。")
    section_count = 0
    for path in templates:
        spec = parse_template(path)
        if not spec.sections:
            raise MemoError(f"模板 {path.name} 没有可用章节。")
        section_count += len(spec.sections)
    return len(templates), section_count


def _sanitize_tag_part(value: str, fallback: str) -> str:
    cleaned = re.sub(r"[\r\n|]+", "｜" if "|" in value else " ", value).strip()
    cleaned = cleaned.replace("[", "【").replace("]", "】")
    cleaned = cleaned.replace("(", "（").replace(")", "）")
    return cleaned or fallback


def evidence_tag_for_event(event: dict[str, Any]) -> str:
    """生成统一且可解析的标准证据溯源标签。"""

    anchor = event["jump_anchor"]
    relative_path = str(anchor.get("relative_path", "")).replace("\\", "/")
    source_name = PurePosixPath(relative_path).name or "未知原件"
    location = str(anchor.get("location", "")).strip() or "未标注位置"
    source = _sanitize_tag_part(source_name, "未知原件")
    safe_location = _sanitize_tag_part(location, "未标注位置")
    return f"[证据索引: {event['event_id']} | 来源: {source} ({safe_location})]"


def _load_red_flags_for_memo(case_dir: Path) -> tuple[dict[str, Any] | None, list[str]]:
    path = case_dir / STRUCTURED_DIR_NAME / RED_FLAGS_FILENAME
    warnings: list[str] = []
    if not path.exists():
        warnings.append("未找到 red_flags.json，本次将仅依据事件热度、合同条款与人工标记撰写；建议先运行菜单 [3]。")
        return None, warnings
    try:
        payload = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise MemoError("red_flags.json 无法读取或已损坏，请先重新运行菜单 [3]。") from exc
    if not isinstance(payload, dict) or not isinstance(payload.get("flags"), list):
        raise MemoError("red_flags.json 结构不正确，请先重新运行菜单 [3]。")
    return payload, warnings


def _fallback_heat_map(
    events: list[dict[str, Any]],
    app_root: Path,
) -> dict[str, dict[str, Any]]:
    lexicon_path = app_root / "rules" / "keywords_lexicon.json"
    try:
        lexicon = json.loads(lexicon_path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return {
            event["event_id"]: {
                "heat_score": 0.0,
                "matched_keywords": [],
                "contract_clause": False,
                "contract_clause_hits": [],
            }
            for event in events
        }
    detective = _load_detective_module()
    try:
        return detective._calculate_event_heat(events, lexicon)
    except Exception as exc:
        raise MemoError("无法计算事件热度，请检查规则词库。") from exc


def _event_char_limit() -> int:
    raw_value = os.environ.get("MEMO_EVENT_EXCERPT_CHARS", str(DEFAULT_EXCERPT_CHARS))
    try:
        value = int(raw_value)
    except ValueError:
        value = DEFAULT_EXCERPT_CHARS
    return min(max(value, 300), 6000)


def _context_char_limit() -> int:
    raw_value = os.environ.get("MEMO_MAX_CONTEXT_CHARS", str(DEFAULT_CONTEXT_CHARS))
    try:
        value = int(raw_value)
    except ValueError:
        value = DEFAULT_CONTEXT_CHARS
    return min(max(value, 12000), 200000)


def _compact_for_prompt(text: str, limit: int) -> str:
    compact = re.sub(r"[ \t]+", " ", text.replace("\r", "\n")).strip()
    if len(compact) <= limit:
        return compact
    return compact[: limit - 1].rstrip() + "…"


def _event_prompt_block(
    event: dict[str, Any],
    *,
    content_limit: int,
    heat_info: dict[str, Any] | None,
    priority_labels: list[str],
) -> str:
    anchor = event["jump_anchor"]
    content = _compact_for_prompt(event["content"], content_limit)
    heat_score = float((heat_info or {}).get("heat_score", 0.0))
    labels = "、".join(priority_labels) if priority_labels else "时间轴"
    lines = [
        f"[{event['event_id']}] {event['timestamp']} | 精度={event['time_precision']} | "
        f"来源类型={event['source_type']} | 发言人={event['speaker_or_author']} | "
        f"相对路径={anchor['relative_path']} | 位置={anchor['location']} | "
        f"热度={heat_score} | 优先级={labels}",
        f"证据标签: {evidence_tag_for_event(event)}",
        f"正文: {content}",
    ]
    if event["manual_note"].strip():
        lines.append(f"律师批注（人工确认）: {_compact_for_prompt(event['manual_note'], 1000)}")
    return "\n".join(lines)


def _flag_prompt_block(flag: dict[str, Any], event_by_id: dict[str, dict[str, Any]]) -> str:
    related_tags = [
        evidence_tag_for_event(event_by_id[event_id])
        for event_id in flag.get("related_event_ids", [])
        if event_id in event_by_id
    ]
    return "\n".join(
        [
            f"[{flag.get('flag_id', '')}] 维度={flag.get('dimension', '')} | "
            f"严重度={flag.get('severity', '')} | 时间={flag.get('occurrence_time', '')}",
            f"标题: {flag.get('title', '')}",
            f"摘要: {_compact_for_prompt(str(flag.get('summary', '')), 900)}",
            f"法律风险提示: {_compact_for_prompt(str(flag.get('legal_risk_note', '')), 900)}",
            "关联证据: " + (" ".join(related_tags) if related_tags else "无"),
        ]
    )


def assemble_memo_context(
    case_dir: Path,
    *,
    app_root: Path = APP_ROOT,
    log_callback: Callable[[str], None] = print,
) -> MemoContext:
    """同步人工状态并按优先级组装受预算约束的文书证据上下文。"""

    case_dir = case_dir.resolve()
    events_path = case_dir / STRUCTURED_DIR_NAME / EVENTS_NAME
    if not events_path.exists():
        raise MemoError("案件缺少 events_master.jsonl，请先完成阶段一清洗。")
    try:
        original_events = load_events(events_path)
        events, manual_links, _state_meta = apply_workbench_state(case_dir, original_events)
    except (PipelineError, WorkbenchStateError) as exc:
        raise MemoError(str(exc)) from exc
    if not events:
        raise MemoError("案件时间轴没有事件，无法生成有证据溯源的法律文书。")
    events = sorted(events, key=lambda item: (item["timestamp"], item["event_id"]))
    event_by_id = {event["event_id"]: event for event in events}
    evidence_tags = {event["event_id"]: evidence_tag_for_event(event) for event in events}
    warnings: list[str] = []
    red_flags, red_warnings = _load_red_flags_for_memo(case_dir)
    warnings.extend(red_warnings)
    flags: list[dict[str, Any]] = []
    heat_by_event: dict[str, dict[str, Any]] = {}
    red_flags_mode = "not_run"
    if red_flags is not None:
        flags = [item for item in red_flags.get("flags", []) if isinstance(item, dict)]
        red_flags_mode = str(red_flags.get("engine_mode", "unknown"))
        radar = red_flags.get("local_radar", {})
        if isinstance(radar, dict) and isinstance(radar.get("event_heat"), dict):
            heat_by_event = {
                event_id: info
                for event_id, info in radar["event_heat"].items()
                if event_id in event_by_id and isinstance(info, dict)
            }
    if set(heat_by_event) != set(event_by_id):
        heat_by_event = _fallback_heat_map(events, app_root)

    starred_events = [event for event in events if event["manual_star"]]
    flag_event_ids = {
        event_id
        for flag in flags
        for event_id in flag.get("related_event_ids", [])
        if isinstance(event_id, str) and event_id in event_by_id
    }
    budget = _context_char_limit()
    event_limit = _event_char_limit()
    reserved_nonstar = 8000
    flag_char_budget = sum(
        len(json.dumps(flag, ensure_ascii=False, separators=(",", ":")))
        for flag in flags
    )
    star_budget = max(0, budget - flag_char_budget - reserved_nonstar)
    per_star_limit = event_limit
    if starred_events:
        per_star_limit = min(
            event_limit,
            max(220, star_budget // max(1, len(starred_events)) - 260),
        )
    starred_blocks: list[str] = []
    for event in starred_events:
        labels = ["星标", "律师批注"] if event["manual_note"].strip() else ["星标"]
        if event["event_id"] in flag_event_ids:
            labels.append("红旗关联")
        starred_blocks.append(
            _event_prompt_block(
                event,
                content_limit=per_star_limit,
                heat_info=heat_by_event.get(event["event_id"]),
                priority_labels=labels,
            )
        )
    star_cost = sum(len(block) + 2 for block in starred_blocks)

    link_lines: list[str] = []
    for link in manual_links:
        if link["event_id"] not in event_by_id:
            warnings.append(
                f"手动关联 {link['link_id']} 指向的事件 {link['event_id']} 已不在当前时间轴，文书中未引用。"
            )
            continue
        link_lines.append(
            f"- 关联事件 {link['event_id']} -> 原件 {link['relative_path']}；"
            f"位置：{link.get('location') or '未标注'}；标签：{link.get('label') or '无'}；"
            f"说明：{link.get('note') or '无'}；证据标签：{evidence_tags[link['event_id']]}"
        )
    link_cost = sum(len(line) + 1 for line in link_lines)
    remaining = max(0, budget - star_cost - link_cost)

    candidate_priorities: list[tuple[float, dict[str, Any]]] = []
    star_ids = {event["event_id"] for event in starred_events}
    for event in events:
        if event["event_id"] in star_ids:
            continue
        heat_info = heat_by_event.get(event["event_id"], {})
        heat_score = float(heat_info.get("heat_score", 0.0))
        contract_hit = bool(heat_info.get("contract_clause"))
        flag_hit = event["event_id"] in flag_event_ids
        if flag_hit or contract_hit or heat_score > 0:
            candidate_priorities.append(
                (
                    heat_score * 2.0 + (28.0 if contract_hit else 0.0) + (18.0 if flag_hit else 0.0),
                    event,
                )
            )
    if not candidate_priorities:
        edge_events = []
        if events:
            edge_events.append(events[0])
        if len(events) > 1:
            edge_events.append(events[-1])
        candidate_priorities = [(1.0, event) for event in edge_events]

    selected_nonstar: list[tuple[dict[str, Any], list[str], str]] = []
    used_budget = 0
    for _score, event in sorted(
        candidate_priorities,
        key=lambda pair: (-pair[0], pair[1]["timestamp"], pair[1]["event_id"]),
    ):
        labels = []
        heat_info = heat_by_event.get(event["event_id"], {})
        if event["event_id"] in flag_event_ids:
            labels.append("红旗关联")
        if heat_info.get("contract_clause"):
            labels.append("正式合同条款")
        if float(heat_info.get("heat_score", 0.0)) > 0:
            labels.append("高热度")
        event_limit_for_timeline = event_limit if len(candidate_priorities) <= 40 else min(event_limit, 700)
        block = _event_prompt_block(
            event,
            content_limit=event_limit_for_timeline,
            heat_info=heat_info,
            priority_labels=labels,
        )
        if selected_nonstar and used_budget + len(block) > remaining:
            continue
        selected_nonstar.append((event, labels, block))
        used_budget += len(block) + 2
        if used_budget >= remaining:
            break

    if not starred_events and not selected_nonstar:
        fallback_event = events[0]
        fallback_block = _event_prompt_block(
            fallback_event,
            content_limit=min(event_limit, 600),
            heat_info=heat_by_event.get(fallback_event["event_id"]),
            priority_labels=["时间轴起点"],
        )
        selected_nonstar.append((fallback_event, ["时间轴起点"], fallback_block))

    timeline_events = sorted(
        starred_events + [item[0] for item in selected_nonstar],
        key=lambda item: (item["timestamp"], item["event_id"]),
    )
    selected_ids = {event["event_id"] for event in timeline_events}
    omitted_count = len(events) - len(selected_ids)
    if omitted_count > 0:
        warnings.append(
            f"为控制 Token，关键时间轴选取 {len(selected_ids)}/{len(events)} 条高优先级事件，"
            f"其余 {omitted_count} 条未进入本次撰写上下文。"
        )
    log_callback(
        f"证据上下文：星标 {len(starred_events)} 条，病灶 {len(flags)} 条，"
        f"关键时间轴 {len(timeline_events)}/{len(events)} 条，"
        f"手动关联 {len(manual_links)} 条，预算约 {budget} 字符。"
    )
    return MemoContext(
        case_name=case_dir.name,
        events=events,
        event_by_id=event_by_id,
        starred_events=starred_events,
        flags=flags,
        manual_links=manual_links,
        heat_by_event=heat_by_event,
        timeline_events=timeline_events,
        omitted_event_count=omitted_count,
        evidence_tags=evidence_tags,
        red_flags_mode=red_flags_mode,
        warnings=warnings,
    )


def _validate_citation_body(
    text: str,
    context: MemoContext,
) -> tuple[bool, int, list[str], str]:
    """严格校验一段 Markdown 正文：只能引用真实事件，且每个事实段落须带规范标签。"""

    canonical_tags = set(context.evidence_tags.values())
    valid_ids = set(context.event_by_id)
    regions = list(CITATION_REGION_PATTERN.finditer(text))
    used_ids: list[str] = []
    for match in regions:
        region = match.group(0)
        parsed = CITATION_TOKEN_PATTERN.fullmatch(region)
        if parsed is None or region not in canonical_tags:
            return False, 0, [], f"发现格式不规范的证据索引：{region}"
        event_id = parsed.group(1)
        if event_id not in valid_ids:
            return False, 0, [], f"证据索引引用了不存在的事件：{event_id}"
        if event_id not in used_ids:
            used_ids.append(event_id)
    for token in EVENT_TOKEN_PATTERN.findall(text):
        if token not in valid_ids:
            return False, 0, [], f"正文出现不存在的事件编号：{token}"

    paragraph_blocks = [block.strip() for block in re.split(r"\n\s*\n", text) if block.strip()]
    if not paragraph_blocks:
        return False, 0, [], "章节正文为空"
    for block in paragraph_blocks:
        lines = [line.strip() for line in block.splitlines() if line.strip()]
        if any(line.startswith("#") for line in lines):
            return False, 0, [], "章节正文中混入了额外标题"
        bullet_lines = [line for line in lines if re.match(r"^(?:[-*+]|\d+[.)])\s+", line)]
        units = bullet_lines if len(bullet_lines) == len(lines) else [" ".join(lines)]
        for unit in units:
            visible = CITATION_REGION_PATTERN.sub("", unit)
            visible = re.sub(r"[*_`#\s]+", "", visible)
            if len(visible) < 5:
                continue
            unit_regions = list(CITATION_REGION_PATTERN.finditer(unit))
            if not unit_regions:
                return False, 0, [], f"关键事实段落缺少证据索引：{unit[:48]}"
            last_region = unit_regions[-1]
            tail = unit[last_region.end() :].strip(" \t。；;，,.")
            if tail:
                return False, 0, [], f"证据索引未置于事实陈述末尾：{unit[:48]}"
    return True, len(regions), used_ids, ""


def validate_document_sections(
    sections: list[MemoSection],
    context: MemoContext,
) -> tuple[bool, int, list[str], str]:
    citation_count = 0
    used_ids: list[str] = []
    for section in sections:
        valid, count, section_ids, reason = _validate_citation_body(section.body, context)
        if not valid:
            return False, citation_count, used_ids, f"章节“{section.title}”校验失败：{reason}"
        citation_count += count
        for event_id in section_ids:
            if event_id not in used_ids:
                used_ids.append(event_id)
    return True, citation_count, used_ids, ""


def _event_time_label(event: dict[str, Any]) -> str:
    if event["time_precision"] == "exact":
        return event["timestamp"]
    if event["time_precision"] == "date_only":
        return f"{event['timestamp'][:10]}（仅日期）"
    return f"文件修改时间 {event['timestamp']}（非正文确认时间）"


def _fact_excerpt(event: dict[str, Any], limit: int = 420) -> str:
    compact = re.sub(r"\s+", " ", event["content"]).strip()
    if len(compact) <= limit:
        return compact
    return compact[: limit - 1].rstrip() + "…"


def _ordered_key_events(context: MemoContext, limit: int = 4) -> list[dict[str, Any]]:
    ordered: list[dict[str, Any]] = []
    for event in context.starred_events:
        if event["event_id"] not in {item["event_id"] for item in ordered}:
            ordered.append(event)
    flag_ids = {
        event_id
        for flag in context.flags
        for event_id in flag.get("related_event_ids", [])
        if event_id in context.event_by_id
    }
    for event in context.timeline_events:
        if event["event_id"] in flag_ids and event["event_id"] not in {
            item["event_id"] for item in ordered
        }:
            ordered.append(event)
    for event in context.timeline_events:
        if event["event_id"] not in {item["event_id"] for item in ordered}:
            ordered.append(event)
    return ordered[:limit] or context.timeline_events[:1]


def _eligible_link_lines(context: MemoContext) -> list[str]:
    lines: list[str] = []
    for link in context.manual_links:
        event = context.event_by_id.get(link["event_id"])
        if event is None:
            continue
        source_name = PurePosixPath(link["relative_path"]).name
        label = re.sub(r"\s+", " ", link.get("label") or "补充关联").strip()
        note = re.sub(r"\s+", " ", link.get("note") or "未填写补充说明").strip()
        lines.append(
            f"- 律师已将原件《{source_name}》手动关联至事件 **{event['event_id']}**"
            f"（标签：{label}；说明：{note}）。{context.evidence_tags[event['event_id']]}"
        )
    return lines


def _section_kind(title: str, index: int, total: int) -> str:
    normalized = re.sub(r"[\s（）：:、，,。“”\"'《》/／-]+", "", title)
    if re.match(r"^[一二三四五六七八九十]+、", title.strip()):
        if any(keyword in normalized for keyword in ("当事人", "主体", "基本情况")):
            return "parties_overview"
        if any(keyword in normalized for keyword in ("案情", "事实", "时间", "经过")):
            return "facts_overview"
        if any(keyword in normalized for keyword in ("争议", "焦点", "病灶")):
            return "issues_overview"
        if any(keyword in normalized for keyword in ("请求权", "法律", "风险", "责任", "依据")):
            return "law_overview"
        if any(keyword in normalized for keyword in ("证据", "取证", "诉讼", "策略", "建议")):
            return "evidence_overview"
        fallback_order = (
            "parties_overview",
            "facts_overview",
            "issues_overview",
            "law_overview",
            "evidence_overview",
        )
        return fallback_order[min(index, len(fallback_order) - 1)]
    if any(keyword in normalized for keyword in ("主体识别", "证据来源", "身份识别")):
        return "parties_identity"
    if any(keyword in normalized for keyword in ("主体关系", "待核实", "授权核验")):
        return "parties_verify"
    if any(keyword in normalized for keyword in ("当事人", "主体", "基本情况", "身份", "授权")):
        return "parties_overview"
    if any(keyword in normalized for keyword in ("关键事实", "履行经过", "履行经过", "事实与履行")):
        return "facts_key"
    if any(keyword in normalized for keyword in ("时间断点", "异常节点", "时间脉络节点", "静默")):
        return "facts_anomalies"
    if any(keyword in normalized for keyword in ("案情", "事实", "时间", "脉络", "经过")):
        return "facts_overview"
    if any(keyword in normalized for keyword in ("核心争议焦点", "争议焦点")):
        return "issues_focus"
    if any(keyword in normalized for keyword in ("五大病灶", "病灶扫描", "病灶剖析", "病灶")):
        return "issues_flags"
    if any(keyword in normalized for keyword in ("争议", "剖析", "问题")):
        return "issues_overview"
    if any(keyword in normalized for keyword in ("请求权基础", "请求权", "核对方向", "法律依据")):
        return "law_basis"
    if any(keyword in normalized for keyword in ("主要法律风险", "法律风险", "风险预判", "责任风险")):
        return "law_risk"
    if any(keyword in normalized for keyword in ("法律风险", "风险")):
        return "law_overview"
    if any(keyword in normalized for keyword in ("证据链缺口", "证据缺口", "缺口")):
        return "evidence_gaps"
    if any(keyword in normalized for keyword in ("取证", "诉讼策略", "取证与诉讼", "策略建议", "行动方案")):
        return "evidence_strategy"
    if any(keyword in normalized for keyword in ("工作顺序", "完成标准", "举证安排", "执行清单")):
        return "evidence_workflow"
    if any(keyword in normalized for keyword in ("证据", "策略", "建议", "诉讼", "行动")):
        return "evidence_overview"
    if total >= 5:
        fallback_order = (
            "parties_overview",
            "facts_overview",
            "issues_overview",
            "law_overview",
            "evidence_overview",
        )
        return fallback_order[min(index, len(fallback_order) - 1)]
    return "generic"


def _build_parties_body(context: MemoContext) -> str:
    speaker_events: dict[str, dict[str, Any]] = {}
    for event in _ordered_key_events(context, 16):
        speaker = event["speaker_or_author"].strip()
        if speaker and speaker not in speaker_events:
            speaker_events[speaker] = event
    blocks: list[str] = []
    for speaker, event in list(speaker_events.items())[:8]:
        blocks.append(
            f"- 现有材料中的发言或作者标识为 **{speaker}**，对应原始记录位于"
            f"《{PurePosixPath(event['jump_anchor']['relative_path']).name}》"
            f"{event['jump_anchor']['location']}。{context.evidence_tags[event['event_id']]}"
        )
    key_events = _ordered_key_events(context, 2)
    key_tags = " ".join(context.evidence_tags[event["event_id"]] for event in key_events)
    blocks.append(
        "- 上述标识仅反映证据中的发言人或作者字段，不当然等同于合同主体、法定代表人或诉讼当事人；"
        f"主体登记、授权委托及关联关系仍需以登记材料和授权文件核验。{key_tags}"
    )
    if _eligible_link_lines(context):
        blocks.extend(_eligible_link_lines(context)[:4])
    return "\n\n".join(blocks)


def _build_facts_body(context: MemoContext) -> str:
    blocks: list[str] = []
    for event in context.timeline_events:
        excerpt = _fact_excerpt(event).rstrip("。；;.")
        row = (
            f"- **{_event_time_label(event)}**，**{event['speaker_or_author']}**"
            f"形成记录：“{excerpt}”。{context.evidence_tags[event['event_id']]}"
        )
        blocks.append(row)
        if event["manual_note"].strip():
            compact_note = re.sub(r"\s+", " ", event["manual_note"]).strip()
            blocks.append(
                f"  - 律师批注（人工确认）：{_compact_for_prompt(compact_note, 700)}。"
                f"{context.evidence_tags[event['event_id']]}"
            )
    return "\n\n".join(blocks)


def _build_issues_body(context: MemoContext) -> str:
    severity_names = {"high": "高风险", "medium": "中风险", "low": "低风险"}
    blocks: list[str] = []
    for flag in context.flags:
        tags = [
            context.evidence_tags[event_id]
            for event_id in flag.get("related_event_ids", [])
            if event_id in context.event_by_id
        ]
        if not tags:
            continue
        blocks.append(
            f"- **{severity_names.get(flag.get('severity'), '风险提示')}｜{flag.get('title', '未命名病灶')}**："
            f"{_compact_for_prompt(str(flag.get('summary', '')), 700)} "
            f"风险说明：{_compact_for_prompt(str(flag.get('legal_risk_note', '')), 700)} "
            + " ".join(tags)
        )
    if not blocks:
        events = _ordered_key_events(context, 3)
        tags = " ".join(context.evidence_tags[event["event_id"]] for event in events)
        blocks.append(
            "- 当前 red_flags.json 未返回可引用的病灶警报。基于已星标及高优先级事件，"
            f"争议焦点仍需围绕合同履行、主体权限与证据完整性进行人工复核。{tags}"
        )
    return "\n\n".join(blocks)


def _build_evidence_body(context: MemoContext) -> str:
    blocks: list[str] = []
    missing_flags = [
        flag for flag in context.flags if flag.get("dimension") == "missing_evidence_link"
    ]
    for flag in missing_flags:
        tags = [
            context.evidence_tags[event_id]
            for event_id in flag.get("related_event_ids", [])
            if event_id in context.event_by_id
        ]
        if not tags:
            continue
        blocks.append(
            f"- 针对“{flag.get('title', '证据缺口')}”，应优先向委托人补充调取对应协议、原始载体、"
            f"寄送轨迹、签收回执或第三方记录，并说明不能提供原件的原因。{flag.get('summary', '')} "
            + " ".join(tags)
        )
    high_flags = [
        flag
        for flag in context.flags
        if flag.get("severity") == "high" and flag not in missing_flags
    ][:4]
    for flag in high_flags:
        tags = [
            context.evidence_tags[event_id]
            for event_id in flag.get("related_event_ids", [])
            if event_id in context.event_by_id
        ]
        if tags:
            blocks.append(
                f"- 对高风险病灶“{flag.get('title', '')}”，建议固定原始文件哈希、提取原始载体，"
                f"并围绕授权、送达、金额或履行状态补充相互印证的材料。"
                + " ".join(tags)
            )
    blocks.extend(_eligible_link_lines(context))
    if not blocks:
        events = _ordered_key_events(context, 3)
        tags = " ".join(context.evidence_tags[event["event_id"]] for event in events)
        blocks.append(
            "- 当前未发现可具体指向的幽灵证据警报；下一步仍应核对已星标事件对应的原件完整性、"
            f"形成过程、原始载体与送达链条，并按争议焦点整理证据目录。{tags}"
        )
    else:
        fallback_events = _ordered_key_events(context, 2)
        fallback_tags = " ".join(
            context.evidence_tags[event["event_id"]] for event in fallback_events
        )
        blocks.append(
            "- 对已固定证据应制作“证据名称—证明目的—原件位置—对应争点”索引，"
            f"并在举证期限前完成电子数据原始载体演示和关键原件核对。{fallback_tags}"
        )
    return "\n\n".join(blocks)


def _build_generic_body(context: MemoContext, title: str) -> str:
    events = _ordered_key_events(context, 4)
    blocks = [
        f"- 围绕“{title}”，现有结构化证据中可优先核对的关键记录如下，"
        "未在证据库出现的事实、日期或金额均未补写："
        + " ".join(context.evidence_tags[event["event_id"]] for event in events[:1])
    ]
    for event in events:
        excerpt = _fact_excerpt(event, 260).rstrip("。；;.")
        blocks.append(
            f"- {_event_time_label(event)}，{event['speaker_or_author']}的记录载明"
            f"“{excerpt}”。{context.evidence_tags[event['event_id']]}"
        )
    return "\n\n".join(blocks)


def _join_tags(context: MemoContext, event_ids: list[str], limit: int = 12) -> str:
    tags: list[str] = []
    for event_id in event_ids:
        tag = context.evidence_tags.get(event_id)
        if tag and tag not in tags:
            tags.append(tag)
        if len(tags) >= limit:
            break
    if not tags:
        tags = [
            context.evidence_tags[event["event_id"]]
            for event in _ordered_key_events(context, 2)
        ]
    return " ".join(tags)


def _flag_tags(context: MemoContext, flag: dict[str, Any], limit: int = 10) -> str:
    return _join_tags(
        context,
        [
            event_id
            for event_id in flag.get("related_event_ids", [])
            if isinstance(event_id, str) and event_id in context.evidence_tags
        ],
        limit=limit,
    )


def _flags_of_dimension(context: MemoContext, dimension_id: str) -> list[dict[str, Any]]:
    return [flag for flag in context.flags if flag.get("dimension") == dimension_id]


def _build_parties_overview(context: MemoContext) -> str:
    speaker_events: list[dict[str, Any]] = []
    seen: set[str] = set()
    for event in context.timeline_events:
        speaker = event["speaker_or_author"].strip()
        if speaker and speaker not in seen:
            seen.add(speaker)
            speaker_events.append(event)
    tags = _join_tags(
        context,
        [event["event_id"] for event in speaker_events[:5]],
        limit=5,
    )
    blocks = [
        f"- 本次可检索证据覆盖 **{len(context.events)}** 条结构化事件，材料中可识别的发言或作者标识共 "
        f"**{len(seen)}** 类；当前数据库仅能支持主体线索梳理，尚不能仅凭聊天昵称确认诉讼主体资格。{tags}"
    ]
    if context.manual_links:
        link_tags = _join_tags(
            context,
            [
                link["event_id"]
                for link in context.manual_links
                if link["event_id"] in context.evidence_tags
            ],
            limit=4,
        )
        blocks.append(
            f"- 律师已在工作台补充 **{len(context.manual_links)}** 条手动关联，相关说明已作为人工确认"
            f"线索纳入文书，不改变原始证据内容。{link_tags}"
        )
    return "\n\n".join(blocks)


def _build_parties_verify(context: MemoContext) -> str:
    flags = _flags_of_dimension(context, "actor_authority_drift")
    blocks: list[str] = []
    for flag in flags[:6]:
        blocks.append(
            f"- 针对“{flag.get('title', '主体与授权线索')}”，应重点核验行为人的任职状态、授权范围、"
            f"权利外观、相对人是否善意以及是否存在事后追认。{_flag_tags(context, flag, 6)}"
        )
    if not blocks:
        events = _ordered_key_events(context, 3)
        blocks.append(
            "- 当前本地规则未形成专门的主体授权病灶；仍应结合工商登记、授权委托书、"
            f"印章使用记录和收付款账户归属核对代表权限。{_join_tags(context, [event['event_id'] for event in events])}"
        )
    return "\n\n".join(blocks)


def _build_facts_overview(context: MemoContext) -> str:
    first = context.timeline_events[0]
    last = context.timeline_events[-1]
    tag_ids = [first["event_id"]]
    if last["event_id"] != first["event_id"]:
        tag_ids.append(last["event_id"])
    contract_ids = [
        event["event_id"]
        for event in context.timeline_events
        if context.heat_by_event.get(event["event_id"], {}).get("contract_clause")
    ]
    moody_events = [
        event for event in context.timeline_events if event["time_precision"] != "exact"
    ]
    blocks = [
        f"- 文书所依据的关键时间轴覆盖 **{first['timestamp']}** 至 **{last['timestamp']}**，"
        f"共纳入 {len(context.timeline_events)} 条高优先级事件；其中星标 {len(context.starred_events)} 条、"
        f"病灶线索 {len(context.flags)} 条、合同条款信号 {len(contract_ids)} 条。"
        + _join_tags(context, tag_ids)
    ]
    if moody_events:
        blocks.append(
            f"- 本次上下文中有 {len(moody_events)} 条事件的日期或文件时间并非正文精确时间，"
            "相关时间只能作为排查线索，不能据此直接认定行为发生时刻。"
            + _join_tags(context, [event["event_id"] for event in moody_events[:4]])
        )
    else:
        blocks.append(
            "- 本次纳入时间轴的事件均带有正文识别的时间标记；对仅有日期或文件修改时间的全部事件，"
            "在最终定稿前仍需核对原始载体。"
            + _join_tags(context, tag_ids)
        )
    return "\n\n".join(blocks)


def _build_facts_anomalies(context: MemoContext) -> str:
    flags = _flags_of_dimension(context, "temporal_anomalies")
    if flags:
        return "\n\n".join(
            f"- **{flag.get('title', '时间轴异常')}**：{flag.get('summary', '')} "
            f"{flag.get('legal_risk_note', '')} {_flag_tags(context, flag, 12)}"
            for flag in flags[:8]
        )
    events = _ordered_key_events(context, 2)
    return (
        "- 当前侦查报告未形成超过阈值的静默断点或月度爆发警报；对材料中未入库的沟通空档，"
        f"仍建议结合原始载体继续核对。{_join_tags(context, [event['event_id'] for event in events])}"
    )


def _build_issues_overview(context: MemoContext) -> str:
    severity_counts = Counter(str(flag.get("severity", "")) for flag in context.flags)
    dimension_counts = Counter(str(flag.get("dimension", "")) for flag in context.flags)
    tag_ids = [
        event_id
        for flag in context.flags
        for event_id in flag.get("related_event_ids", [])
        if isinstance(event_id, str)
    ][:12]
    if not tag_ids:
        tag_ids = [event["event_id"] for event in _ordered_key_events(context, 2)]
    blocks = [
        f"- 五维病灶初筛共形成 **{len(context.flags)}** 条警报，其中高风险 {severity_counts.get('high', 0)} 条、"
        f"中风险 {severity_counts.get('medium', 0)} 条、低风险 {severity_counts.get('low', 0)} 条，"
        f"涉及 {len(dimension_counts)} 个维度。{_join_tags(context, tag_ids)}"
    ]
    blocks.append(
        "- 争议焦点应从合同文本与实际履行的差异、权利义务变动、履行障碍、主体授权及证据充分性中提炼；"
        "病灶警报只用于确定审阅顺序，不能替代对构成要件和抗辩事由的逐项判断。"
        + _join_tags(context, tag_ids[:4])
    )
    return "\n\n".join(blocks)


def _build_issues_focus(context: MemoContext) -> str:
    blocks: list[str] = []
    grouped: dict[str, dict[str, Any]] = {}
    for flag in context.flags:
        grouped.setdefault(str(flag.get("dimension", "")), flag)
    for flag in grouped.values():
        blocks.append(
            f"- 围绕“{flag.get('title', '病灶线索')}”，应把“{_compact_for_prompt(str(flag.get('summary', '')), 360)}”"
            f"作为待检验命题，并同时审查相反证据、形成时间和证明目的。{_flag_tags(context, flag, 8)}"
        )
    if not blocks:
        events = _ordered_key_events(context, 3)
        blocks.append(
            "- 因病灶报告暂无警报，建议围绕合同成立、实际履行、履行障碍与证据真实性四个方向"
            f"人工提炼争议焦点。{_join_tags(context, [event['event_id'] for event in events])}"
        )
    return "\n\n".join(blocks)


def _contract_signal_events(context: MemoContext) -> list[dict[str, Any]]:
    return [
        event
        for event in context.timeline_events
        if context.heat_by_event.get(event["event_id"], {}).get("contract_clause")
    ]


def _build_law_overview(context: MemoContext) -> str:
    contract_events = _contract_signal_events(context)
    tags_ids = [event["event_id"] for event in contract_events[:5]]
    if not tags_ids:
        tags_ids = [event["event_id"] for event in _ordered_key_events(context, 3)]
    blocks = [
        "- 请求权审查应依次核对合同约定、履行事实、违约或致损行为、因果关系、损失范围与抗辩事由；"
        f"当前材料中识别到 {len(contract_events)} 条正式合同条款信号，应作为合同解释和请求权筛选的起点。"
        + _join_tags(context, tags_ids)
    ]
    blocks.append(
        "- 在未完成现行法检索和原件核验前，本文不对胜诉结果作承诺，也不虚构具体法条编号；"
        f"承办律师应结合客户地位、合同效力和证据充分性选择继续履行、解除、返还、违约金或损害赔偿等路径。{_join_tags(context, tags_ids[:3])}"
    )
    return "\n\n".join(blocks)


def _build_law_basis(context: MemoContext) -> str:
    contract_events = _contract_signal_events(context)
    blocks: list[str] = []
    for event in contract_events[:10]:
        excerpt = _fact_excerpt(event, 300).rstrip("。；;.")
        blocks.append(
            f"- 合同条款信号出现在 **{_event_time_label(event)}** 的记录中：“{excerpt}”"
            f" 应从中逐项拆解付款、交付、违约责任、解除条件及争议解决约定。{context.evidence_tags[event['event_id']]}"
        )
    if not blocks:
        events = _ordered_key_events(context, 3)
        blocks.append(
            "- 当前事件库未检测到明确标注“合同约定、本协议、第X条、违约责任”等正式条款信号，"
            "需向委托人调取完整合同文本后再确定请求权基础。"
            + _join_tags(context, [event["event_id"] for event in events])
        )
    return "\n\n".join(blocks)


def _build_law_risk(context: MemoContext) -> str:
    flags = [
        flag
        for flag in context.flags
        if flag.get("severity") in {"high", "medium"}
    ][:8]
    if flags:
        return "\n\n".join(
            f"- **{flag.get('title', '风险点')}**：{_compact_for_prompt(str(flag.get('legal_risk_note', '')), 680)} "
            f"该判断的证据基础为：{_flag_tags(context, flag, 8)}"
            for flag in flags
        )
    events = _ordered_key_events(context, 3)
    return (
        "- 当前没有达到高、中风险的智能病灶提示；主要风险仍是合同原件、履行凭证、授权链和"
        f"电子数据完整性未被单独验证。{_join_tags(context, [event['event_id'] for event in events])}"
    )


def _build_evidence_overview(context: MemoContext) -> str:
    missing = _flags_of_dimension(context, "missing_evidence_link")
    high_count = sum(1 for flag in context.flags if flag.get("severity") == "high")
    tag_ids: list[str] = []
    for flag in missing[:4]:
        tag_ids.extend(
            event_id
            for event_id in flag.get("related_event_ids", [])
            if isinstance(event_id, str)
        )
    if not tag_ids:
        tag_ids = [event["event_id"] for event in _ordered_key_events(context, 3)]
    return "\n\n".join(
        [
            f"- 当前证据链排查识别高风险病灶 **{high_count}** 条、疑似缺失材料警报 **{len(missing)}** 条、"
            f"律师手动关联 **{len(context.manual_links)}** 条；补证工作应优先服务于这些争点。"
            + _join_tags(context, tag_ids),
            "- 证据目录应逐项列明名称、形成主体、形成时间、原始载体、保管位置、证明目的、"
            "对应争点和瑕疵说明，避免仅以清洗文字替代原件核对。"
            + _join_tags(context, tag_ids[:4]),
        ]
    )


def _build_evidence_workflow(context: MemoContext) -> str:
    priority_flags = [
        flag
        for flag in context.flags
        if flag.get("dimension") == "missing_evidence_link" or flag.get("severity") == "high"
    ][:6]
    blocks: list[str] = []
    for flag in priority_flags:
        blocks.append(
            f"- 工作项：围绕“{flag.get('title', '重点缺口')}”确认材料是否存在、由谁保管、能否取得原件，"
            f"并记录无法提供的客观原因；完成后回填证据目录与庭审提纲。{_flag_tags(context, flag, 8)}"
        )
    if not blocks:
        events = _ordered_key_events(context, 3)
        blocks.append(
            "- 工作项：完成原件与电子载体核对、编制证据目录、固定送达地址与诉讼时效材料，"
            f"并在举证期限前形成证据交换清单。{_join_tags(context, [event['event_id'] for event in events])}"
        )
    return "\n\n".join(blocks)


def _offline_section_body(kind: str, context: MemoContext, title: str) -> str:
    if kind == "parties_overview":
        return _build_parties_overview(context)
    if kind == "parties_identity":
        return _build_parties_body(context)
    if kind == "parties_verify":
        return _build_parties_verify(context)
    if kind == "facts_overview":
        return _build_facts_overview(context)
    if kind == "facts_key":
        return _build_facts_body(context)
    if kind == "facts_anomalies":
        return _build_facts_anomalies(context)
    if kind == "issues_overview":
        return _build_issues_overview(context)
    if kind == "issues_focus":
        return _build_issues_focus(context)
    if kind == "issues_flags":
        return _build_issues_body(context)
    if kind == "law_overview":
        return _build_law_overview(context)
    if kind == "law_basis":
        return _build_law_basis(context)
    if kind == "law_risk":
        return _build_law_risk(context)
    if kind == "evidence_overview":
        return _build_evidence_overview(context)
    if kind == "evidence_gaps":
        return _build_evidence_body(context)
    if kind == "evidence_strategy":
        return _build_evidence_workflow(context)
    if kind == "evidence_workflow":
        return _build_evidence_workflow(context)
    return _build_generic_body(context, title)


def _offline_sections(template: TemplateSpec, context: MemoContext) -> list[MemoSection]:
    sections: list[MemoSection] = []
    total = len(template.sections)
    for index, section in enumerate(template.sections):
        kind = _section_kind(section.title, index, total)
        body = _offline_section_body(kind, context, section.title)
        sections.append(MemoSection(section.level, section.title, body))
    return sections


def _normalized_heading(value: str) -> str:
    cleaned = re.sub(r"[\s：:、，,。.．（）()“”\"'《》/／-]+", "", value).casefold()
    cleaned = re.sub(r"^[一二三四五六七八九十0-9]+", "", cleaned)
    return cleaned


def _template_skeleton_json(template: TemplateSpec) -> str:
    rows = [
        {"index": index + 1, "level": section.level, "title": section.title}
        for index, section in enumerate(template.sections)
    ]
    return json.dumps(rows, ensure_ascii=False, indent=2)


def _build_online_messages(
    *,
    template: TemplateSpec,
    context: MemoContext,
    report_title: str,
) -> list[dict[str, str]]:
    event_limit = _event_char_limit()
    star_blocks = [
        _event_prompt_block(
            event,
            content_limit=event_limit,
            heat_info=context.heat_by_event.get(event["event_id"]),
            priority_labels=["星标", "律师批注"],
        )
        for event in context.starred_events
    ]
    flag_blocks = [
        _flag_prompt_block(flag, context.event_by_id)
        for flag in context.flags
    ]
    link_lines = _eligible_link_lines(context)
    star_ids = {event["event_id"] for event in context.starred_events}
    timeline_blocks = [
        _event_prompt_block(
            event,
            content_limit=min(event_limit, 1400),
            heat_info=context.heat_by_event.get(event["event_id"]),
            priority_labels=["关键时间轴"],
        )
        for event in context.timeline_events
        if event["event_id"] not in star_ids
    ]
    style_examples = "\n\n".join(
        f"示例段落 {index + 1}：{sample}"
        for index, sample in enumerate(template.style_samples or [])
    ) or "模板未提供可提取的正文样段，请采用严谨、克制、分点明确的律所实务文风。"
    evidence_context = (
        "### 一、最高优先级：星标事件与律师批注\n\n"
        + ("\n\n".join(star_blocks) if star_blocks else "（本次没有 manual_star=true 的事件）")
        + "\n\n### 二、病灶警报（必须逐项审查，但不得直接当成既定事实）\n\n"
        + ("\n\n".join(flag_blocks) if flag_blocks else "（red_flags.json 未返回病灶）")
        + "\n\n### 三、律师手动关联\n\n"
        + ("\n".join(link_lines) if link_lines else "（没有有效的手动关联）")
        + "\n\n### 四、正式合同条款信号、高热度及关键时间轴（时间升序）\n\n"
        + ("\n\n".join(timeline_blocks) if timeline_blocks else "（无额外非星标关键事件）")
    )
    user_prompt = f"""
请为案件“{context.case_name}”撰写《{report_title}》。

## 一、模板骨架（必须原样遵循标题、层级和顺序）

{_template_skeleton_json(template)}

## 二、模板行文风格示例（只学习文风，不得把示例内容当作本案事实）

{style_examples}

## 三、结构化证据、病灶和人工标记

{evidence_context}

## 四、强制规则

1. 只能使用上述证据上下文中出现的事实、日期、金额、主体和事件编号；上下文没有的信息必须明确写为“现有材料未载明”或“尚需核实”，严禁补造。
2. 每一关键事实段落或列表项都必须在其句末附上一个或多个原始证据标签，格式必须逐字保持为：
   [证据索引: EV_YYYYMMDD_序号 | 来源: 原文件名 (位置)]
   只能复制上面已经给出的完整标签，不得修改标点、空格、文件名或位置，不得使用上下文之外的事件编号。
3. 每个 sections 条目的 title、level 必须与模板骨架对应项完全一致，顺序不得调整；body 内不要再出现 Markdown 标题（#）。
4. body 使用清晰段落或短列表；每个非空事实段落/列表项末尾都必须有证据标签。纯建议和风险提示也应绑定其证据来源。
5. 严格区分：证据原文、律师批注、侦查规则提示、待核实推测和最终法律判断。不得虚构法条编号、司法解释名称、裁判结果、金额或时间。
6. 离线无法确认的工商信息、身份关系、法律条文和最终请求权结论，应写明需要律师进一步核验，不要用模糊语气假装已经证实。
7. 返回且只返回一个 JSON 对象，不要代码围栏或额外解释：
{{
  "report_title": "{report_title}",
  "sections": [
    {{"level": 2, "title": "必须与模板第一项一致", "body": "正文，结尾必须有证据标签"}}
  ]
}}
""".strip()
    system_prompt = (
        "你是中国律师事务所的高级争议解决律师与法律文书审阅人。你只能依据提供的案件证据撰写，"
        "不得利用常识补造任何案件事实、日期、金额、主体、法律条文或裁判结论。"
        "你会对事实与证据逐段对应，并为每个事实段落保留规范、可校验的原始证据索引。"
    )
    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]


def _extract_llm_sections(
    payload: dict[str, Any],
) -> list[dict[str, Any]]:
    raw_sections = payload.get("sections")
    if not isinstance(raw_sections, list):
        raise MemoError("模型返回 JSON 缺少 sections 数组。")
    normalized: list[dict[str, Any]] = []
    for item in raw_sections:
        if not isinstance(item, dict):
            continue
        title = item.get("title")
        body = item.get("body", item.get("content"))
        if isinstance(title, str) and title.strip() and isinstance(body, str) and body.strip():
            normalized.append(
                {
                    "level": item.get("level"),
                    "title": title.strip(),
                    "body": body.strip(),
                }
            )
    if not normalized:
        raise MemoError("模型未返回可用的 sections 内容。")
    return normalized


def _generate_online_sections(
    *,
    case_dir: Path,
    template: TemplateSpec,
    context: MemoContext,
    offline_sections: list[MemoSection],
    report_title: str,
    log_callback: Callable[[str], None],
) -> tuple[str, list[MemoSection], list[str], bool]:
    detective = _load_detective_module()
    config = detective.load_llm_config(APP_ROOT, case_dir)
    if not config.configured:
        raise MemoError("未配置 LLM_API_KEY")
    messages = _build_online_messages(
        template=template,
        context=context,
        report_title=report_title,
    )
    log_callback(
        f"在线 LLM 撰写：模型 {config.model}，模板骨架 {len(template.sections)} 节，"
        f"关键事件 {len(context.timeline_events)} 条，红旗 {len(context.flags)} 条。"
    )
    try:
        response = detective._call_llm(config, messages)
        parsed = detective._parse_model_json(detective._message_text(response))
        raw_sections = _extract_llm_sections(parsed)
    except Exception as exc:
        raise MemoError(f"在线模型调用或 JSON 解析失败：{exc}") from exc

    by_title: dict[str, dict[str, Any]] = {}
    for item in raw_sections:
        by_title[_normalized_heading(item["title"])] = item
    final_sections: list[MemoSection] = []
    warnings: list[str] = []
    used_online_count = 0
    for index, expected in enumerate(template.sections):
        candidate = by_title.get(_normalized_heading(expected.title))
        if candidate is None and index < len(raw_sections):
            candidate = raw_sections[index]
        if candidate is None:
            final_sections.append(offline_sections[index])
            warnings.append(f"模型缺少“{expected.title}”，该节已使用离线证据化内容。")
            continue
        body = candidate["body"].strip()
        valid, _count, _ids, reason = _validate_citation_body(body, context)
        if valid:
            final_sections.append(MemoSection(expected.level, expected.title, body))
            used_online_count += 1
        else:
            final_sections.append(offline_sections[index])
            reason_summary = reason.split("：", 1)[0]
            warnings.append(
                f"模型章节“{expected.title}”未通过证据溯源校验（{reason_summary}），"
                "已替换为离线证据化内容。"
            )
    if used_online_count == 0:
        return report_title, offline_sections, warnings, False
    model_title = parsed.get("report_title")
    if isinstance(model_title, str) and 4 <= len(model_title.strip()) <= 80:
        report_title = model_title.strip()
    return report_title, final_sections, warnings, True


def _timestamped_output_paths(
    case_dir: Path,
    template_name: str,
) -> tuple[Path, Path]:
    output_dir = case_dir / LEGAL_MEMOS_DIR_NAME
    output_dir.mkdir(parents=True, exist_ok=True)
    timestamp = _now_local().strftime("%Y%m%d_%H%M%S")
    safe_name = safe_component(template_name, 36)
    base_name = f"案情简介与法律分析_{safe_name}_{timestamp}"
    candidate = base_name
    index = 2
    while any(
        (output_dir / f"{candidate}{suffix}").exists()
        for suffix in (".md", ".docx")
    ):
        candidate = f"{base_name}_{index:02d}"
        index += 1
    return output_dir / f"{candidate}.md", output_dir / f"{candidate}.docx"


def _render_markdown(
    draft: MemoDraft,
    spec: TemplateSpec,
    context: MemoContext,
) -> str:
    lines = [
        f"# {draft.title}",
        "",
        f"> **案件：** {context.case_name}  ",
        f"> **使用模板：** {spec.name}（{spec.format.upper()}）  ",
        f"> **生成时间：** {draft.generated_at}  ",
        f"> **生成模式：** {draft.mode_label}  ",
        f"> **证据基数：** 事件 {len(context.events)} 条；星标 {len(context.starred_events)} 条；"
        f"病灶 {len(context.flags)} 条；手动关联 {len(context.manual_links)} 条  ",
        f"> **引用校验：** {draft.citation_count} 个标准证据索引，涉及 {len(draft.used_event_ids)} 条事件",
        "",
    ]
    if draft.mode != "online_llm":
        lines.extend(
            [
                "> 本文件为离线结构化汇编版，未进行在线大模型深度法理推演；"
                "全部事实均来自清洗后的证据库，最终法律意见应由承办律师复核。",
                "",
            ]
        )
    else:
        lines.extend(
            [
                "> 本文书由在线大模型辅助起草，并已通过事件编号、标准索引格式和逐段溯源校验；"
                "最终法律判断仍应由承办律师复核。",
                "",
            ]
        )
    if draft.warnings:
        lines.extend(["## 编排与校验提示", ""])
        for warning in draft.warnings:
            lines.extend([f"- {warning}", ""])
    for section in draft.sections:
        lines.append(f"{'#' * min(6, section.level + 1)} {section.title}")
        lines.append("")
        lines.append(section.body.strip())
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def _set_run_font(run: Any, font_name: str, size: float, bold: bool | None = None) -> None:
    run.font.name = font_name
    run.font.size = Pt(size)
    if bold is not None:
        run.bold = bold
    run._element.get_or_add_rPr().rFonts.set(qn("w:eastAsia"), font_name)


def _add_page_field(paragraph: Any, instruction_text: str) -> None:
    run = paragraph.add_run()
    begin = OxmlElement("w:fldChar")
    begin.set(qn("w:fldCharType"), "begin")
    instruction = OxmlElement("w:instrText")
    instruction.set(qn("xml:space"), "preserve")
    instruction.text = f" {instruction_text} "
    separate = OxmlElement("w:fldChar")
    separate.set(qn("w:fldCharType"), "separate")
    placeholder = OxmlElement("w:t")
    placeholder.text = "1"
    end = OxmlElement("w:fldChar")
    end.set(qn("w:fldCharType"), "end")
    run._r.extend([begin, instruction, separate, placeholder, end])


def _paragraph_alignment(name: str) -> WD_ALIGN_PARAGRAPH:
    return {
        "CENTER": WD_ALIGN_PARAGRAPH.CENTER,
        "LEFT": WD_ALIGN_PARAGRAPH.LEFT,
        "RIGHT": WD_ALIGN_PARAGRAPH.RIGHT,
        "DISTRIBUTE": WD_ALIGN_PARAGRAPH.DISTRIBUTE,
    }.get(name, WD_ALIGN_PARAGRAPH.JUSTIFY)


def _add_inline_runs(
    paragraph: Any,
    text: str,
    *,
    font_name: str,
    font_size: float,
    base_bold: bool = False,
) -> None:
    pattern = re.compile(r"(\*\*.+?\*\*|`[^`\n]+`|\[证据索引:[^\]\n]*\])")
    position = 0
    for matched in pattern.finditer(text):
        if matched.start() > position:
            run = paragraph.add_run(text[position : matched.start()])
            _set_run_font(run, font_name, font_size, base_bold)
        token = matched.group(0)
        if token.startswith("**") and token.endswith("**"):
            run = paragraph.add_run(token[2:-2])
            _set_run_font(run, font_name, font_size, True)
        elif token.startswith("`") and token.endswith("`"):
            run = paragraph.add_run(token[1:-1])
            _set_run_font(run, "Menlo", max(8.5, font_size - 1.0), base_bold)
        else:
            run = paragraph.add_run(token)
            _set_run_font(run, font_name, max(8.5, font_size - 2.0), False)
            run.font.color.rgb = RGBColor(49, 95, 128)
        position = matched.end()
    if position < len(text):
        run = paragraph.add_run(text[position:])
        _set_run_font(run, font_name, font_size, base_bold)


def _add_body_block(
    document: Any,
    text: str,
    *,
    profile: dict[str, Any],
    is_bullet: bool,
) -> None:
    font_name = str(profile.get("body_font") or "宋体")
    font_size = float(profile.get("body_size") or 12.0)
    line_spacing = float(profile.get("line_spacing") or 1.5)
    first_indent = float(profile.get("first_line_indent") or 24.0)
    if is_bullet:
        paragraph = document.add_paragraph(style="List Bullet")
        paragraph.paragraph_format.left_indent = Cm(0.74)
        paragraph.paragraph_format.first_line_indent = Cm(-0.37)
        alignment = WD_ALIGN_PARAGRAPH.LEFT
    else:
        paragraph = document.add_paragraph()
        paragraph.paragraph_format.first_line_indent = Pt(first_indent)
        alignment = _paragraph_alignment(str(profile.get("alignment") or "JUSTIFY"))
    paragraph.alignment = alignment
    paragraph.paragraph_format.line_spacing = line_spacing
    paragraph.paragraph_format.space_after = Pt(5)
    paragraph.paragraph_format.widow_control = True
    _add_inline_runs(
        paragraph,
        text,
        font_name=font_name,
        font_size=font_size,
        base_bold=False,
    )


def _add_markdown_body(document: Any, body: str, profile: dict[str, Any]) -> None:
    for block in re.split(r"\n\s*\n", body.strip()):
        lines = [line.strip() for line in block.splitlines() if line.strip()]
        if not lines:
            continue
        if all(re.match(r"^(?:[-*+]|\d+[.)])\s+", line) for line in lines):
            for line in lines:
                if re.match(r"^[-*+]\s+", line):
                    _add_body_block(
                        document,
                        re.sub(r"^[-*+]\s+", "", line),
                        profile=profile,
                        is_bullet=True,
                    )
                else:
                    _add_body_block(
                        document,
                        re.sub(r"^\d+[.)]\s+", "", line),
                        profile=profile,
                        is_bullet=False,
                    )
        else:
            _add_body_block(
                document,
                " ".join(lines),
                profile=profile,
                is_bullet=False,
            )


def _render_docx(
    draft: MemoDraft,
    spec: TemplateSpec,
    context: MemoContext,
    output_path: Path,
) -> None:
    document = Document()
    section = document.sections[0]
    section.page_width = Cm(21.0)
    section.page_height = Cm(29.7)
    section.top_margin = Cm(2.54)
    section.bottom_margin = Cm(2.54)
    section.left_margin = Cm(3.0)
    section.right_margin = Cm(2.6)
    section.different_first_page_header_footer = True
    profile = spec.style_profile or _default_style_profile()
    body_font = str(profile.get("body_font") or "宋体")
    body_size = float(profile.get("body_size") or 12.0)
    heading_font = str(profile.get("heading_font") or "黑体")
    heading_sizes = profile.get("heading_sizes") or {1: 16.0, 2: 14.0, 3: 12.0}

    normal = document.styles["Normal"]
    normal.font.name = body_font
    normal.font.size = Pt(body_size)
    normal._element.get_or_add_rPr().rFonts.set(qn("w:eastAsia"), body_font)
    for style_name in ("Heading 1", "Heading 2", "Heading 3", "List Bullet"):
        try:
            style = document.styles[style_name]
            style.font.name = heading_font if style_name.startswith("Heading") else body_font
            style._element.get_or_add_rPr().rFonts.set(
                qn("w:eastAsia"),
                heading_font if style_name.startswith("Heading") else body_font,
            )
        except KeyError:
            continue

    header = section.header.paragraphs[0]
    header.alignment = WD_ALIGN_PARAGRAPH.CENTER
    header_run = header.add_run(f"{context.case_name}｜案情简介与法律分析")
    _set_run_font(header_run, body_font, 9.0, False)
    header_run.font.color.rgb = RGBColor(108, 112, 108)
    footer = section.footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
    prefix = footer.add_run("第 ")
    _set_run_font(prefix, body_font, 9.0, False)
    _add_page_field(footer, "PAGE")
    middle = footer.add_run(" 页 / 共 ")
    _set_run_font(middle, body_font, 9.0, False)
    _add_page_field(footer, "NUMPAGES")
    suffix = footer.add_run(" 页")
    _set_run_font(suffix, body_font, 9.0, False)

    kicker = document.add_paragraph()
    kicker.alignment = WD_ALIGN_PARAGRAPH.CENTER
    kicker.paragraph_format.space_before = Pt(72)
    kicker_run = kicker.add_run("案件法律分析文书")
    _set_run_font(kicker_run, heading_font, 11.0, False)
    kicker_run.font.color.rgb = RGBColor(158, 48, 41)

    title_paragraph = document.add_paragraph()
    title_paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    title_paragraph.paragraph_format.space_before = Pt(12)
    title_paragraph.paragraph_format.space_after = Pt(28)
    title_run = title_paragraph.add_run(draft.title)
    _set_run_font(title_run, "宋体", 22.0, True)

    metadata_rows = [
        ("案件名称", context.case_name),
        ("使用模板", f"{spec.name}（{spec.format.upper()}）"),
        ("生成时间", draft.generated_at),
        ("生成模式", draft.mode_label),
        (
            "证据基数",
            f"事件 {len(context.events)} 条；星标 {len(context.starred_events)} 条；"
            f"病灶 {len(context.flags)} 条；手动关联 {len(context.manual_links)} 条",
        ),
        ("引用校验", f"标准证据索引 {draft.citation_count} 个；涉及事件 {len(draft.used_event_ids)} 条"),
    ]
    table = document.add_table(rows=len(metadata_rows), cols=2)
    table.autofit = False
    table.columns[0].width = Cm(3.2)
    table.columns[1].width = Cm(12.0)
    for row_index, (label, value) in enumerate(metadata_rows):
        left, right = table.rows[row_index].cells
        left.text = label
        right.text = value
        for cell, bold_value in ((left, True), (right, False)):
            for paragraph in cell.paragraphs:
                paragraph.paragraph_format.space_after = Pt(2)
                for run in paragraph.runs:
                    _set_run_font(run, body_font, 10.5, bold_value)
    note = document.add_paragraph()
    note.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    note.paragraph_format.first_line_indent = Pt(21)
    note.paragraph_format.line_spacing = 1.4
    note.paragraph_format.space_before = Pt(24)
    note_text = (
        "文书说明：本文件的事实陈述仅来源于案件清洗后的结构化证据及律师人工标记，"
        "标准证据索引指向原始文件及具体位置。文书分析不替代承办律师对原件真实性、完整性与现行法律适用的最终判断。"
    )
    if draft.mode != "online_llm":
        note_text += " 本版本为离线结构化汇编版，未进行在线大模型深度法理推演。"
    note_run = note.add_run(note_text)
    _set_run_font(note_run, body_font, 10.0, False)
    note_run.font.color.rgb = RGBColor(88, 94, 90)

    document.add_page_break()
    for memo_section in draft.sections:
        level = min(max(memo_section.level, 1), 3)
        heading = document.add_heading("", level=level)
        heading.alignment = WD_ALIGN_PARAGRAPH.LEFT
        heading.paragraph_format.keep_with_next = True
        heading.paragraph_format.space_before = Pt({1: 14, 2: 10, 3: 7}[level])
        heading.paragraph_format.space_after = Pt(6)
        heading_run = heading.add_run(memo_section.title)
        _set_run_font(
            heading_run,
            heading_font,
            float(heading_sizes.get(level, {1: 16, 2: 14, 3: 12}[level])),
            True,
        )
        heading_run.font.color.rgb = RGBColor(31, 38, 33)
        _add_markdown_body(document, memo_section.body, profile)

    document.core_properties.title = draft.title
    document.core_properties.subject = f"{context.case_name}｜案情简介与法律分析"
    document.core_properties.author = "案件梳理工作平台"
    document.core_properties.comments = f"模板：{spec.name}；模式：{draft.mode_label}"

    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            prefix=f".{output_path.name}.",
            suffix=".tmp.docx",
            dir=output_path.parent,
            delete=False,
        ) as handle:
            temporary_path = Path(handle.name)
        document.save(str(temporary_path))
        os.replace(temporary_path, output_path)
    finally:
        if temporary_path is not None and temporary_path.exists():
            temporary_path.unlink()


def _write_pair_atomically(
    *,
    md_path: Path,
    md_content: str,
    docx_path: Path,
    draft: MemoDraft,
    spec: TemplateSpec,
    context: MemoContext,
) -> None:
    md_temp: Path | None = None
    docx_temp: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="\n",
            prefix=f".{md_path.name}.",
            suffix=".tmp.md",
            dir=md_path.parent,
            delete=False,
        ) as handle:
            handle.write(md_content)
            handle.flush()
            os.fsync(handle.fileno())
            md_temp = Path(handle.name)
        with tempfile.NamedTemporaryFile(
            prefix=f".{docx_path.name}.",
            suffix=".tmp.docx",
            dir=docx_path.parent,
            delete=False,
        ) as handle:
            docx_temp = Path(handle.name)
        _render_docx(draft, spec, context, docx_temp)
        os.replace(md_temp, md_path)
        md_temp = None
        os.replace(docx_temp, docx_path)
        docx_temp = None
    except OSError as exc:
        raise MemoError("法律文书文件写入失败，请检查磁盘空间与目录权限。") from exc
    finally:
        for temporary in (md_temp, docx_temp):
            if temporary is not None and temporary.exists():
                temporary.unlink()


def generate_legal_memo(
    case_dir: Path,
    template_path: Path,
    *,
    allow_llm: bool = True,
    log_callback: Callable[[str], None] = print,
) -> MemoGenerationResult:
    """同步最新人工状态，生成带证据溯源的 Markdown 与 Word 文书。"""

    case_dir = case_dir.resolve()
    spec = parse_template(template_path)
    for warning in spec.warnings:
        log_callback(f"模板提示：{warning}")
    context = assemble_memo_context(
        case_dir,
        app_root=APP_ROOT,
        log_callback=log_callback,
    )
    for warning in context.warnings:
        log_callback(f"上下文提示：{warning}")
    offline_sections = _offline_sections(spec, context)
    offline_valid, offline_count, offline_ids, offline_reason = validate_document_sections(
        offline_sections,
        context,
    )
    if not offline_valid:
        raise MemoError(f"离线证据化章节校验失败：{offline_reason}")

    warnings = list(spec.warnings) + list(context.warnings)
    detective = _load_detective_module()
    config = detective.load_llm_config(APP_ROOT, case_dir)
    mode = "offline"
    mode_label = "离线结构化汇编版"
    report_title = "案情简介与法律分析（离线结构化汇编版）"
    sections = offline_sections
    if allow_llm and config.configured:
        try:
            report_title, sections, online_warnings, used_online = _generate_online_sections(
                case_dir=case_dir,
                template=spec,
                context=context,
                offline_sections=offline_sections,
                report_title="案情简介与法律分析",
                log_callback=log_callback,
            )
            warnings.extend(online_warnings)
            for warning in online_warnings:
                log_callback(f"校验提示：{warning}")
            if used_online:
                mode = "online_llm"
                mode_label = "在线 LLM 增强版"
            else:
                mode = "offline_fallback"
                mode_label = "离线结构化汇编版（模型输出校验失败回退）"
                report_title = "案情简介与法律分析（离线结构化汇编版）"
                warnings.append("在线模型所有章节均未通过证据溯源校验，已整体回退离线结构化汇编版。")
        except Exception as exc:
            mode = "offline_fallback"
            mode_label = "离线结构化汇编版（在线调用失败回退）"
            report_title = "案情简介与法律分析（离线结构化汇编版）"
            warnings.append(f"在线大模型调用失败，已自动回退离线结构化汇编版：{exc}")
            log_callback(f"提示：{warnings[-1]}")
    elif allow_llm:
        guidance = (
            "未配置 LLM_API_KEY，已生成离线结构化汇编版；"
            "在项目根目录 .env 或环境变量中配置后重新运行菜单 [6]，可开启在线法理推演。"
        )
        warnings.append(guidance)
        log_callback(f"提示：{guidance}")
    else:
        warnings.append("已按 --offline 指令强制使用离线结构化汇编版。")

    final_valid, citation_count, used_ids, reason = validate_document_sections(sections, context)
    if not final_valid:
        mode = "offline_fallback"
        mode_label = "离线结构化汇编版（最终校验回退）"
        report_title = "案情简介与法律分析（离线结构化汇编版）"
        sections = offline_sections
        warnings.append(f"在线结果最终校验失败，已整体回退离线版本：{reason}")
        final_valid, citation_count, used_ids, reason = validate_document_sections(
            sections,
            context,
        )
        if not final_valid:
            raise MemoError(f"最终证据溯源校验失败：{reason}")

    generated_at = _generated_at_text()
    draft = MemoDraft(
        title=report_title,
        sections=sections,
        mode=mode,
        mode_label=mode_label,
        template_name=spec.name,
        generated_at=generated_at,
        citation_count=citation_count,
        used_event_ids=used_ids,
        warnings=warnings,
    )
    md_path, docx_path = _timestamped_output_paths(case_dir, spec.name)
    md_content = _render_markdown(draft, spec, context)
    _write_pair_atomically(
        md_path=md_path,
        md_content=md_content,
        docx_path=docx_path,
        draft=draft,
        spec=spec,
        context=context,
    )
    log_callback(
        f"法律文书已生成：{docx_path.name} 与 {md_path.name}；"
        f"模式={mode_label}；章节={len(sections)}；标准证据索引={citation_count}；"
        f"引用事件={len(used_ids)}。"
    )
    log_callback(f"Word 文档：{docx_path}")
    log_callback(f"Markdown 备份：{md_path}")
    return MemoGenerationResult(
        md_path=md_path,
        docx_path=docx_path,
        mode=mode,
        template_name=spec.name,
        citation_count=citation_count,
        section_count=len(sections),
        used_event_ids=used_ids,
        warnings=warnings,
    )
