"""文档文本提取与双引擎日期抓取。

第一层（本地离线，默认可用）：
- PDF：pymupdf 提取原生文本；有效字符过少的页面判定为扫描件，转图像后调用 RapidOCR。
- DOCX：python-docx 提取段落、表格、页眉页脚。
- JPG / JPEG / PNG：Pillow 读取后调用 RapidOCR。

第二层（可选大模型增强）：
- 仅将提取出的纯文本发送给 OpenAI 兼容接口，要求返回严格 JSON 数组。
- 未配置、断网、超时（15 秒）或解析失败时自动无感降级到本地规则，不抛异常、不影响主程序。
"""
from __future__ import annotations

import json
import logging
import re
import threading
import time
from datetime import date
from pathlib import Path
from typing import Any

import requests

from rules import (
    RULE_APPRAISAL_OBJECTION,
    RULE_BANK_FREEZE,
    RULE_CUSTOM,
    RULE_DIRECT_DEADLINE,
    RULE_FIRST_INSTANCE_JUDGMENT,
    RULE_MOVABLE_SEIZURE,
    RULE_REAL_ESTATE_SEIZURE,
    RULE_RULING_APPEAL,
    get_rule,
    load_rules,
)

logger = logging.getLogger(__name__)

SUPPORTED_EXTENSIONS = {".pdf", ".docx", ".jpg", ".jpeg", ".png"}
SUPPORTED_FILTER = "案件材料 (*.pdf *.docx *.jpg *.jpeg *.png);;PDF 文件 (*.pdf);;Word 文档 (*.docx);;图片 (*.jpg *.jpeg *.png)"

OCR_MIN_EFFECTIVE_CHARS = 30
MAX_PDF_PAGES = 300
MAX_OCR_PAGES = 60
OCR_RENDER_SCALE = 2.0
OCR_MIN_SCORE = 0.3
CONTEXT_RADIUS = 30
FULL_CONTEXT_RADIUS = 150  # 原文预览：日期前后各约 150 字，整体约 200–300 字
LLM_TIMEOUT_SECONDS = 15
LLM_MAX_TEXT_CHARS = 24000

LLM_SYSTEM_PROMPT = """你是严谨的中国法律案件期限助理。请从用户提供的案件材料纯文本中提取所有有法律意义的日期（包括送达日、上诉期届满日、开庭日、举证期限、查封/冻结到期日、评估异议期等）。
只返回一个严格的 JSON 数组，不要输出 Markdown 代码块、解释或任何多余文字。数组元素必须且只能包含以下字段：
- event_hint: 字符串，简洁的事件/期限名称（如“一审判决书送达”“上诉期届满”“开庭时间”“银行存款冻结到期”）
- date: 字符串，格式严格为 YYYY-MM-DD
- evidence_snippet: 字符串，支撑该日期的原文片段（尽量包含日期原文，不超过 120 字）
- suggested_rule_id: 字符串，从以下规则 ID 中选择最匹配的一项；不确定时填 "custom"
  first_instance_judgment_appeal（一审判决书送达→上诉期届满）
  ruling_appeal（裁定书送达→上诉期届满）
  bank_deposit_freeze（银行存款冻结→续冻）
  movable_seizure（动产查封/扣押→续封）
  real_estate_seizure（不动产/其他财产权查封→续封）
  appraisal_objection（评估报告送达→评估异议期）
  direct_deadline（开庭传票/执行通知/特定期限，直接使用该日期）
  custom（自定义日期）
- confidence: 0 到 1 之间的数字，表示把握程度
如果没有发现任何日期，返回 []。不要臆造材料中不存在的日期。所有期限推演均需人工确认。"""


class ExtractionError(RuntimeError):
    """文档读取或文本提取失败。"""


# ---------------------------------------------------------------------------
# 文本提取
# ---------------------------------------------------------------------------
_ocr_engine: Any = None
_ocr_lock = threading.Lock()


def _get_ocr_engine() -> Any:
    global _ocr_engine
    if _ocr_engine is not None:
        return _ocr_engine
    with _ocr_lock:
        if _ocr_engine is None:
            try:
                from rapidocr_onnxruntime import RapidOCR

                _ocr_engine = RapidOCR()
            except Exception as exc:  # noqa: BLE001
                raise ExtractionError(f"本地 OCR 引擎初始化失败：{exc}") from exc
    return _ocr_engine


def _effective_char_count(text: str) -> int:
    """统计有效字符数（中英文、数字），忽略空白与标点。"""
    return len(re.findall(r"[\u4e00-\u9fffA-Za-z0-9]", text or ""))


def clean_ocr_text(text: str) -> str:
    """清理 OCR 常见空格问题，如 '2 0 2 6 年12 月2 1日' -> '2026年12月21日'。"""
    if not text:
        return ""
    text = text.replace("\u3000", " ").replace("\xa0", " ")
    lines: list[str] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        # OCR 会把单个数字识别成独立字符，先合并相邻数字
        prev = None
        while prev != line:
            prev = line
            line = re.sub(r"(?<=\d)[ \t]+(?=\d)", "", line)
        line = re.sub(r"(?<=\d)[ \t]*([-/.])[ \t]*(?=\d)", r"\1", line)
        line = re.sub(r"[ \t]*(年|月|日|号|时|分|秒)[ \t]*", r"\1", line)
        line = re.sub(r"[ \t]+([，。；：、！？,.;:!?）)】])", r"\1", line)
        line = re.sub(r"([（(【])[ \t]+", r"\1", line)
        line = re.sub(r"[ \t]{2,}", " ", line).strip()
        if line:
            lines.append(line)
    return "\n".join(lines)


def _assemble_ocr_lines(result: Any) -> str:
    """把 OCR 文本框按纵坐标归并成视觉行，避免同一行日期被拆成多行。"""
    if not result:
        return ""
    entries: list[dict[str, Any]] = []
    for item in result:
        if not isinstance(item, (list, tuple)) or len(item) < 3:
            continue
        box, text, score = item[0], str(item[1]), item[2]
        try:
            confidence = float(score)
        except (TypeError, ValueError):
            confidence = 0.0
        if confidence < OCR_MIN_SCORE or not text.strip():
            continue
        try:
            ys = [float(point[1]) for point in box]
            xs = [float(point[0]) for point in box]
            cy = sum(ys) / len(ys)
            height = max(ys) - min(ys)
            x0 = min(xs)
        except Exception:  # noqa: BLE001
            cy, height, x0 = 0.0, 20.0, 0.0
        entries.append({"cy": cy, "height": height, "x0": x0, "text": text.strip()})
    if not entries:
        return ""
    entries.sort(key=lambda e: (e["cy"], e["x0"]))
    lines: list[list[dict[str, Any]]] = []
    for entry in entries:
        placed = False
        if lines:
            last = lines[-1]
            mean_cy = sum(e["cy"] for e in last) / len(last)
            mean_h = sum(max(e["height"], 10.0) for e in last) / len(last)
            if abs(entry["cy"] - mean_cy) <= max(12.0, mean_h * 0.65):
                last.append(entry)
                placed = True
        if not placed:
            lines.append([entry])
    assembled: list[str] = []
    for line in lines:
        line.sort(key=lambda e: e["x0"])
        assembled.append(" ".join(e["text"] for e in line))
    return "\n".join(assembled)


def _run_ocr(image: Any) -> str:
    engine = _get_ocr_engine()
    try:
        result, _elapse = engine(image)
    except Exception as exc:  # noqa: BLE001
        raise ExtractionError(f"OCR 识别失败：{exc}") from exc
    return clean_ocr_text(_assemble_ocr_lines(result))


def _extract_pdf(path: Path) -> dict[str, Any]:
    try:
        import pymupdf
    except Exception as exc:  # noqa: BLE001
        raise ExtractionError(f"PDF 解析组件不可用：{exc}") from exc

    try:
        doc = pymupdf.open(str(path))
    except Exception as exc:  # noqa: BLE001
        raise ExtractionError(f"无法打开 PDF：{exc}") from exc

    warnings: list[str] = []
    ocr_pages: list[int] = []
    page_texts: list[str] = []
    try:
        if getattr(doc, "needs_pass", False):
            if not doc.authenticate(""):
                raise ExtractionError("PDF 已加密，无法读取，请先解除密码保护")
        total = len(doc)
        limit = min(total, MAX_PDF_PAGES)
        if total > limit:
            warnings.append(f"PDF 共 {total} 页，仅解析前 {limit} 页")
        ocr_count = 0
        for index in range(limit):
            page = doc.load_page(index)
            native = page.get_text("text") or ""
            text = native
            if _effective_char_count(native) < OCR_MIN_EFFECTIVE_CHARS:
                if ocr_count >= MAX_OCR_PAGES:
                    warnings.append(f"扫描页超过 {MAX_OCR_PAGES} 页，后续页面已跳过 OCR")
                else:
                    try:
                        pix = page.get_pixmap(
                            matrix=pymupdf.Matrix(OCR_RENDER_SCALE, OCR_RENDER_SCALE),
                            alpha=False,
                        )
                        import numpy as np

                        image = np.frombuffer(pix.samples, dtype=np.uint8).reshape(
                            pix.height, pix.width, pix.n
                        )
                        if pix.n > 3:
                            image = image[:, :, :3]
                        ocr_text = _run_ocr(image)
                        ocr_count += 1
                        if _effective_char_count(ocr_text) > _effective_char_count(native):
                            text = ocr_text
                            ocr_pages.append(index + 1)
                    except Exception as exc:  # noqa: BLE001
                        logger.exception("PDF 第 %s 页 OCR 失败", index + 1)
                        warnings.append(f"第 {index + 1} 页扫描件 OCR 失败：{exc}")
            if text.strip():
                page_texts.append(text.strip())
    finally:
        doc.close()

    engine = "pymupdf" + ("+rapidocr" if ocr_pages else "")
    return {
        "text": "\n\n".join(page_texts),
        "engine": engine,
        "ocr_pages": ocr_pages,
        "warnings": warnings,
        "pages": total,
    }


def _extract_docx(path: Path) -> dict[str, Any]:
    try:
        from docx import Document
    except Exception as exc:  # noqa: BLE001
        raise ExtractionError(f"Word 解析组件不可用：{exc}") from exc
    try:
        document = Document(str(path))
    except Exception as exc:  # noqa: BLE001
        raise ExtractionError(f"无法打开 DOCX：{exc}") from exc

    parts: list[str] = []
    seen_header_footer: set[str] = set()

    def _add_paragraphs(paragraphs: Any, dedupe: bool = False) -> None:
        for paragraph in paragraphs:
            text = (paragraph.text or "").strip()
            if not text:
                continue
            if dedupe:
                if text in seen_header_footer:
                    continue
                seen_header_footer.add(text)
            parts.append(text)

    try:
        _add_paragraphs(document.paragraphs)
        for table in document.tables:
            for row in table.rows:
                cells: list[str] = []
                for cell in row.cells:
                    cell_text = " ".join(
                        p.text.strip() for p in cell.paragraphs if p.text and p.text.strip()
                    )
                    if cell_text:
                        cells.append(cell_text)
                if cells:
                    parts.append(" | ".join(cells))
        for section in document.sections:
            for container in (
                section.header,
                section.footer,
                section.first_page_header,
                section.first_page_footer,
            ):
                try:
                    _add_paragraphs(container.paragraphs, dedupe=True)
                    for table in container.tables:
                        for row in table.rows:
                            row_text = " | ".join(
                                c.text.strip() for c in row.cells if c.text and c.text.strip()
                            )
                            if row_text and row_text not in seen_header_footer:
                                seen_header_footer.add(row_text)
                                parts.append(row_text)
                except Exception:  # noqa: BLE001
                    continue
    except Exception as exc:  # noqa: BLE001
        raise ExtractionError(f"读取 DOCX 内容失败：{exc}") from exc

    return {
        "text": "\n".join(parts),
        "engine": "python-docx",
        "ocr_pages": [],
        "warnings": [],
        "pages": None,
    }


def _extract_image(path: Path) -> dict[str, Any]:
    try:
        from PIL import Image, ImageOps
        import numpy as np
    except Exception as exc:  # noqa: BLE001
        raise ExtractionError(f"图片解析组件不可用：{exc}") from exc
    try:
        with Image.open(path) as img:
            img = ImageOps.exif_transpose(img)
            if img.mode not in ("RGB", "L"):
                img = img.convert("RGB")
            max_side = max(img.size)
            if max_side > 3200:
                scale = 3200 / max_side
                img = img.resize((int(img.width * scale), int(img.height * scale)), Image.LANCZOS)
            array = np.array(img)
    except Exception as exc:  # noqa: BLE001
        raise ExtractionError(f"无法打开图片：{exc}") from exc
    text = _run_ocr(array)
    return {
        "text": text,
        "engine": "rapidocr",
        "ocr_pages": [1],
        "warnings": [],
        "pages": 1,
    }


def extract_text(path: str | Path) -> dict[str, Any]:
    """提取 PDF / DOCX / JPG / JPEG / PNG 的纯文本，不抛出未处理异常给调用方。"""
    source = Path(path).expanduser()
    if not source.exists() or not source.is_file():
        raise ExtractionError(f"文件不存在：{source}")
    suffix = source.suffix.lower()
    if suffix not in SUPPORTED_EXTENSIONS:
        raise ExtractionError("不支持的文件类型，仅支持 PDF、DOCX、JPG、JPEG、PNG")
    logger.info("开始提取文档文本: %s", source.name)
    if suffix == ".pdf":
        result = _extract_pdf(source)
    elif suffix == ".docx":
        result = _extract_docx(source)
    else:
        result = _extract_image(source)
    result.update({"file_name": source.name, "file_path": str(source.resolve())})
    if not result.get("text", "").strip():
        result.setdefault("warnings", []).append("未提取到有效文本，可能是空白文件或图片过于模糊")
    return result


# ---------------------------------------------------------------------------
# 本地日期抓取
# ---------------------------------------------------------------------------
_CN_DIGITS: dict[str, int] = {
    "〇": 0, "○": 0, "◯": 0, "零": 0, "O": 0, "Ｏ": 0, "0": 0,
    "一": 1, "壹": 1,
    "二": 2, "贰": 2, "貳": 2,
    "三": 3, "叁": 3, "參": 3,
    "四": 4, "肆": 4,
    "五": 5, "伍": 5,
    "六": 6, "陆": 6, "陸": 6,
    "七": 7, "柒": 7,
    "八": 8, "捌": 8,
    "九": 9, "玖": 9,
}
_CN_YEAR_CHARS = "〇○◯零OＯ一二三四五六七八九壹贰貳叁參肆伍陆陸柒捌玖"
_CN_MD_CHARS = _CN_YEAR_CHARS + "十拾廿卅"
_YEAR_TOKEN = rf"(?:\d{{4}}|[{_CN_YEAR_CHARS}]{{4}})"
_MD_TOKEN = rf"(?:\d{{1,2}}|[{_CN_MD_CHARS}]{{1,3}})"

_CN_DATE_RE = re.compile(
    rf"(?<![0-9〇○◯零OＯ一二三四五六七八九壹贰貳叁參肆伍陆陸柒捌玖])(?P<year>{_YEAR_TOKEN})\s*年\s*(?P<month>{_MD_TOKEN})\s*月\s*(?P<day>{_MD_TOKEN})\s*[日号]"
)
_NUM_DATE_RE = re.compile(
    r"(?<!\d)(?P<year>\d{4})\s*(?P<sep>[-/.])\s*(?P<month>\d{1,2})\s*(?P=sep)\s*(?P<day>\d{1,2})(?!\d)"
)


def _cn_to_int(token: str) -> int:
    token = token.strip()
    if not token:
        raise ValueError("empty numeral")
    if token.isdigit():
        return int(token)
    if any(ch in "十拾廿卅" for ch in token):
        total = 0
        current = 0
        for ch in token:
            if ch in _CN_DIGITS:
                current = _CN_DIGITS[ch]
            elif ch in ("十", "拾"):
                total += (current if current else 1) * 10
                current = 0
            elif ch == "廿":
                total += 20
                current = 0
            elif ch == "卅":
                total += 30
                current = 0
            else:
                raise ValueError(f"无法识别的中文数字: {token}")
        return total + current
    value = 0
    for ch in token:
        if ch not in _CN_DIGITS:
            raise ValueError(f"无法识别的中文数字: {token}")
        value = value * 10 + _CN_DIGITS[ch]
    return value


def _cn_year_to_int(token: str) -> int:
    if token.isdigit():
        return int(token)
    if len(token) != 4:
        raise ValueError("年份需为四位")
    value = 0
    for ch in token:
        if ch not in _CN_DIGITS:
            raise ValueError("无法识别的中文年份")
        value = value * 10 + _CN_DIGITS[ch]
    return value


def normalize_for_match(text: str) -> str:
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n").replace("\u3000", " ").replace("\xa0", " ")
    return re.sub(r"\s+", " ", text).strip()


def _match_to_date(match: re.Match[str]) -> date | None:
    try:
        year = _cn_year_to_int(match.group("year"))
        month = _cn_to_int(match.group("month"))
        day = _cn_to_int(match.group("day"))
        if not (1900 <= year <= 2100):
            return None
        return date(year, month, day)
    except Exception:  # noqa: BLE001
        return None


# (event_hint, rule_id, 关键词组（每组至少命中一个）, 置信度)；用于按“关键词离日期最近”打分
_SPECIFIC_EVENT_RULES: list[tuple[str, str, list[tuple[str, ...]], float]] = [
    ("银行存款冻结到期 / 续冻", RULE_BANK_FREEZE, [("冻结",)], 0.80),
    ("动产查封/扣押到期 / 续封", RULE_MOVABLE_SEIZURE, [("动产",), ("查封", "扣押")], 0.78),
    (
        "不动产/其他财产权查封到期 / 续封",
        RULE_REAL_ESTATE_SEIZURE,
        [("不动产", "房产", "房屋", "土地使用权"), ("查封", "续封")],
        0.78,
    ),
    ("评估异议期届满", RULE_APPRAISAL_OBJECTION, [("评估",), ("异议", "报告")], 0.80),
    ("开庭时间", RULE_DIRECT_DEADLINE, [("开庭", "传票", "庭审")], 0.84),
    ("执行通知期限", RULE_DIRECT_DEADLINE, [("执行通知",)], 0.80),
    ("举证期限届满", RULE_DIRECT_DEADLINE, [("举证",), ("期限", "届满")], 0.72),
    ("上诉期届满", RULE_FIRST_INSTANCE_JUDGMENT, [("判决",), ("上诉", "判决书")], 0.82),
    ("上诉期届满", RULE_RULING_APPEAL, [("裁定",), ("上诉", "裁定书")], 0.80),
]


def _nearest_distance(text: str, start: int, end: int, keywords: tuple[str, ...], radius: int) -> int | None:
    """返回关键词距离日期区间 [start, end) 的最近字符距离，未命中返回 None。"""
    search_start = max(0, start - radius)
    search_end = min(len(text), end + radius)
    best: int | None = None
    for keyword in keywords:
        pos = text.find(keyword, search_start, search_end)
        while pos != -1:
            next_pos = text.find(keyword, pos + 1, search_end)
            # “不动产”包含“动产”，不能把不动产误判为动产查封/扣押
            if keyword == "动产" and pos > 0 and text[pos - 1] == "不":
                pos = next_pos
                continue
            if pos < start:
                distance = start - pos
            elif pos >= end:
                distance = pos - end
            else:
                distance = 0
            if best is None or distance < best:
                best = distance
            pos = next_pos
    return best


def infer_event_hint_at(text: str, start: int, end: int, radius: int = 90) -> tuple[str, str, float]:
    """根据日期附近关键词与距离推断事件与建议规则（越近越优先）。"""
    candidates: list[tuple[int, int, str, str, float]] = []
    for priority, (hint, rule_id, groups, confidence) in enumerate(_SPECIFIC_EVENT_RULES):
        distances: list[int] = []
        matched = True
        for group in groups:
            distance = _nearest_distance(text, start, end, group, radius)
            if distance is None:
                matched = False
                break
            distances.append(distance)
        if matched:
            candidates.append((sum(distances), priority, hint, rule_id, confidence))
    if candidates:
        best = min(candidates, key=lambda item: (item[0], item[1]))
        if best[0] <= 130:  # 关键词都太远时视为弱相关，交给通用规则
            return best[2], best[3], best[4]

    window = text[max(0, start - radius):min(len(text), end + radius)]
    if "届满" in window or "截止" in window or "期限" in window:
        return "期限届满", RULE_DIRECT_DEADLINE, 0.65
    if "送达" in window:
        return "文书送达日期", RULE_CUSTOM, 0.60
    return "日期事项", RULE_CUSTOM, 0.50


def infer_event_hint(window: str) -> tuple[str, str, float]:
    """根据一段上下文关键词推断事件与建议规则（无位置信息时的简化入口）。"""
    w = window or ""
    if "冻结" in w:
        return "银行存款冻结到期 / 续冻", RULE_BANK_FREEZE, 0.80
    if "动产" in w and ("查封" in w or "扣押" in w):
        return "动产查封/扣押到期 / 续封", RULE_MOVABLE_SEIZURE, 0.78
    if ("不动产" in w or "房产" in w or "房屋" in w or "土地使用权" in w) and (
        "查封" in w or "续封" in w
    ):
        return "不动产/其他财产权查封到期 / 续封", RULE_REAL_ESTATE_SEIZURE, 0.78
    if "评估" in w and ("异议" in w or "报告" in w):
        return "评估异议期届满", RULE_APPRAISAL_OBJECTION, 0.80
    if "开庭" in w or "传票" in w or "庭审" in w:
        return "开庭时间", RULE_DIRECT_DEADLINE, 0.84
    if "执行通知" in w:
        return "执行通知期限", RULE_DIRECT_DEADLINE, 0.80
    if "举证" in w and ("期限" in w or "届满" in w):
        return "举证期限届满", RULE_DIRECT_DEADLINE, 0.72
    if ("判决" in w) and ("上诉" in w or "判决书" in w):
        return "上诉期届满", RULE_FIRST_INSTANCE_JUDGMENT, 0.82
    if ("裁定" in w) and ("上诉" in w or "裁定书" in w):
        return "上诉期届满", RULE_RULING_APPEAL, 0.80
    if "届满" in w or "截止" in w or "期限" in w:
        return "期限届满", RULE_DIRECT_DEADLINE, 0.65
    if "送达" in w:
        return "文书送达日期", RULE_CUSTOM, 0.60
    return "日期事项", RULE_CUSTOM, 0.50


def infer_case_name(text: str, file_name: str = "") -> str:
    """尽量从文本中推断案件名称，失败时退回文件名（去扩展名）。"""
    normalized = normalize_for_match(text)
    pattern = re.compile(
        r"(?:原告|申请人|上诉人|申请执行人)\s*([\u4e00-\u9fa5A-Za-z0-9·]{2,15}?)\s*(?:与|诉)\s*"
        r"(?:被告|被申请人|被上诉人|被执行人)\s*([\u4e00-\u9fa5A-Za-z0-9·]{2,15}?)(?=[，。；,;：:\s]|因|纠纷|一案|合同|借款|买卖|民间借贷|劳动)"
    )
    match = pattern.search(normalized)
    if match:
        plaintiff, defendant = match.group(1).strip(), match.group(2).strip()
        if plaintiff and defendant:
            return f"{plaintiff}诉{defendant}案"[:60]
    stem = Path(file_name).stem if file_name else ""
    stem = re.sub(r"\s+", " ", stem).strip()
    return stem[:60] if stem else "未命名案件"


def _make_full_context(
    text: str, start: int, end: int, radius: int = FULL_CONTEXT_RADIUS
) -> dict[str, str]:
    """截取日期所在扩展原文（前后各约 150 字），并尽量对齐到句读边界保证法律语境完整。"""
    n = len(text)
    start = max(0, min(start, n))
    end = max(start, min(end, n))
    raw = text[start:end]
    w_start = max(0, start - radius)
    w_end = min(n, end + radius)
    if w_start > 0:
        seg = text[w_start:start]
        last_break = max(seg.rfind(ch) for ch in "。！？；!?;\n")
        if 0 <= last_break < len(seg) - 1:
            w_start = w_start + last_break + 1
    if w_end < n:
        seg = text[end:w_end]
        last_break = max(seg.rfind(ch) for ch in "。！？；!?;\n")
        if last_break >= 0:
            w_end = end + last_break + 1
    before_raw = text[w_start:start].strip()
    after_raw = text[end:w_end].strip()
    prefix = ("…" if w_start > 0 else "") + before_raw
    suffix = after_raw + ("…" if w_end < n else "")
    return {
        "full_prefix": prefix,
        "full_suffix": suffix,
        "full_context": f"{prefix}{raw}{suffix}",
    }


def _make_snippet(text: str, start: int, end: int) -> dict[str, str]:
    before_raw = text[max(0, start - CONTEXT_RADIUS):start].strip()
    after_raw = text[end:min(len(text), end + CONTEXT_RADIUS)].strip()
    prefix = ("…" if start > 0 else "") + before_raw
    suffix = after_raw + ("…" if end < len(text) else "")
    raw = text[start:end]
    result = {
        "prefix": prefix,
        "suffix": suffix,
        "snippet": f"{prefix}{raw}{suffix}",
        "context_before": before_raw,
        "context_after": after_raw,
    }
    result.update(_make_full_context(text, start, end))
    return result


def _find_date_span(text: str, item: dict[str, Any]) -> tuple[int, int] | None:
    """在规范化全文中定位条目对应日期的位置（用于补充 / 修正扩展原文）。"""
    candidates: list[str] = []
    raw = str(item.get("raw") or "").strip()
    if raw:
        candidates.append(raw)
    iso = str(item.get("date") or "").strip()[:10]
    if iso:
        try:
            d = date.fromisoformat(iso)
            candidates.extend(
                [
                    f"{d.year}年{d.month}月{d.day}日",
                    f"{d.year}年{d.month:02d}月{d.day:02d}日",
                    f"{d.year}/{d.month}/{d.day}",
                    f"{d.year}.{d.month}.{d.day}",
                    iso,
                ]
            )
        except Exception:  # noqa: BLE001
            pass
    for candidate in candidates:
        if len(candidate) < 4:
            continue
        pos = text.find(candidate)
        if pos >= 0:
            return pos, pos + len(candidate)
    return None


def _attach_full_context(item: dict[str, Any], normalized_text: str) -> None:
    """为大模型条目补充扩展原文；找不到位置时退回证据片段本身。"""
    span = _find_date_span(normalized_text, item)
    if span is not None:
        item.update(_make_full_context(normalized_text, span[0], span[1]))
        return
    if not item.get("full_context"):
        prefix = str(item.get("prefix") or "")
        suffix = str(item.get("suffix") or "")
        raw = str(item.get("raw") or item.get("date") or "")
        item.update(
            {
                "full_prefix": prefix,
                "full_suffix": suffix,
                "full_context": f"{prefix}{raw}{suffix}",
            }
        )


def extract_dates(text: str, rules: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """用本地正则与启发式规则提取所有有效日期，并附带前后约 30 字原文上下文。"""
    normalized = normalize_for_match(text)
    if not normalized:
        return []
    rule_list = rules if rules is not None else load_rules()
    rule_names = {rule["id"]: rule["name"] for rule in rule_list}

    raw_matches: list[tuple[int, int, re.Match[str]]] = []
    for regex in (_CN_DATE_RE, _NUM_DATE_RE):
        for match in regex.finditer(normalized):
            raw_matches.append((match.start(), match.end(), match))
    raw_matches.sort(key=lambda item: (item[0], -(item[1] - item[0])))

    items: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    last_end = -1
    for start, end, match in raw_matches:
        if start < last_end:
            continue  # 跳过重叠匹配
        parsed = _match_to_date(match)
        if parsed is None:
            continue
        raw = match.group(0)
        # 根据关键词与日期的实际距离打分，优先采用离日期最近的事件关键词
        hint, rule_id, confidence = infer_event_hint_at(normalized, start, end)
        if rule_id not in rule_names:
            rule_id = RULE_CUSTOM
        parts = _make_snippet(normalized, start, end)
        key = (parsed.strftime("%Y-%m-%d"), parts["snippet"])
        if key in seen:
            last_end = end
            continue
        seen.add(key)
        items.append(
            {
                "date": parsed.strftime("%Y-%m-%d"),
                "raw": raw,
                "snippet": parts["snippet"],
                "prefix": parts["prefix"],
                "suffix": parts["suffix"],
                "context_before": parts["context_before"],
                "context_after": parts["context_after"],
                "full_context": parts["full_context"],
                "full_prefix": parts["full_prefix"],
                "full_suffix": parts["full_suffix"],
                "event_hint": hint,
                "suggested_rule_id": rule_id,
                "suggested_rule_name": rule_names.get(rule_id, "自定义日期"),
                "confidence": confidence,
                "source": "local",
            }
        )
        last_end = end
    return items


# ---------------------------------------------------------------------------
# 可选大模型 API 增强
# ---------------------------------------------------------------------------
def _llm_config_problem(config: dict[str, Any] | None) -> str | None:
    if not config:
        return "未提供配置"
    if not config.get("llm_enabled"):
        return "未启用大模型增强"
    if not str(config.get("llm_base_url") or "").strip():
        return "未填写 Base URL"
    if not str(config.get("llm_api_key") or "").strip():
        return "未填写 API Key"
    if not str(config.get("llm_model") or "").strip():
        return "未填写 Model"
    return None


def _chat_completions_url(base_url: str) -> str:
    base = base_url.strip().rstrip("/")
    if base.endswith("/chat/completions"):
        return base
    return base + "/chat/completions"


def _friendly_http_error(exc: Exception) -> str:
    if isinstance(exc, requests.exceptions.Timeout):
        return f"请求超时（{LLM_TIMEOUT_SECONDS} 秒）"
    if isinstance(exc, requests.exceptions.ConnectionError):
        return "无法连接服务器，请检查网络或 Base URL"
    if isinstance(exc, requests.exceptions.MissingSchema) or isinstance(
        exc, requests.exceptions.InvalidURL
    ):
        return "Base URL 格式不正确"
    return f"网络请求失败：{type(exc).__name__}"


def _extract_message_content(data: Any) -> str:
    try:
        content = data["choices"][0]["message"]["content"]
    except Exception as exc:  # noqa: BLE001
        raise ValueError("响应结构不符合 OpenAI 兼容格式") from exc
    if isinstance(content, list):
        content = "".join(
            str(part.get("text", "")) if isinstance(part, dict) else str(part) for part in content
        )
    if not isinstance(content, str):
        raise ValueError("模型返回内容为空")
    return content


def _request_llm(
    config: dict[str, Any],
    messages: list[dict[str, str]],
    *,
    max_tokens: int | None = None,
    temperature: float = 0.0,
) -> tuple[str | None, str | None]:
    """发起 OpenAI 兼容 chat/completions 请求，返回 (content, error)。不抛异常。"""
    problem = _llm_config_problem(config)
    if problem:
        return None, problem
    url = _chat_completions_url(str(config.get("llm_base_url", "")))
    payload: dict[str, Any] = {
        "model": str(config.get("llm_model", "")).strip(),
        "messages": messages,
        "temperature": temperature,
        "stream": False,
    }
    if max_tokens is not None:
        payload["max_tokens"] = max_tokens
    headers = {
        "Authorization": f"Bearer {str(config.get('llm_api_key', '')).strip()}",
        "Content-Type": "application/json",
    }
    try:
        response = requests.post(
            url, headers=headers, json=payload, timeout=LLM_TIMEOUT_SECONDS
        )
    except Exception as exc:  # noqa: BLE001
        return None, _friendly_http_error(exc)
    if response.status_code in (401, 403):
        return None, "认证失败，请检查 API Key"
    if response.status_code == 404:
        return None, "接口地址或模型不存在（HTTP 404）"
    if response.status_code == 429:
        return None, "请求过于频繁或额度不足（HTTP 429）"
    if response.status_code >= 400:
        return None, f"接口返回错误（HTTP {response.status_code}）"
    try:
        data = response.json()
        return _extract_message_content(data), None
    except Exception as exc:  # noqa: BLE001
        return None, f"响应解析失败：{exc}"


def test_connection(config: dict[str, Any]) -> tuple[bool, str]:
    """设置页「测试连接」：发送极小请求验证 Base URL、API Key 与 Model。"""
    started = time.monotonic()
    content, error = _request_llm(
        config,
        [{"role": "user", "content": "请只回复：OK"}],
        max_tokens=8,
    )
    if error:
        return False, f"连接失败：{error}"
    elapsed = time.monotonic() - started
    model = str(config.get("llm_model", "")).strip()
    snippet = (content or "").strip().replace("\n", " ")[:20]
    return True, f"连接成功（{elapsed:.1f}s，模型：{model}，返回：{snippet or 'OK'}）"


def _parse_llm_json(content: str) -> list[dict[str, Any]]:
    text = (content or "").strip()
    text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\s*```$", "", text)
    start = text.find("[")
    end = text.rfind("]")
    if start < 0 or end < start:
        raise ValueError("模型未返回 JSON 数组")
    data = json.loads(text[start:end + 1])
    if not isinstance(data, list):
        raise ValueError("模型返回的不是 JSON 数组")
    return data


def _snippet_from_evidence(date_iso: str, evidence: str) -> dict[str, str]:
    evidence = normalize_for_match(evidence)
    if not evidence:
        return {
            "prefix": "…",
            "suffix": "…",
            "snippet": date_iso,
            "raw": date_iso,
            "full_prefix": "…",
            "full_suffix": "…",
            "full_context": f"…{date_iso}…",
        }
    candidates = [date_iso]
    try:
        d = date.fromisoformat(date_iso)
        candidates.extend(
            [
                f"{d.year}年{d.month}月{d.day}日",
                f"{d.year}年{d.month:02d}月{d.day:02d}日",
                f"{d.year}/{d.month}/{d.day}",
                f"{d.year}.{d.month}.{d.day}",
            ]
        )
    except Exception:  # noqa: BLE001
        pass
    for raw in candidates:
        pos = evidence.find(raw)
        if pos >= 0:
            start, end = pos, pos + len(raw)
            parts = _make_snippet(evidence, start, end)
            parts["raw"] = raw
            return parts
    # 证据中未直接出现标准日期写法时，在片段末尾标注日期，仍可高亮
    clipped = evidence[:120]
    prefix = clipped + " ｜ 日期："
    return {
        "prefix": prefix,
        "suffix": "",
        "snippet": prefix + date_iso,
        "raw": date_iso,
        "full_prefix": prefix,
        "full_suffix": "",
        "full_context": prefix + date_iso,
    }


def _normalize_llm_items(raw_items: list[Any], rules: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rule_names = {rule["id"]: rule["name"] for rule in rules}
    items: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()
    for raw in raw_items:
        if not isinstance(raw, dict):
            continue
        date_value = str(raw.get("date", "")).strip()
        try:
            parsed = date.fromisoformat(date_value[:10])
        except Exception:  # noqa: BLE001
            # 尝试常见中文/斜杠格式兜底
            alt = extract_dates(date_value, rules=rules)
            if not alt:
                continue
            parsed = date.fromisoformat(alt[0]["date"])
        iso = parsed.strftime("%Y-%m-%d")
        hint = str(raw.get("event_hint") or "日期事项").strip()[:80] or "日期事项"
        evidence = str(raw.get("evidence_snippet") or "").strip()[:300]
        rule_id = str(raw.get("suggested_rule_id") or RULE_CUSTOM).strip()
        if rule_id not in rule_names:
            rule_id = RULE_CUSTOM
        try:
            confidence = float(raw.get("confidence", 0.6))
        except (TypeError, ValueError):
            confidence = 0.6
        confidence = max(0.0, min(1.0, confidence))
        parts = _snippet_from_evidence(iso, evidence)
        key = (iso, hint, parts["snippet"])
        if key in seen:
            continue
        seen.add(key)
        items.append(
            {
                "date": iso,
                "raw": parts["raw"],
                "snippet": parts["snippet"],
                "prefix": parts["prefix"],
                "suffix": parts["suffix"],
                "context_before": parts["prefix"],
                "context_after": parts["suffix"],
                "full_context": parts.get("full_context", parts["snippet"]),
                "full_prefix": parts.get("full_prefix", parts["prefix"]),
                "full_suffix": parts.get("full_suffix", parts["suffix"]),
                "event_hint": hint,
                "suggested_rule_id": rule_id,
                "suggested_rule_name": rule_names.get(rule_id, "自定义日期"),
                "confidence": confidence,
                "source": "llm",
            }
        )
    return items


def enhance_with_llm(
    text: str,
    config: dict[str, Any] | None,
    rules: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """调用大模型增强日期提取。任何失败都返回 ok=False 并附降级原因，绝不抛异常。"""
    result: dict[str, Any] = {"ok": False, "items": [], "error": ""}
    problem = _llm_config_problem(config)
    if problem:
        result["error"] = problem
        return result
    normalized = normalize_for_match(text)
    if not normalized:
        result["error"] = "文本为空"
        return result
    rule_list = rules if rules is not None else load_rules()
    excerpt = normalized[:LLM_MAX_TEXT_CHARS]
    user_prompt = f"请从以下案件材料文本中提取日期，并只返回 JSON 数组：\n\n{excerpt}"
    content, error = _request_llm(
        config,
        [
            {"role": "system", "content": LLM_SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ],
    )
    if error:
        result["error"] = error
        logger.warning("大模型提取失败，自动降级本地规则：%s", error)
        return result
    try:
        raw_items = _parse_llm_json(content or "")
        items = _normalize_llm_items(raw_items, rule_list)
        for item in items:
            _attach_full_context(item, normalized)
    except Exception as exc:  # noqa: BLE001
        result["error"] = f"大模型返回内容解析失败：{exc}"
        logger.warning("大模型返回内容解析失败，自动降级本地规则：%s", exc)
        return result
    result.update({"ok": True, "items": items, "error": ""})
    return result


# ---------------------------------------------------------------------------
# 统一入口
# ---------------------------------------------------------------------------
def analyze_document(
    path: str | Path,
    config: dict[str, Any] | None = None,
    rules: list[dict[str, Any]] | None = None,
    use_llm: bool = True,
) -> dict[str, Any]:
    """提取文档文本并抓取日期；大模型不可用时无感降级。返回可直接交给 UI 的字典。"""
    text_info = extract_text(path)
    text = text_info.get("text", "")
    rule_list = rules if rules is not None else load_rules()
    local_items = extract_dates(text, rules=rule_list)
    fallback_reason = ""
    llm_used = False
    items = list(local_items)

    if use_llm and config and config.get("llm_enabled"):
        llm_result = enhance_with_llm(text, config, rules=rule_list)
        if llm_result.get("ok") and llm_result.get("items"):
            llm_items = llm_result["items"]
            llm_dates = {item["date"] for item in llm_items}
            merged = list(llm_items) + [item for item in local_items if item["date"] not in llm_dates]
            items = merged
            llm_used = True
        else:
            fallback_reason = str(llm_result.get("error") or "大模型未返回有效日期")
            if llm_result.get("ok") and not llm_result.get("items"):
                fallback_reason = "大模型未返回日期"
    elif use_llm and config and not config.get("llm_enabled"):
        fallback_reason = "未启用大模型增强"

    if llm_used:
        message = "已使用大模型增强提取"
    elif items:
        message = "已使用本地规则提取"
    else:
        message = "已使用本地规则提取，未识别到日期，可手动填写或使用「手动新建」"

    return {
        **text_info,
        "items": items,
        "local_items": local_items,
        "llm_used": llm_used,
        "message": message,
        "fallback_reason": fallback_reason,
        "suggested_case_name": infer_case_name(text, text_info.get("file_name", "")),
    }
