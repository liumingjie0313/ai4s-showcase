"""阶段二双引擎病灶侦查器：本地统计初筛 + 可选 OpenAI 兼容模型结构化侦查。"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import sys
import time
import urllib.error
import urllib.request
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Iterable

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from src.pipeline import PipelineError, load_events
    from src.utils import (
        APP_ROOT,
        CASES_ROOT,
        EVENTS_NAME,
        RAW_DIR_NAME,
        STRUCTURED_DIR_NAME,
        atomic_write_json,
        is_system_junk_name,
        to_posix_relative,
    )
    from src.workbench_state import (
        WorkbenchStateError,
        apply_workbench_state,
    )
else:
    from .pipeline import PipelineError, load_events
    from .utils import (
        APP_ROOT,
        CASES_ROOT,
        EVENTS_NAME,
        RAW_DIR_NAME,
        STRUCTURED_DIR_NAME,
        atomic_write_json,
        is_system_junk_name,
        to_posix_relative,
    )
    from .workbench_state import (
        WorkbenchStateError,
        apply_workbench_state,
    )

RED_FLAGS_FILENAME = "red_flags.json"
REPORT_SCHEMA_VERSION = 1
REQUIRED_DIMENSION_IDS = (
    "contract_conduct_divergence",
    "temporal_anomalies",
    "actor_authority_drift",
    "tone_inflection",
    "missing_evidence_link",
)
SEVERITY_RANK = {"high": 0, "medium": 1, "low": 2}
SEVERITY_LABEL = {"high": "高", "medium": "中", "low": "低"}


class DetectiveError(RuntimeError):
    """侦查规则、模型调用或报告输出失败时的中文错误。"""


@dataclass
class DetectiveSummary:
    """供菜单、命令行和自检使用的侦查摘要。"""

    engine_mode: str
    total_events: int
    local_flag_count: int
    llm_flag_count: int
    final_flag_count: int
    high_heat_window_count: int
    output_path: Path
    message: str


@dataclass(frozen=True)
class LLMConfig:
    api_key: str
    base_url: str
    model: str
    timeout: int
    max_windows: int
    batch_chars: int

    @property
    def configured(self) -> bool:
        return bool(self.api_key)


def _now_text() -> str:
    return datetime.now().replace(microsecond=0).strftime("%Y-%m-%d %H:%M:%S")


def _read_json_file(path: Path, label: str) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise DetectiveError(f"{label} 无法读取或不是合法 JSON：{path.name}") from exc
    if not isinstance(payload, dict):
        raise DetectiveError(f"{label} 顶层必须是 JSON 对象。")
    return payload


def load_rule_bundle(app_root: Path = APP_ROOT) -> tuple[dict[str, Any], dict[str, Any]]:
    """读取并校验五大维度与关键词词库。"""

    rules_dir = app_root / "rules"
    dimensions_payload = _read_json_file(
        rules_dir / "red_flag_dimensions.json",
        "病灶维度规则",
    )
    lexicon_payload = _read_json_file(
        rules_dir / "keywords_lexicon.json",
        "法律关键词词库",
    )
    thresholds = dimensions_payload.get("thresholds")
    dimensions = dimensions_payload.get("dimensions")
    if not isinstance(thresholds, dict) or not isinstance(dimensions, list):
        raise DetectiveError("red_flag_dimensions.json 缺少 thresholds 或 dimensions。")
    numeric_threshold_keys = (
        "silence_days",
        "burst_multiplier",
        "minimum_burst_events",
        "minimum_substantive_chars",
        "conflict_pair_days",
        "hot_window_limit",
        "hot_window_min_score",
        "max_events_per_llm_batch",
        "max_chars_per_llm_batch",
        "max_flags_per_dimension",
    )
    for key in numeric_threshold_keys:
        value = thresholds.get(key)
        if not isinstance(value, (int, float)) or value < 0:
            raise DetectiveError(f"red_flag_dimensions.json 的 thresholds.{key} 配置不合法。")
    eligible = thresholds.get("temporal_eligible_precisions")
    if not isinstance(eligible, list) or not eligible:
        raise DetectiveError("red_flag_dimensions.json 缺少 temporal_eligible_precisions。")

    dimension_map: dict[str, dict[str, Any]] = {}
    for index, dimension in enumerate(dimensions, start=1):
        if not isinstance(dimension, dict):
            raise DetectiveError(f"第 {index} 个病灶维度不是对象。")
        required_text = ("id", "code", "name", "english_name", "description", "prompt_template")
        if any(not isinstance(dimension.get(key), str) or not dimension[key].strip() for key in required_text):
            raise DetectiveError(f"第 {index} 个病灶维度缺少必要文本字段。")
        weight = dimension.get("severity_weight")
        if not isinstance(weight, (int, float)) or weight <= 0:
            raise DetectiveError(f"病灶维度 {dimension['id']} 的 severity_weight 不合法。")
        hints = dimension.get("local_hints")
        if not isinstance(hints, list) or any(not isinstance(item, str) for item in hints):
            raise DetectiveError(f"病灶维度 {dimension['id']} 的 local_hints 不合法。")
        if dimension["id"] in dimension_map:
            raise DetectiveError(f"病灶维度 id 重复：{dimension['id']}")
        dimension_map[dimension["id"]] = dimension
    missing_dimensions = [item for item in REQUIRED_DIMENSION_IDS if item not in dimension_map]
    if missing_dimensions:
        raise DetectiveError(
            f"red_flag_dimensions.json 缺少必需维度：{', '.join(missing_dimensions)}"
        )

    categories = lexicon_payload.get("categories")
    if not isinstance(categories, list) or not categories:
        raise DetectiveError("keywords_lexicon.json 缺少 categories。")
    for category in categories:
        if not isinstance(category, dict) or not isinstance(category.get("keywords"), list):
            raise DetectiveError("keywords_lexicon.json 中存在结构不正确的关键词分类。")
        for keyword in category["keywords"]:
            if (
                not isinstance(keyword, dict)
                or not isinstance(keyword.get("term"), str)
                or not keyword["term"].strip()
                or not isinstance(keyword.get("weight"), (int, float))
            ):
                raise DetectiveError("keywords_lexicon.json 中存在不合法的关键词条目。")
    for key in (
        "contract_clause_patterns",
        "local_detector_terms",
        "ghost_evidence_terms",
        "named_document_extensions",
    ):
        if key not in lexicon_payload:
            raise DetectiveError(f"keywords_lexicon.json 缺少 {key}。")
    return dimensions_payload, lexicon_payload


def _parse_timestamp(value: str) -> datetime:
    return datetime.strptime(value, "%Y-%m-%d %H:%M:%S")


def _excerpt(text: str, limit: int = 96) -> str:
    compact = re.sub(r"\s+", " ", text).strip()
    if len(compact) <= limit:
        return compact
    return compact[: limit - 1] + "…"


def _compile_patterns(patterns: Iterable[str]) -> list[re.Pattern[str]]:
    compiled: list[re.Pattern[str]] = []
    for pattern in patterns:
        try:
            compiled.append(re.compile(pattern, flags=re.IGNORECASE))
        except re.error as exc:
            raise DetectiveError(f"规则中的正则表达式不合法：{pattern}") from exc
    return compiled


def _calculate_event_heat(
    events: list[dict[str, Any]],
    lexicon: dict[str, Any],
) -> dict[str, dict[str, Any]]:
    cap = float(lexicon.get("heat_score_cap", 100))
    clause_patterns = _compile_patterns(lexicon.get("contract_clause_patterns", []))
    heat_by_event: dict[str, dict[str, Any]] = {}
    for event in events:
        text = event["content"].casefold()
        raw_score = 0.0
        matched_terms: list[str] = []
        categories: list[str] = []
        for category in lexicon["categories"]:
            category_weight = float(category.get("weight", 1.0))
            category_name = str(category.get("name", category.get("id", "未分类")))
            for keyword in category["keywords"]:
                term = keyword["term"]
                if term.casefold() in text:
                    raw_score += float(keyword["weight"]) * category_weight
                    matched_terms.append(term)
                    if category_name not in categories:
                        categories.append(category_name)
        clause_hits = [pattern.pattern for pattern in clause_patterns if pattern.search(event["content"])]
        contract_score = min(24.0, len(clause_hits) * 4.0)
        heat_score = min(cap, round(raw_score, 2))
        heat_by_event[event["event_id"]] = {
            "heat_score": heat_score,
            "matched_keywords": sorted(set(matched_terms), key=matched_terms.index),
            "categories": categories,
            "contract_clause": bool(clause_hits),
            "contract_clause_hits": clause_hits,
            "contract_score": contract_score,
        }
    return heat_by_event


def _is_substantive(event: dict[str, Any], minimum_chars: int) -> bool:
    content = re.sub(r"\s+", "", event["content"])
    if len(content) < minimum_chars:
        return False
    if event["content"].startswith("暂不支持自动解析此文件格式"):
        return False
    return True


def _month_span(first_month: str, last_month: str) -> list[str]:
    first_year, first_value = (int(part) for part in first_month.split("-"))
    last_year, last_value = (int(part) for part in last_month.split("-"))
    months: list[str] = []
    year, month = first_year, first_value
    while (year, month) <= (last_year, last_value):
        months.append(f"{year:04d}-{month:02d}")
        month += 1
        if month > 12:
            month = 1
            year += 1
    return months


def _compute_monthly_radar(
    events: list[dict[str, Any]],
    heat_by_event: dict[str, dict[str, Any]],
    thresholds: dict[str, Any],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    if not events:
        return {
            "monthly_counts": [],
            "monthly_mean": 0.0,
            "burst_multiplier": float(thresholds["burst_multiplier"]),
            "bursts": [],
        }, []

    by_month: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for event in events:
        by_month[event["timestamp"][:7]].append(event)
    month_keys = _month_span(events[0]["timestamp"][:7], events[-1]["timestamp"][:7])
    mean = round(len(events) / len(month_keys), 4) if month_keys else 0.0
    multiplier = float(thresholds["burst_multiplier"])
    minimum_burst = int(thresholds["minimum_burst_events"])
    monthly_rows: list[dict[str, Any]] = []
    bursts: list[dict[str, Any]] = []
    for month_key in month_keys:
        month_events = by_month.get(month_key, [])
        count = len(month_events)
        heat_sum = round(
            sum(float(heat_by_event[event["event_id"]]["heat_score"]) for event in month_events),
            2,
        )
        clause_count = sum(
            1 for event in month_events if heat_by_event[event["event_id"]]["contract_clause"]
        )
        monthly_rows.append(
            {
                "month": month_key,
                "count": count,
                "heat_sum": heat_sum,
                "contract_clause_count": clause_count,
                "event_ids": [event["event_id"] for event in month_events],
            }
        )
        ratio = round(count / mean, 3) if mean > 0 else 0.0
        if count >= minimum_burst and count > mean * multiplier:
            bursts.append(
                {
                    "month": month_key,
                    "count": count,
                    "mean": mean,
                    "ratio": ratio,
                    "threshold": round(mean * multiplier, 3),
                    "event_ids": [event["event_id"] for event in month_events],
                    "first_time": month_events[0]["timestamp"],
                    "last_time": month_events[-1]["timestamp"],
                }
            )
    return {
        "monthly_counts": monthly_rows,
        "monthly_mean": mean,
        "burst_multiplier": multiplier,
        "bursts": bursts,
    }, monthly_rows


def _local_flag(
    dimension_id: str,
    severity: str,
    title: str,
    occurrence_time: str,
    summary: str,
    legal_risk_note: str,
    related_event_ids: list[str],
) -> dict[str, Any]:
    return {
        "flag_id": "",
        "dimension": dimension_id,
        "severity": severity,
        "title": title,
        "occurrence_time": occurrence_time,
        "summary": summary,
        "legal_risk_note": legal_risk_note,
        "related_event_ids": list(dict.fromkeys(related_event_ids)),
    }


def _cap_flags(flags: list[dict[str, Any]], limit: int) -> list[dict[str, Any]]:
    ordered = sorted(
        flags,
        key=lambda item: (
            SEVERITY_RANK.get(item["severity"], 9),
            item["occurrence_time"],
            item["title"],
        ),
    )
    return ordered[:limit]


def _pair_conflict_flags(
    *,
    events: list[dict[str, Any]],
    primary_terms: list[str],
    secondary_terms: list[str],
    dimension_id: str,
    title: str,
    risk_note: str,
    pair_days: float,
    severity_decider: Callable[[str], str],
    limit: int,
) -> list[dict[str, Any]]:
    primary: list[int] = []
    secondary: list[int] = []
    for index, event in enumerate(events):
        content = event["content"]
        if any(term.casefold() in content.casefold() for term in primary_terms):
            primary.append(index)
        if any(term.casefold() in content.casefold() for term in secondary_terms):
            secondary.append(index)
    if not primary or not secondary:
        return []

    flags: list[dict[str, Any]] = []
    seen_pairs: set[tuple[int, int]] = set()
    for primary_index in primary:
        primary_time = _parse_timestamp(events[primary_index]["timestamp"])
        nearest: tuple[float, int] | None = None
        for secondary_index in secondary:
            delta = abs(
                (
                    _parse_timestamp(events[secondary_index]["timestamp"]) - primary_time
                ).total_seconds()
            )
            days = delta / 86400
            if days <= pair_days and (nearest is None or days < nearest[0]):
                nearest = (days, secondary_index)
        if nearest is None:
            continue
        secondary_index = nearest[1]
        pair = tuple(sorted((primary_index, secondary_index)))
        if pair in seen_pairs:
            continue
        seen_pairs.add(pair)
        first_event = events[pair[0]]
        second_event = events[pair[1]]
        flags.append(
            _local_flag(
                dimension_id,
                severity_decider(second_event["content"]),
                title,
                second_event["timestamp"],
                (
                    f"前序材料称“{_excerpt(first_event['content'])}”，"
                    f"随后材料出现“{_excerpt(second_event['content'])}”，"
                    f"两者相隔约 {nearest[0]:.1f} 天。"
                ),
                risk_note,
                [first_event["event_id"], second_event["event_id"]],
            )
        )
    return _cap_flags(flags, limit)


def _collect_raw_paths(case_dir: Path) -> set[str]:
    raw_root = case_dir / RAW_DIR_NAME
    paths: set[str] = set()
    if not raw_root.is_dir() or raw_root.is_symlink():
        return paths
    for current_root, directories, filenames in os.walk(raw_root, followlinks=False):
        directories[:] = [
            name
            for name in directories
            if not (Path(current_root) / name).is_symlink() and not is_system_junk_name(name)
        ]
        for filename in filenames:
            if is_system_junk_name(filename):
                continue
            file_path = Path(current_root) / filename
            if not file_path.is_symlink():
                paths.add(to_posix_relative(file_path, case_dir).casefold())
    return paths


def _document_present_by_terms(raw_paths: set[str], terms: Iterable[str]) -> bool:
    basenames = [Path(path).name for path in raw_paths]
    for term in terms:
        normalized_term = term.casefold()
        if any(normalized_term in basename for basename in basenames):
            return True
    return False


def _collect_named_document_mentions(
    events: list[dict[str, Any]],
    extensions: list[str],
) -> dict[str, list[dict[str, Any]]]:
    escaped_extensions = "|".join(re.escape(item.lstrip(".")) for item in extensions)
    pattern = re.compile(
        rf"[^\s，。；;：:、“”\"'《》]{{1,48}}\.(?:{escaped_extensions})(?![A-Za-z0-9])",
        flags=re.IGNORECASE,
    )
    mentions: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for event in events:
        for matched in pattern.finditer(event["content"]):
            name = matched.group(0).strip("《》<>()（）[]【】")
            if name:
                mentions[name].append(event)
    return mentions


def _detect_local_flags(
    *,
    case_dir: Path,
    events: list[dict[str, Any]],
    heat_by_event: dict[str, dict[str, Any]],
    monthly_radar: dict[str, Any],
    thresholds: dict[str, Any],
    lexicon: dict[str, Any],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    limit = int(thresholds["max_flags_per_dimension"])
    flags: list[dict[str, Any]] = []
    minimum_chars = int(thresholds["minimum_substantive_chars"])
    substantive = [event for event in events if _is_substantive(event, minimum_chars)]
    silence_breaks: list[dict[str, Any]] = []

    eligible_precisions = set(thresholds["temporal_eligible_precisions"])
    temporal_events = [
        event for event in substantive if event["time_precision"] in eligible_precisions
    ]
    silence_days = float(thresholds["silence_days"])
    silence_flags: list[dict[str, Any]] = []
    for previous, current in zip(temporal_events, temporal_events[1:]):
        gap = (
            _parse_timestamp(current["timestamp"]) - _parse_timestamp(previous["timestamp"])
        ).total_seconds() / 86400
        if gap <= silence_days:
            continue
        record = {
            "start_time": previous["timestamp"],
            "end_time": current["timestamp"],
            "gap_days": round(gap, 2),
            "before_event_id": previous["event_id"],
            "after_event_id": current["event_id"],
        }
        silence_breaks.append(record)
        severity = "high" if gap >= 365 else "medium"
        silence_flags.append(
            _local_flag(
                "temporal_anomalies",
                severity,
                f"出现 {round(gap)} 天沟通静默断点",
                current["timestamp"],
                (
                    f"相邻实质事件从 {previous['timestamp']} 至 {current['timestamp']} "
                    f"间隔 {gap:.1f} 天，超过 {round(silence_days)} 天阈值。"
                ),
                (
                    "长静默可能影响履行催告、诉讼时效中断、证据固定及损失止损判断，"
                    "应核对期间是否存在未入库的沟通、送达或权利主张。"
                ),
                [previous["event_id"], current["event_id"]],
            )
        )
    flags.extend(_cap_flags(silence_flags, limit))

    burst_flags: list[dict[str, Any]] = []
    for burst in monthly_radar["bursts"]:
        severity = "high" if burst["ratio"] >= 5 else "medium"
        related_ids = burst["event_ids"][:16]
        burst_flags.append(
            _local_flag(
                "temporal_anomalies",
                severity,
                f"{burst['month']} 月度事件密度异常爆发",
                burst["first_time"],
                (
                    f"{burst['month']} 共 {burst['count']} 条事件，为全周期月均 "
                    f"{burst['mean']:.2f} 条的 {burst['ratio']:.2f} 倍，"
                    f"超过 {monthly_radar['burst_multiplier']:.1f} 倍阈值。"
                ),
                (
                    "短期集中沟通可能对应违约爆发、集中催告、争议升级或集中补证，"
                    "应优先还原该月事件的因果顺序与附件流转。"
                ),
                related_ids,
            )
        )
    flags.extend(_cap_flags(burst_flags, limit))

    detector_terms = lexicon["local_detector_terms"]
    pair_days = float(thresholds["conflict_pair_days"])
    flags.extend(
        _pair_conflict_flags(
            events=events,
            primary_terms=detector_terms["contract_formal_terms"],
            secondary_terms=detector_terms["conduct_conflict_terms"],
            dimension_id="contract_conduct_divergence",
            title="合同文本与实际履行可能出现背离",
            risk_note=(
                "书面合同、聊天口头变更及实际收付款主体可能冲突，需结合合同变更授权、"
                "实际履行证据与表见代理/职务代理规则进一步核验。"
            ),
            pair_days=pair_days,
            severity_decider=lambda text: (
                "high"
                if any(term in text for term in ("私人账户", "个人账户", "个人微信", "收款码", "代收", "代付"))
                else "medium"
            ),
            limit=limit,
        )
    )
    flags.extend(
        _pair_conflict_flags(
            events=events,
            primary_terms=detector_terms["authority_identity_terms"],
            secondary_terms=detector_terms["authority_action_terms"],
            dimension_id="actor_authority_drift",
            title="主体身份或授权边界出现漂移线索",
            risk_note=(
                "经办人、负责人或关联主体的身份与承诺权限需核验授权链、任职状态、"
                "收付款归属及事后追认材料；本地规则只提示排查方向。"
            ),
            pair_days=pair_days,
            severity_decider=lambda text: (
                "high"
                if any(term in text for term in ("离职", "辞职", "私人账户", "个人账户", "代收", "代付", "关联公司"))
                else "medium"
            ),
            limit=limit,
        )
    )

    confrontation_terms = detector_terms["tone_confrontation_terms"]
    strong_tone_terms = {"律师函", "起诉", "仲裁", "异议", "拒签", "拒绝签收", "投诉", "报警"}
    first_confrontation_index: int | None = None
    for index, event in enumerate(events):
        matched_tone_terms = [
            term for term in confrontation_terms if term.casefold() in event["content"].casefold()
        ]
        only_formal_clause = (
            heat_by_event[event["event_id"]]["contract_clause"]
            and not any(term in strong_tone_terms for term in matched_tone_terms)
        )
        if matched_tone_terms and not only_formal_clause:
            first_confrontation_index = index
            break
    if first_confrontation_index is not None:
        current_event = events[first_confrontation_index]
        related_ids = [current_event["event_id"]]
        summary = (
            f"在本案时间轴中，首次出现对抗性措辞的记录为“{_excerpt(current_event['content'])}”。"
        )
        if first_confrontation_index > 0:
            previous_event = events[first_confrontation_index - 1]
            related_ids.insert(0, previous_event["event_id"])
            summary += f" 其前一事件为“{_excerpt(previous_event['content'])}”。"
        flags.append(
            _local_flag(
                "tone_inflection",
                "high",
                "出现首次对抗性措辞拐点",
                current_event["timestamp"],
                summary,
                (
                    "措辞首次由协作转向异议、违约或权利主张，通常具有证据固定和争议升级意义；"
                    "应核对该拐点前后的通知送达、抗辩理由与履行状态。"
                ),
                related_ids,
            )
        )

    raw_paths = _collect_raw_paths(case_dir)
    ghost_mentions: dict[str, dict[str, Any]] = {}
    for rule in lexicon["ghost_evidence_terms"]:
        patterns = [str(item) for item in rule.get("patterns", [])]
        context_terms = [str(item) for item in rule.get("context_terms", [])]
        if _document_present_by_terms(raw_paths, patterns):
            continue
        matched_events: list[dict[str, Any]] = []
        for event in events:
            content = event["content"]
            if not any(pattern in content for pattern in patterns):
                continue
            if any(term in content for term in context_terms):
                matched_events.append(event)
        if matched_events:
            name = str(rule["name"])
            ghost_mentions[name] = {
                "severity": str(rule.get("severity", "medium")),
                "events": matched_events,
                "patterns": patterns,
            }

    for name, mention in _collect_named_document_mentions(
        events,
        [str(item) for item in lexicon["named_document_extensions"]],
    ).items():
        basename = Path(name).name.casefold()
        if basename in raw_paths or any(path.endswith("/" + basename) for path in raw_paths):
            continue
        covered = any(
            pattern in name
            for item in lexicon["ghost_evidence_terms"]
            for pattern in item.get("patterns", [])
        )
        if covered:
            continue
        ghost_mentions[name] = {
            "severity": "high",
            "events": mention,
            "patterns": [name],
        }

    ghost_flags: list[dict[str, Any]] = []
    for name, mention in ghost_mentions.items():
        mention_events = mention["events"]
        if not mention_events:
            continue
        first_event = mention_events[0]
        event_ids = [event["event_id"] for event in mention_events[:12]]
        ghost_flags.append(
            _local_flag(
                "missing_evidence_link",
                mention["severity"],
                f"疑似缺失材料：{name}",
                first_event["timestamp"],
                (
                    f"聊天或文档在 {len(mention_events)} 条记录中提及“{name}”，"
                    f"首次出现内容为“{_excerpt(first_event['content'])}”，"
                    "但当前原始材料目录未发现名称匹配的文件。"
                ),
                (
                    "如该材料真实存在而仅在库中缺失，可能造成关键条款、送达或金额事实孤证；"
                    "应向委托人补充调取原件、完整附件、寄送轨迹及签收凭证。"
                ),
                event_ids,
            )
        )
    flags.extend(_cap_flags(ghost_flags, limit))
    return flags, silence_breaks


def _compute_hot_windows(
    monthly_rows: list[dict[str, Any]],
    monthly_radar: dict[str, Any],
    flags: list[dict[str, Any]],
    thresholds: dict[str, Any],
) -> list[dict[str, Any]]:
    burst_months = {item["month"]: item["ratio"] for item in monthly_radar["bursts"]}
    flags_per_month = Counter(flag["occurrence_time"][:7] for flag in flags)
    candidates: list[dict[str, Any]] = []
    for row in monthly_rows:
        if row["count"] == 0:
            continue
        burst_bonus = float(burst_months.get(row["month"], 0)) * 3.0
        score = round(
            row["heat_sum"]
            + row["count"] * 0.4
            + row["contract_clause_count"] * 6.0
            + flags_per_month.get(row["month"], 0) * 8.0
            + burst_bonus,
            2,
        )
        candidates.append(
            {
                "window_id": f"WIN_{row['month'].replace('-', '')}",
                "month": row["month"],
                "score": score,
                "event_count": row["count"],
                "heat_sum": row["heat_sum"],
                "contract_clause_count": row["contract_clause_count"],
                "flag_count": flags_per_month.get(row["month"], 0),
                "event_ids": row["event_ids"],
            }
        )
    candidates.sort(key=lambda item: (-item["score"], item["month"]), reverse=False)
    limit = int(thresholds["hot_window_limit"])
    minimum = float(thresholds["hot_window_min_score"])
    selected = [item for item in candidates if item["score"] >= minimum][:limit]
    if not selected and candidates:
        selected = [max(candidates, key=lambda item: item["score"])]
    selected.sort(key=lambda item: item["month"])
    return selected


def _parse_env_file(path: Path) -> dict[str, str]:
    if not path.is_file():
        return {}
    values: dict[str, str] = {}
    try:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
    except (OSError, UnicodeError) as exc:
        raise DetectiveError(f"模型配置文件无法读取：{path}") from exc
    for raw_line in lines:
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key):
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        values[key] = value
    return values


def load_llm_config(app_root: Path = APP_ROOT, case_dir: Path | None = None) -> LLMConfig:
    """从环境变量、案件 .env、项目根 .env 依次取值，绝不在日志中输出 Key。"""

    root_values = _parse_env_file(app_root / ".env")
    case_values = _parse_env_file(case_dir / ".env") if case_dir is not None else {}

    def pick(key: str, default: str) -> str:
        environment_value = os.environ.get(key)
        if environment_value is not None and environment_value.strip():
            return environment_value.strip()
        case_value = case_values.get(key, "").strip()
        if case_value:
            return case_value
        return root_values.get(key, default).strip()

    def pick_int(key: str, default: int, minimum: int, maximum: int) -> int:
        raw_value = pick(key, str(default))
        try:
            value = int(raw_value)
        except ValueError as exc:
            raise DetectiveError(f"{key} 必须是整数。") from exc
        return min(max(value, minimum), maximum)

    return LLMConfig(
        api_key=pick("LLM_API_KEY", ""),
        base_url=pick("LLM_BASE_URL", "https://api.deepseek.com").rstrip("/"),
        model=pick("LLM_MODEL", "deepseek-chat"),
        timeout=pick_int("LLM_TIMEOUT", 90, 10, 600),
        max_windows=pick_int("LLM_MAX_WINDOWS", 8, 1, 30),
        batch_chars=pick_int("LLM_BATCH_CHARS", 14000, 4000, 60000),
    )


class LLMCallError(RuntimeError):
    """不包含密钥和请求内容的内部调用错误。"""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


def _chat_completions_url(base_url: str) -> str:
    if base_url.rstrip("/").endswith("/chat/completions"):
        return base_url.rstrip("/")
    return f"{base_url.rstrip('/')}/chat/completions"


def _post_json(
    url: str,
    payload: dict[str, Any],
    api_key: str,
    timeout: int,
) -> dict[str, Any]:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=data,
        method="POST",
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "Casework-Stage2-Detective/1.0",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        raise LLMCallError(f"模型接口返回 HTTP {exc.code}", status=exc.code) from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise LLMCallError("模型接口网络连接失败") from exc
    try:
        parsed = json.loads(body)
    except json.JSONDecodeError as exc:
        raise LLMCallError("模型接口没有返回合法 JSON") from exc
    if not isinstance(parsed, dict):
        raise LLMCallError("模型接口返回结构不正确")
    return parsed


def _call_llm(config: LLMConfig, messages: list[dict[str, str]]) -> dict[str, Any]:
    url = _chat_completions_url(config.base_url)
    base_payload: dict[str, Any] = {
        "model": config.model,
        "messages": messages,
        "temperature": 0.1,
    }
    payloads = [
        {**base_payload, "response_format": {"type": "json_object"}},
        base_payload,
    ]
    payload_index = 0
    last_error: LLMCallError | None = None
    attempts_by_payload = [3, 3]
    attempt = 0
    while attempt < attempts_by_payload[payload_index]:
        try:
            return _post_json(
                url,
                payloads[payload_index],
                config.api_key,
                config.timeout,
            )
        except LLMCallError as exc:
            last_error = exc
            if exc.status == 400 and payload_index == 0:
                payload_index = 1
                attempt = 0
                continue
            retryable = exc.status in {408, 409, 429, 500, 502, 503, 504} or exc.status is None
            attempt += 1
            if not retryable or attempt >= attempts_by_payload[payload_index]:
                break
            time.sleep(1.2 * (2 ** (attempt - 1)))
    if last_error is None:
        raise LLMCallError("模型接口调用失败")
    raise last_error


def _message_text(response: dict[str, Any]) -> str:
    choices = response.get("choices")
    if not isinstance(choices, list) or not choices:
        raise LLMCallError("模型响应缺少 choices")
    first = choices[0]
    if not isinstance(first, dict) or not isinstance(first.get("message"), dict):
        raise LLMCallError("模型响应缺少 message")
    content = first["message"].get("content")
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, dict) and isinstance(item.get("text"), str):
                parts.append(item["text"])
        return "\n".join(parts).strip()
    raise LLMCallError("模型响应内容为空")


def _parse_model_json(text: str) -> dict[str, Any]:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start < 0 or end <= start:
            raise LLMCallError("模型返回内容中未找到 JSON 对象")
        try:
            parsed = json.loads(cleaned[start : end + 1])
        except json.JSONDecodeError as exc:
            raise LLMCallError("模型返回的 JSON 无法解析") from exc
    if not isinstance(parsed, dict):
        raise LLMCallError("模型返回的 JSON 顶层不是对象")
    return parsed


def _format_context_line(event: dict[str, Any], max_chars: int = 1800) -> str:
    anchor = event["jump_anchor"]
    content = event["content"]
    if len(content) > max_chars:
        content = content[: max_chars - 1] + "…"
    return (
        f"[{event['event_id']}] {event['timestamp']} | {event['time_precision']} | "
        f"{event['source_type']} | {anchor['relative_path']} | {anchor['location']} | "
        f"{event['speaker_or_author']}: {content}"
    )


def _make_event_batches(
    month_events: list[dict[str, Any]],
    max_events: int,
    max_chars: int,
) -> list[list[dict[str, Any]]]:
    batches: list[list[dict[str, Any]]] = []
    current: list[dict[str, Any]] = []
    current_chars = 0
    for event in month_events:
        line_length = len(_format_context_line(event)) + 1
        if current and (len(current) >= max_events or current_chars + line_length > max_chars):
            batches.append(current)
            current = []
            current_chars = 0
        current.append(event)
        current_chars += line_length
    if current:
        batches.append(current)
    return batches


def _fill_prompt_template(template: str, values: dict[str, str]) -> str:
    rendered = template
    for key, value in values.items():
        rendered = rendered.replace("{" + key + "}", value)
    return rendered


def _render_dimension_guidance(
    dimensions: list[dict[str, Any]],
    case_name: str,
    window_label: str,
) -> str:
    sections: list[str] = []
    for index, dimension in enumerate(dimensions, start=1):
        values = {
            "dimension_name": dimension["name"],
            "english_name": dimension["english_name"],
            "case_name": case_name,
            "window_label": window_label,
            "description": dimension["description"],
            "rules_hint": "；".join(dimension.get("local_hints", [])),
            "context": "",
        }
        rendered = _fill_prompt_template(dimension["prompt_template"], values).strip()
        sections.append(f"{index}. {rendered}")
    return "\n".join(sections)


def _build_llm_messages(
    *,
    config: LLMConfig,
    case_name: str,
    window: dict[str, Any],
    batch_events: list[dict[str, Any]],
    dimensions: list[dict[str, Any]],
    raw_paths: set[str],
    local_flags: list[dict[str, Any]],
    heat_by_event: dict[str, dict[str, Any]],
    max_flags: int,
) -> list[dict[str, str]]:
    relevant_flag_lines = [
        f"- [{flag['dimension']}/{flag['severity']}] {flag['title']}；事件 "
        f"{', '.join(flag['related_event_ids'])}；{flag['summary']}"
        for flag in local_flags
        if flag["occurrence_time"][:7] == window["month"]
    ]
    contextual_flags = "\n".join(relevant_flag_lines[:12]) or "本月无本地规则提醒。"
    file_lines = sorted(raw_paths)[:160]
    global_file_count = len(raw_paths)
    context_lines = [
        _format_context_line(event)
        + f" | heat={heat_by_event[event['event_id']]['heat_score']}"
        for event in batch_events
    ]
    user_prompt = (
        f"案件：{case_name}\n"
        f"高热度窗口：{window['window_id']}（{window['month']}，窗口总分 {window['score']}）\n"
        "材料库文件总数："
        f"{global_file_count}\n"
        "当前材料库文件清单（最多展示 160 个，用于判断幽灵证据）：\n"
        + ("\n".join(file_lines) if file_lines else "（无直接路径映射）")
        + "\n\n本地统计提示（仅作线索，不得直接照抄为事实结论）：\n"
        + contextual_flags
        + "\n\n待侦查维度与提示：\n"
        + _render_dimension_guidance(dimensions, case_name, window["window_id"])
        + "\n\n本批证据（每行一条，必须以 event_id 引用）：\n"
        + "\n".join(context_lines)
        + "\n\n只输出一个 JSON 对象，格式必须为：\n"
        '{\"flags\":[{\"dimension\":\"维度id\",\"severity\":\"high|medium|low\",'
        '\"title\":\"短标题\",\"occurrence_time\":\"YYYY-MM-DD HH:MM:SS\",'
        '\"summary\":\"事实摘要\",\"legal_risk_note\":\"法律风险提示\",'
        '\"related_event_ids\":[\"EV_...\"]}]}\n'
        f"本批最多输出 {max_flags} 条；没有可靠发现时返回 {{\"flags\":[]}}。"
    )
    system_prompt = (
        "你是严谨的中国法律证据分析助理。只根据提供的证据内容作保守分析，"
        "不得虚构事实、事件编号、文件或法律结论。区分材料原文、统计线索和待核实推测。"
        "所有法律风险提示均须标明需要进一步核验，不写成最终法律意见。"
    )
    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]


def _normalize_severity(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    lowered = value.strip().casefold()
    if lowered in SEVERITY_RANK:
        return lowered
    chinese = {"高": "high", "中": "medium", "低": "low"}
    return chinese.get(lowered)


def _validate_llm_flags(
    raw_flags: Any,
    *,
    dimensions: list[dict[str, Any]],
    events_by_id: dict[str, dict[str, Any]],
    limit: int,
) -> list[dict[str, Any]]:
    if not isinstance(raw_flags, list):
        return []
    valid_dimensions: dict[str, str] = {}
    for dimension in dimensions:
        valid_dimensions[dimension["id"]] = dimension["id"]
        valid_dimensions[dimension["code"].casefold()] = dimension["id"]
        valid_dimensions[dimension["name"]] = dimension["id"]
    normalized: list[dict[str, Any]] = []
    for raw_flag in raw_flags:
        if not isinstance(raw_flag, dict):
            continue
        dimension_value = raw_flag.get("dimension")
        if not isinstance(dimension_value, str):
            continue
        dimension_id = valid_dimensions.get(dimension_value.strip()) or valid_dimensions.get(
            dimension_value.strip().casefold()
        )
        if dimension_id is None:
            continue
        severity = _normalize_severity(raw_flag.get("severity"))
        title = raw_flag.get("title")
        summary = raw_flag.get("summary")
        risk_note = raw_flag.get("legal_risk_note")
        if (
            severity is None
            or not isinstance(title, str)
            or not title.strip()
            or not isinstance(summary, str)
            or not summary.strip()
            or not isinstance(risk_note, str)
            or not risk_note.strip()
        ):
            continue
        related_raw = raw_flag.get("related_event_ids")
        if not isinstance(related_raw, list):
            continue
        related_ids = [
            item for item in related_raw if isinstance(item, str) and item in events_by_id
        ]
        related_ids = list(dict.fromkeys(related_ids))[:24]
        if not related_ids:
            continue
        occurrence_time = raw_flag.get("occurrence_time")
        if not isinstance(occurrence_time, str):
            occurrence_time = events_by_id[related_ids[0]]["timestamp"]
        try:
            occurrence_time = _parse_timestamp(occurrence_time).strftime("%Y-%m-%d %H:%M:%S")
        except ValueError:
            occurrence_time = events_by_id[related_ids[0]]["timestamp"]
        normalized.append(
            _local_flag(
                dimension_id,
                severity,
                title.strip()[:120],
                occurrence_time,
                summary.strip()[:1600],
                risk_note.strip()[:1600],
                related_ids,
            )
        )
    return _cap_flags(normalized, max(limit * len(dimensions), 1))


def _run_llm_windows(
    *,
    config: LLMConfig,
    case_dir: Path,
    case_name: str,
    events: list[dict[str, Any]],
    heat_by_event: dict[str, dict[str, Any]],
    hot_windows: list[dict[str, Any]],
    dimensions: list[dict[str, Any]],
    thresholds: dict[str, Any],
    local_flags: list[dict[str, Any]],
    raw_paths: set[str],
    log_callback: Callable[[str], None],
) -> tuple[list[dict[str, Any]], list[str], int]:
    events_by_id = {event["event_id"]: event for event in events}
    selected_windows = sorted(
        hot_windows,
        key=lambda item: (-float(item["score"]), item["month"]),
    )[: config.max_windows]
    max_events = int(thresholds["max_events_per_llm_batch"])
    max_chars = min(int(thresholds["max_chars_per_llm_batch"]), config.batch_chars)
    per_dimension_limit = int(thresholds["max_flags_per_dimension"])
    llm_flags: list[dict[str, Any]] = []
    warnings: list[str] = []
    successful_calls = 0

    for window in sorted(selected_windows, key=lambda item: item["month"]):
        month_events = [
            event for event in events if event["timestamp"][:7] == window["month"]
        ]
        batches = _make_event_batches(month_events, max_events, max_chars)
        for batch_index, batch_events in enumerate(batches, start=1):
            log_callback(
                f"模型侦查：窗口 {window['window_id']} 第 {batch_index}/{len(batches)} 批"
                f"（{len(batch_events)} 条事件）"
            )
            messages = _build_llm_messages(
                config=config,
                case_name=case_name,
                window=window,
                batch_events=batch_events,
                dimensions=dimensions,
                raw_paths=raw_paths,
                local_flags=local_flags,
                heat_by_event=heat_by_event,
                max_flags=per_dimension_limit,
            )
            try:
                response = _call_llm(config, messages)
                parsed = _parse_model_json(_message_text(response))
                parsed_flags = _validate_llm_flags(
                    parsed.get("flags", []),
                    dimensions=dimensions,
                    events_by_id=events_by_id,
                    limit=per_dimension_limit,
                )
                llm_flags.extend(parsed_flags)
                successful_calls += 1
                log_callback(f"模型侦查完成：返回 {len(parsed_flags)} 条有效病灶线索。")
            except LLMCallError as exc:
                warning = f"窗口 {window['window_id']} 第 {batch_index} 批调用未完成：{exc}"
                warnings.append(warning)
                log_callback(f"提示：{warning} 将继续使用本地雷达结果。")
    return llm_flags, warnings, successful_calls


def _merge_flags(
    local_flags: list[dict[str, Any]],
    llm_flags: list[dict[str, Any]],
    dimensions: list[dict[str, Any]],
    per_dimension_limit: int,
) -> tuple[list[dict[str, Any]], int]:
    dimension_codes = {item["id"]: item["code"] for item in dimensions}
    deduplicated_llm_flags: list[dict[str, Any]] = []
    seen_llm_signatures: set[tuple[str, tuple[str, ...], str, str]] = set()
    for item in llm_flags:
        signature = (
            item["dimension"],
            tuple(item["related_event_ids"]),
            item["title"],
            item["occurrence_time"],
        )
        if signature not in seen_llm_signatures:
            seen_llm_signatures.add(signature)
            deduplicated_llm_flags.append(item)
    llm_flags = deduplicated_llm_flags
    merged: list[dict[str, Any]] = []
    used_llm_indices: set[int] = set()
    for local_flag in local_flags:
        local_ids = set(local_flag["related_event_ids"])
        replacement_index: int | None = None
        for index, llm_flag in enumerate(llm_flags):
            if index in used_llm_indices or llm_flag["dimension"] != local_flag["dimension"]:
                continue
            llm_ids = set(llm_flag["related_event_ids"])
            overlap = len(local_ids & llm_ids)
            union = len(local_ids | llm_ids)
            if union > 0 and overlap / union >= 0.4:
                replacement_index = index
                break
        if replacement_index is None:
            merged.append(local_flag)
        else:
            merged.append(llm_flags[replacement_index])
            used_llm_indices.add(replacement_index)
    for index, llm_flag in enumerate(llm_flags):
        if index not in used_llm_indices:
            merged.append(llm_flag)

    by_dimension: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for flag in merged:
        by_dimension[flag["dimension"]].append(flag)
    llm_signatures = {
        (
            item["dimension"],
            tuple(item["related_event_ids"]),
            item["title"],
            item["occurrence_time"],
        )
        for item in llm_flags
    }
    final_flags: list[dict[str, Any]] = []
    for dimension in dimensions:
        selected = _cap_flags(
            by_dimension.get(dimension["id"], []),
            per_dimension_limit,
        )
        for flag in selected:
            flag = dict(flag)
            related = ",".join(flag["related_event_ids"])
            digest_source = (
                f"{flag['dimension']}|{related}|{flag['title']}|{flag['occurrence_time']}"
            )
            digest = hashlib.sha1(digest_source.encode("utf-8")).hexdigest()[:10].upper()
            code = dimension_codes.get(flag["dimension"], "GEN")
            flag["flag_id"] = f"RF_{code}_{digest}"
            final_flags.append(flag)
    final_flags.sort(
        key=lambda item: (
            SEVERITY_RANK.get(item["severity"], 9),
            -float(dimensions_map_weight(dimensions, item["dimension"])),
            item["occurrence_time"],
            item["flag_id"],
        )
    )
    llm_count = sum(
        1
        for flag in final_flags
        if (
            flag["dimension"],
            tuple(flag["related_event_ids"]),
            flag["title"],
            flag["occurrence_time"],
        )
        in llm_signatures
    )
    return final_flags, llm_count


def dimensions_map_weight(dimensions: list[dict[str, Any]], dimension_id: str) -> float:
    for dimension in dimensions:
        if dimension["id"] == dimension_id:
            return float(dimension["severity_weight"])
    return 1.0


def _build_report(
    *,
    case_dir: Path,
    events: list[dict[str, Any]],
    dimensions_payload: dict[str, Any],
    lexicon: dict[str, Any],
    config: LLMConfig,
    log_callback: Callable[[str], None],
) -> tuple[dict[str, Any], DetectiveSummary]:
    dimensions = dimensions_payload["dimensions"]
    thresholds = dimensions_payload["thresholds"]
    heat_by_event = _calculate_event_heat(events, lexicon)
    monthly_radar, monthly_rows = _compute_monthly_radar(events, heat_by_event, thresholds)
    local_flags, silence_breaks = _detect_local_flags(
        case_dir=case_dir,
        events=events,
        heat_by_event=heat_by_event,
        monthly_radar=monthly_radar,
        thresholds=thresholds,
        lexicon=lexicon,
    )
    hot_windows = _compute_hot_windows(
        monthly_rows,
        monthly_radar,
        local_flags,
        thresholds,
    )
    raw_paths = _collect_raw_paths(case_dir)
    per_dimension_limit = int(thresholds["max_flags_per_dimension"])
    llm_message = ""
    llm_warnings: list[str] = []
    llm_flags: list[dict[str, Any]] = []
    successful_calls = 0
    engine_mode = "local_only"

    if not config.configured:
        llm_message = (
            "未配置 LLM_API_KEY，已仅使用本地规则与统计雷达。"
            "可在项目根目录创建 .env（参考 rules/llm.env.example），"
            "或设置 LLM_API_KEY、LLM_BASE_URL、LLM_MODEL 后重新运行 [3]。"
        )
    elif events:
        llm_flags, llm_warnings, successful_calls = _run_llm_windows(
            config=config,
            case_dir=case_dir,
            case_name=case_dir.name,
            events=events,
            heat_by_event=heat_by_event,
            hot_windows=hot_windows,
            dimensions=dimensions,
            thresholds=thresholds,
            local_flags=local_flags,
            raw_paths=raw_paths,
            log_callback=log_callback,
        )
        if successful_calls > 0:
            engine_mode = "hybrid"
            llm_message = (
                f"模型侦查成功完成 {successful_calls} 个批次，共返回 "
                f"{len(llm_flags)} 条有效线索；已与本地雷达合并。"
            )
        else:
            llm_message = "模型接口调用未成功，已保留本地统计雷达结果。"
    else:
        llm_message = "案件暂无事件，已跳过模型侦查。"

    final_flags, llm_flag_count = _merge_flags(
        local_flags,
        llm_flags,
        dimensions,
        per_dimension_limit,
    )
    flags_by_dimension = Counter(flag["dimension"] for flag in final_flags)
    severity_counts = Counter(flag["severity"] for flag in final_flags)
    dimension_rows = [
        {
            "id": dimension["id"],
            "code": dimension["code"],
            "name": dimension["name"],
            "english_name": dimension["english_name"],
            "description": dimension["description"],
            "severity_weight": dimension["severity_weight"],
            "color": dimension.get("color", "#596579"),
            "flag_count": flags_by_dimension.get(dimension["id"], 0),
        }
        for dimension in dimensions
    ]
    report = {
        "schema_version": REPORT_SCHEMA_VERSION,
        "case_name": case_dir.name,
        "generated_at": _now_text(),
        "engine_mode": engine_mode,
        "llm": {
            "configured": config.configured,
            "model": config.model if config.configured else "",
            "base_url": config.base_url if config.configured else "",
            "successful_calls": successful_calls,
            "warning": "；".join(llm_warnings),
            "message": llm_message,
        },
        "guidance": "" if engine_mode == "hybrid" else llm_message,
        "thresholds": thresholds,
        "summary": {
            "total_events": len(events),
            "substantive_events": sum(
                1
                for event in events
                if _is_substantive(event, int(thresholds["minimum_substantive_chars"]))
            ),
            "flag_count": len(final_flags),
            "high_severity_count": severity_counts.get("high", 0),
            "medium_severity_count": severity_counts.get("medium", 0),
            "low_severity_count": severity_counts.get("low", 0),
            "silence_break_count": len(silence_breaks),
            "burst_count": len(monthly_radar["bursts"]),
            "hot_window_count": len(hot_windows),
        },
        "dimensions": dimension_rows,
        "local_radar": {
            **monthly_radar,
            "silence_breaks": silence_breaks,
            "event_heat": heat_by_event,
            "hot_windows": hot_windows,
            "raw_file_count": len(raw_paths),
        },
        "flags": final_flags,
    }
    summary = DetectiveSummary(
        engine_mode=engine_mode,
        total_events=len(events),
        local_flag_count=len(local_flags),
        llm_flag_count=llm_flag_count,
        final_flag_count=len(final_flags),
        high_heat_window_count=len(hot_windows),
        output_path=case_dir / STRUCTURED_DIR_NAME / RED_FLAGS_FILENAME,
        message=llm_message,
    )
    return report, summary


def run_detective(
    case_dir: Path,
    *,
    log_callback: Callable[[str], None] = print,
    allow_llm: bool = True,
    config_override: LLMConfig | None = None,
) -> DetectiveSummary:
    """执行双引擎侦查并原子写出 red_flags.json。"""

    case_dir = case_dir.resolve()
    events_path = case_dir / STRUCTURED_DIR_NAME / EVENTS_NAME
    if not events_path.exists():
        raise DetectiveError("案件缺少 events_master.jsonl，请先完成阶段一清洗。")
    try:
        events = load_events(events_path)
        events, _links, _state = apply_workbench_state(case_dir, events)
    except (PipelineError, WorkbenchStateError) as exc:
        raise DetectiveError(str(exc)) from exc
    dimensions_payload, lexicon = load_rule_bundle(APP_ROOT)
    config = config_override or load_llm_config(APP_ROOT, case_dir)
    if not allow_llm:
        config = LLMConfig(
            api_key="",
            base_url=config.base_url,
            model=config.model,
            timeout=config.timeout,
            max_windows=config.max_windows,
            batch_chars=config.batch_chars,
        )

    log_callback(
        f"本地规则初筛：读取 {len(events)} 条事件，"
        f"静默阈值 {dimensions_payload['thresholds']['silence_days']} 天，"
        f"爆发阈值 {dimensions_payload['thresholds']['burst_multiplier']} 倍月均。"
    )
    report, summary = _build_report(
        case_dir=case_dir,
        events=events,
        dimensions_payload=dimensions_payload,
        lexicon=lexicon,
        config=config,
        log_callback=log_callback,
    )
    try:
        atomic_write_json(summary.output_path, report)
    except OSError as exc:
        raise DetectiveError("red_flags.json 写入失败，请检查磁盘空间与目录权限。") from exc
    log_callback(
        f"侦查完成：模式 {summary.engine_mode}，本地初筛线索 {summary.local_flag_count} 条，"
        f"模型有效替换/新增 {summary.llm_flag_count} 条，最终病灶 {summary.final_flag_count} 条。"
    )
    log_callback(summary.message)
    log_callback(f"侦查报告：{summary.output_path}")
    return summary


def _print_help() -> None:
    print("双引擎法律病灶侦查器")
    print("用法：python src/03_anomaly_detective.py --case 案件名称或路径 [--local-only]")
    print("本地规则零 Token 先行；配置 LLM_API_KEY 后自动扫描高热度窗口。")


def main(arguments: list[str] | None = None) -> int:
    received = sys.argv[1:] if arguments is None else arguments
    if received in (["-h"], ["--help"]):
        _print_help()
        return 0
    allow_llm = True
    cleaned = [item for item in received if item != "--local-only"]
    if "--local-only" in received:
        allow_llm = False
    if len(cleaned) != 2 or cleaned[0] != "--case":
        print("参数不正确。请使用 --case 指定案件，可使用 --local-only 禁用模型。", file=sys.stderr)
        return 2
    named_case = CASES_ROOT / cleaned[1]
    case_path = named_case if named_case.exists() else Path(cleaned[1]).expanduser()
    if not case_path.is_dir():
        print(f"未找到案件工作区：{cleaned[1]}", file=sys.stderr)
        return 1
    try:
        run_detective(case_path.resolve(), allow_llm=allow_llm)
    except (DetectiveError, PipelineError, WorkbenchStateError, OSError) as exc:
        print(f"侦查失败：{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
