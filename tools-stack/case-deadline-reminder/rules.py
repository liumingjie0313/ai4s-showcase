"""内置轻量法定期限规则库（JSON 持久化，支持增删改）。

重要：所有根据规则推演出的截止日均仅为“建议值，需人工确认”，不构成法律意见。
"""
from __future__ import annotations

import calendar
import copy
import json
import logging
import os
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from config import rules_path

RULE_NOTE = "建议值，需人工确认"

# 稳定的规则 ID，供 extractor / db / UI 共享
RULE_FIRST_INSTANCE_JUDGMENT = "first_instance_judgment_appeal"
RULE_RULING_APPEAL = "ruling_appeal"
RULE_BANK_FREEZE = "bank_deposit_freeze"
RULE_MOVABLE_SEIZURE = "movable_seizure"
RULE_REAL_ESTATE_SEIZURE = "real_estate_seizure"
RULE_APPRAISAL_OBJECTION = "appraisal_objection"
RULE_DIRECT_DEADLINE = "direct_deadline"
RULE_CUSTOM = "custom"

UNIT_LABELS = {"days": "天", "months": "个月", "years": "年"}

BUILTIN_RULES: list[dict[str, Any]] = [
    {
        "id": RULE_FIRST_INSTANCE_JUDGMENT,
        "name": "一审判决书送达 → 上诉期届满",
        "description": "民事一审判决书送达之日起 15 日上诉期；涉外案件可选 30 日。",
        "offset_value": 15,
        "offset_unit": "days",
        "foreign_optional": True,
        "foreign_offset_value": 30,
        "foreign_offset_unit": "days",
        "default_remind_days": [7, 3, 1, 0],
        "is_custom": False,
        "builtin": True,
    },
    {
        "id": RULE_RULING_APPEAL,
        "name": "裁定书送达（可上诉类） → 上诉期届满",
        "description": "可上诉裁定书送达之日起 10 日上诉期；涉外案件可选 30 日。",
        "offset_value": 10,
        "offset_unit": "days",
        "foreign_optional": True,
        "foreign_offset_value": 30,
        "foreign_offset_unit": "days",
        "default_remind_days": [5, 2, 1, 0],
        "is_custom": False,
        "builtin": True,
    },
    {
        "id": RULE_BANK_FREEZE,
        "name": "银行存款冻结 → 续冻提醒",
        "description": "银行存款冻结期限届满前续冻，基准日 + 1 年。",
        "offset_value": 1,
        "offset_unit": "years",
        "foreign_optional": False,
        "foreign_offset_value": 30,
        "foreign_offset_unit": "days",
        "default_remind_days": [30, 15, 7, 3],
        "is_custom": False,
        "builtin": True,
    },
    {
        "id": RULE_MOVABLE_SEIZURE,
        "name": "动产查封/扣押 → 续封提醒",
        "description": "动产查封、扣押期限届满前续封，基准日 + 2 年。",
        "offset_value": 2,
        "offset_unit": "years",
        "foreign_optional": False,
        "foreign_offset_value": 30,
        "foreign_offset_unit": "days",
        "default_remind_days": [30, 15, 7],
        "is_custom": False,
        "builtin": True,
    },
    {
        "id": RULE_REAL_ESTATE_SEIZURE,
        "name": "不动产/其他财产权查封 → 续封提醒",
        "description": "不动产、其他财产权查封期限届满前续封，基准日 + 3 年。",
        "offset_value": 3,
        "offset_unit": "years",
        "foreign_optional": False,
        "foreign_offset_value": 30,
        "foreign_offset_unit": "days",
        "default_remind_days": [30, 15, 7],
        "is_custom": False,
        "builtin": True,
    },
    {
        "id": RULE_APPRAISAL_OBJECTION,
        "name": "评估报告送达 → 评估异议期届满",
        "description": "收到评估报告之日起 5 日异议期。",
        "offset_value": 5,
        "offset_unit": "days",
        "foreign_optional": False,
        "foreign_offset_value": 30,
        "foreign_offset_unit": "days",
        "default_remind_days": [3, 1, 0],
        "is_custom": False,
        "builtin": True,
    },
    {
        "id": RULE_DIRECT_DEADLINE,
        "name": "开庭传票/执行通知/特定期限 → 直接使用抓取日期",
        "description": "开庭、执行通知或材料中已明确的特定期限，直接以该日期为准。",
        "offset_value": 0,
        "offset_unit": "days",
        "foreign_optional": False,
        "foreign_offset_value": 30,
        "foreign_offset_unit": "days",
        "default_remind_days": [7, 3, 1, 0],
        "is_custom": False,
        "builtin": True,
    },
    {
        "id": RULE_CUSTOM,
        "name": "自定义日期",
        "description": "不自动推演期限，由用户自选目标日期、提前提醒天数与自定义提醒时间点。",
        "offset_value": 0,
        "offset_unit": "days",
        "foreign_optional": False,
        "foreign_offset_value": 30,
        "foreign_offset_unit": "days",
        "default_remind_days": [],
        "is_custom": True,
        "builtin": True,
    },
]


class RuleError(ValueError):
    """规则校验或操作错误。"""


# ---------------------------------------------------------------------------
# 日期工具
# ---------------------------------------------------------------------------
def parse_iso_date(value: str | date | datetime) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    try:
        return datetime.strptime(text[:10], "%Y-%m-%d").date()
    except ValueError as exc:
        raise ValueError(f"无效日期: {value!r}") from exc


def format_date_cn(value: str | date | datetime) -> str:
    d = parse_iso_date(value)
    return f"{d.year}年{d.month}月{d.day}日"


def add_months(d: date, months: int) -> date:
    total = d.year * 12 + (d.month - 1) + months
    year, month0 = divmod(total, 12)
    month = month0 + 1
    day = min(d.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def add_offset(d: date, value: int, unit: str) -> date:
    if value < 0:
        raise RuleError("期限数值不能为负数")
    if unit == "days":
        return d + timedelta(days=value)
    if unit == "months":
        return add_months(d, value)
    if unit == "years":
        year = d.year + value
        day = min(d.day, calendar.monthrange(year, d.month)[1])
        return date(year, d.month, day)
    raise RuleError(f"不支持的期限单位: {unit}")


# ---------------------------------------------------------------------------
# 法定节假日 / 调休辅助（轻量内置，2025–2027）
# 数据来源：国务院办公厅关于 2025 / 2026 / 2027 年部分节假日安排的通知。
# 仅用于「届满日落在休息日时提示是否顺延」的纯建议，绝不自动改写任何截止日；
# 缺失年份（如 2028 及以后）自动退化为仅按周末判断，并在提示中注明。
# ---------------------------------------------------------------------------
_WEEKDAY_CN = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]

_HOLIDAY_RANGES: dict[int, list[tuple[str, str, str]]] = {
    2025: [
        ("2025-01-01", "2025-01-01", "元旦"),
        ("2025-01-28", "2025-02-04", "春节"),
        ("2025-04-04", "2025-04-06", "清明节"),
        ("2025-05-01", "2025-05-05", "劳动节"),
        ("2025-05-31", "2025-06-02", "端午节"),
        ("2025-10-01", "2025-10-08", "国庆节、中秋节"),
    ],
    2026: [
        ("2026-01-01", "2026-01-03", "元旦"),
        ("2026-02-15", "2026-02-23", "春节"),
        ("2026-04-04", "2026-04-06", "清明节"),
        ("2026-05-01", "2026-05-05", "劳动节"),
        ("2026-06-19", "2026-06-21", "端午节"),
        ("2026-09-25", "2026-09-27", "中秋节"),
        ("2026-10-01", "2026-10-07", "国庆节"),
    ],
    2027: [
        ("2027-01-01", "2027-01-03", "元旦"),
        ("2027-02-05", "2027-02-13", "春节"),
        ("2027-04-03", "2027-04-05", "清明节"),
        ("2027-05-01", "2027-05-05", "劳动节"),
        ("2027-06-09", "2027-06-09", "端午节"),
        ("2027-09-15", "2027-09-15", "中秋节"),
        ("2027-10-01", "2027-10-07", "国庆节"),
    ],
}

# 周末调休上班日（属于工作日，不顺延）
_ADJUSTED_WORKDAYS: dict[int, dict[str, str]] = {
    2025: {
        "2025-01-26": "春节调休上班",
        "2025-02-08": "春节调休上班",
        "2025-04-27": "劳动节调休上班",
        "2025-09-28": "国庆节调休上班",
        "2025-10-11": "国庆节调休上班",
    },
    2026: {
        "2026-01-04": "元旦调休上班",
        "2026-02-14": "春节调休上班",
        "2026-02-28": "春节调休上班",
        "2026-05-09": "劳动节调休上班",
        "2026-09-20": "国庆节调休上班",
        "2026-10-10": "国庆节调休上班",
    },
    2027: {
        "2027-01-31": "春节调休上班",
        "2027-02-14": "春节调休上班",
        "2027-05-08": "劳动节调休上班",
        "2027-09-26": "国庆节调休上班",
        "2027-10-09": "国庆节调休上班",
    },
}


def _expand_holiday_plan() -> dict[date, str]:
    expanded: dict[date, str] = {}
    for ranges in _HOLIDAY_RANGES.values():
        for start_text, end_text, name in ranges:
            cur = parse_iso_date(start_text)
            end = parse_iso_date(end_text)
            while cur <= end:
                expanded[cur] = name
                cur += timedelta(days=1)
    return expanded


_HOLIDAY_DATES: dict[date, str] = _expand_holiday_plan()
_ADJUSTED_WORKDAY_DATES: dict[date, str] = {
    parse_iso_date(key): value
    for days in _ADJUSTED_WORKDAYS.values()
    for key, value in days.items()
}

HOLIDAY_DATA_YEARS: tuple[int, ...] = tuple(sorted(_HOLIDAY_RANGES))


def has_holiday_data(year: int) -> bool:
    """是否内置了该年度的法定节假日 / 调休安排。"""
    try:
        return int(year) in _HOLIDAY_RANGES
    except (TypeError, ValueError):
        return False


def holiday_name(value: str | date | datetime) -> str | None:
    """返回法定休假日名称（如「春节」）；非休假日返回 None。调休上班日不算休假日。"""
    return _HOLIDAY_DATES.get(parse_iso_date(value))


def is_adjusted_workday(value: str | date | datetime) -> bool:
    """是否为周末调休上班日。"""
    return parse_iso_date(value) in _ADJUSTED_WORKDAY_DATES


def is_rest_day(value: str | date | datetime) -> bool:
    """是否为休息日（周末或法定休假日；调休上班日视为工作日）。"""
    d = parse_iso_date(value)
    if d in _ADJUSTED_WORKDAY_DATES:
        return False
    if d in _HOLIDAY_DATES:
        return True
    return d.weekday() >= 5


def is_working_day(value: str | date | datetime) -> bool:
    return not is_rest_day(value)


def rest_day_reason(value: str | date | datetime) -> str | None:
    """休息日原因：周六 / 周日 / 法定休假日（名称）；工作日返回 None。"""
    d = parse_iso_date(value)
    if d in _ADJUSTED_WORKDAY_DATES:
        return None
    name = _HOLIDAY_DATES.get(d)
    if name:
        return f"法定休假日（{name}）"
    if d.weekday() >= 5:
        return _WEEKDAY_CN[d.weekday()]
    return None


def next_working_day(value: str | date | datetime) -> date:
    """返回晚于给定日期的下一个工作日（自动跳过周末与法定休假日，识别调休上班日）。"""
    step = parse_iso_date(value)
    for _ in range(60):
        step = step + timedelta(days=1)
        if is_working_day(step):
            return step
    return step


def postpone_suggestion(value: str | date | datetime) -> dict[str, Any] | None:
    """届满日落在周末/法定休假日时返回顺延建议（纯建议，不自动改写截止日）。

    - 工作日（含调休上班日）返回 ``None``；
    - 休息日返回含 ``hint``（界面提示文案）、``suggested``（建议顺延到的下一个工作日）等字段；
    - 缺失年份的节假日数据时仅按周末判断，并在 ``hint`` 中注明。
    """
    d = parse_iso_date(value)
    reason = rest_day_reason(d)
    if reason is None:
        return None
    suggested = next_working_day(d)
    known = has_holiday_data(d.year) and has_holiday_data(suggested.year)
    reason_text = reason if reason in ("周六", "周日") else "法定休假日"
    weekday_label = _WEEKDAY_CN[suggested.weekday()]
    hint = (
        f"提示：原届满日为{reason_text}，建议顺延至 {suggested.isoformat()}（{weekday_label}），"
        "请人工确认"
    )
    if not known:
        hint += "（该年度节假日数据未内置，仅按周末判断）"
    return {
        "due_date": d.isoformat(),
        "suggested": suggested,
        "suggested_iso": suggested.isoformat(),
        "suggested_weekday": weekday_label,
        "reason": reason,
        "weekday": _WEEKDAY_CN[d.weekday()],
        "hint": hint,
        "year_known": known,
    }


# ---------------------------------------------------------------------------
# 规则校验与持久化
# ---------------------------------------------------------------------------
def default_rules() -> list[dict[str, Any]]:
    return copy.deepcopy(BUILTIN_RULES)


def _normalize_int(value: Any, field: str, minimum: int = 0, maximum: int = 36500) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError) as exc:
        raise RuleError(f"{field} 必须是整数") from exc
    if number < minimum or number > maximum:
        raise RuleError(f"{field} 超出允许范围（{minimum}–{maximum}）")
    return number


def normalize_rule(rule: dict[str, Any], *, allow_generated_id: bool = False) -> dict[str, Any]:
    if not isinstance(rule, dict):
        raise RuleError("规则数据格式错误")
    name = str(rule.get("name", "")).strip()
    if not name:
        raise RuleError("规则名称不能为空")
    if len(name) > 80:
        raise RuleError("规则名称不能超过 80 个字符")
    rule_id = str(rule.get("id", "")).strip()
    if not rule_id:
        if not allow_generated_id:
            raise RuleError("规则 ID 不能为空")
        rule_id = f"rule_{uuid.uuid4().hex[:8]}"
    if not all(ch.isalnum() or ch in "_-" for ch in rule_id):
        raise RuleError("规则 ID 只能包含字母、数字、下划线和连字符")

    is_custom = bool(rule.get("is_custom", False)) or rule_id == RULE_CUSTOM
    offset_value = _normalize_int(rule.get("offset_value", 0), "期限数值", 0, 1000)
    offset_unit = str(rule.get("offset_unit", "days"))
    if offset_unit not in UNIT_LABELS:
        raise RuleError("期限单位只能是 天/月/年")
    foreign_optional = bool(rule.get("foreign_optional", False)) and not is_custom
    foreign_value = _normalize_int(rule.get("foreign_offset_value", 30), "涉外期限数值", 1, 1000)
    foreign_unit = str(rule.get("foreign_offset_unit", "days"))
    if foreign_unit not in UNIT_LABELS:
        raise RuleError("涉外期限单位只能是 天/月/年")

    days_raw = rule.get("default_remind_days", []) or []
    if not isinstance(days_raw, (list, tuple, set)):
        raise RuleError("默认提醒天数格式错误")
    remind_days: list[int] = []
    for item in days_raw:
        day = _normalize_int(item, "提前提醒天数", 0, 3650)
        if day not in remind_days:
            remind_days.append(day)
    remind_days.sort(reverse=True)

    if is_custom:
        rule_id = RULE_CUSTOM
        name = "自定义日期"
        offset_value = 0
        offset_unit = "days"
        foreign_optional = False
        remind_days = []

    return {
        "id": rule_id,
        "name": name,
        "description": str(rule.get("description", "")).strip(),
        "offset_value": offset_value,
        "offset_unit": offset_unit,
        "foreign_optional": foreign_optional,
        "foreign_offset_value": foreign_value,
        "foreign_offset_unit": foreign_unit,
        "default_remind_days": remind_days,
        "is_custom": is_custom,
        "builtin": bool(rule.get("builtin", False)),
    }


def _validate_rule_list(rules: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not isinstance(rules, list):
        raise RuleError("规则库格式错误")
    normalized: list[dict[str, Any]] = []
    seen: set[str] = set()
    has_custom = False
    for raw in rules:
        rule = normalize_rule(raw)
        if rule["id"] in seen:
            raise RuleError(f"规则 ID 重复: {rule['id']}")
        seen.add(rule["id"])
        if rule["id"] == RULE_CUSTOM:
            has_custom = True
        normalized.append(rule)
    if not has_custom:
        normalized.append(normalize_rule(default_rules()[-1]))
    return normalized


def _write_rules(rules: list[dict[str, Any]], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(rules, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def load_rules(path: str | Path | None = None) -> list[dict[str, Any]]:
    """加载规则库；首次运行时自动写入内置规则，损坏时备份并恢复默认。"""
    target = Path(path) if path else rules_path()
    log = logging.getLogger(__name__)
    if not target.exists():
        rules = default_rules()
        try:
            _write_rules(rules, target)
        except Exception:  # noqa: BLE001
            log.exception("写入默认规则库失败: %s", target)
        return rules
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
        return _validate_rule_list(raw)
    except Exception:  # noqa: BLE001
        log.exception("规则库读取失败，已恢复默认规则: %s", target)
        try:
            backup = target.with_suffix(".json.corrupt")
            target.replace(backup)
        except Exception:  # noqa: BLE001
            pass
        rules = default_rules()
        try:
            _write_rules(rules, target)
        except Exception:  # noqa: BLE001
            log.exception("写入默认规则库失败: %s", target)
        return rules


def save_rules(rules: list[dict[str, Any]], path: str | Path | None = None) -> list[dict[str, Any]]:
    normalized = _validate_rule_list(rules)
    target = Path(path) if path else rules_path()
    _write_rules(normalized, target)
    return normalized


def get_rule(rule_id: str, rules: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    items = rules if rules is not None else load_rules()
    for rule in items:
        if rule["id"] == rule_id:
            return rule
    for rule in items:
        if rule["id"] == RULE_CUSTOM:
            return rule
    return normalize_rule(default_rules()[-1])


def add_rule(data: dict[str, Any], path: str | Path | None = None) -> dict[str, Any]:
    rules = load_rules(path)
    candidate = dict(data)
    candidate["id"] = ""
    candidate["builtin"] = False
    candidate["is_custom"] = False
    rule = normalize_rule(candidate, allow_generated_id=True)
    if any(item["id"] == rule["id"] for item in rules):
        rule["id"] = f"rule_{uuid.uuid4().hex[:8]}"
    rules.append(rule)
    save_rules(rules, path)
    return rule


def update_rule(rule_id: str, data: dict[str, Any], path: str | Path | None = None) -> dict[str, Any]:
    if rule_id == RULE_CUSTOM:
        raise RuleError("“自定义日期”规则为系统保留项，不可修改")
    rules = load_rules(path)
    for idx, existing in enumerate(rules):
        if existing["id"] == rule_id:
            merged = dict(existing)
            merged.update(data)
            merged["id"] = rule_id
            merged["builtin"] = existing.get("builtin", False)
            merged["is_custom"] = False
            normalized = normalize_rule(merged)
            rules[idx] = normalized
            save_rules(rules, path)
            return normalized
    raise RuleError(f"规则不存在: {rule_id}")


def delete_rule(rule_id: str, path: str | Path | None = None) -> None:
    if rule_id == RULE_CUSTOM:
        raise RuleError("“自定义日期”规则为系统保留项，不可删除")
    rules = load_rules(path)
    remaining = [item for item in rules if item["id"] != rule_id]
    if len(remaining) == len(rules):
        raise RuleError(f"规则不存在: {rule_id}")
    save_rules(remaining, path)


def reset_default_rules(path: str | Path | None = None) -> list[dict[str, Any]]:
    rules = default_rules()
    save_rules(rules, path)
    return rules


# ---------------------------------------------------------------------------
# 期限推演
# ---------------------------------------------------------------------------
def compute_due_date(
    base_date: str | date | datetime,
    rule: dict[str, Any] | None,
    foreign: bool = False,
) -> date:
    """根据基准日与规则推演建议截止日。自定义规则直接返回基准日。"""
    base = parse_iso_date(base_date)
    if not rule or rule.get("is_custom"):
        return base
    value = int(rule.get("offset_value", 0))
    unit = str(rule.get("offset_unit", "days"))
    if foreign and rule.get("foreign_optional"):
        value = int(rule.get("foreign_offset_value", 30))
        unit = str(rule.get("foreign_offset_unit", "days"))
    return add_offset(base, value, unit)


def rule_offset_label(rule: dict[str, Any]) -> str:
    if rule.get("is_custom"):
        return "不自动推演"
    value = int(rule.get("offset_value", 0))
    unit = str(rule.get("offset_unit", "days"))
    if value == 0:
        base = "直接使用基准日"
    else:
        base = f"基准日 + {value} {UNIT_LABELS.get(unit, unit)}"
    if rule.get("foreign_optional"):
        fv = int(rule.get("foreign_offset_value", 30))
        fu = str(rule.get("foreign_offset_unit", "days"))
        base += f"（涉外可选 +{fv} {UNIT_LABELS.get(fu, fu)}）"
    return base


def rule_summary(rule: dict[str, Any]) -> str:
    """用于规则列表/README 的简短摘要。"""
    if rule.get("is_custom"):
        return "不自动推演，由用户自选目标日与提醒时间"
    days = rule.get("default_remind_days", [])
    remind = " / ".join("当天" if d == 0 else f"提前{d}天" for d in days) or "无默认提醒"
    return f"{rule_offset_label(rule)}；默认提醒：{remind}"
