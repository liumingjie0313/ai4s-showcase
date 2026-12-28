"""阶段一流水线：增量解析、事件合并、人工标记迁移与案件统计。"""

from __future__ import annotations

import copy
import importlib.util
import json
import os
import re
import sys
from collections import Counter, defaultdict, deque
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from types import ModuleType
from typing import Any, Callable

from .multimodal_engine import ParseError, parse_file
from .utils import (
    CASES_ROOT,
    EVENTS_NAME,
    MANIFEST_NAME,
    RAW_DIR_NAME,
    STRUCTURED_DIR_NAME,
    atomic_write_jsonl,
    is_system_junk_name,
    isolated_temp_environment,
    sha256_file,
)
from .workbench_state import WorkbenchStateError, apply_workbench_state

EVENT_KEYS = (
    "event_id",
    "timestamp",
    "time_precision",
    "source_type",
    "speaker_or_author",
    "content",
    "jump_anchor",
    "manual_star",
    "manual_note",
)
ANCHOR_KEYS = ("relative_path", "location", "preview_image")
VALID_PRECISIONS = {"exact", "date_only", "file_mtime"}
VALID_SOURCE_TYPES = {
    "chat_docx",
    "pdf",
    "image_ocr",
    "video_ocr",
    "audio",
    "other",
}
EVENT_ID_PATTERN = re.compile(r"^EV_(\d{8})_(\d+)$")

_INGEST_MODULE: ModuleType | None = None


class PipelineError(RuntimeError):
    """带中文提示的流水线级错误。"""


def _write_events_atomic(events_path: Path, events: list[dict[str, Any]]) -> None:
    try:
        atomic_write_jsonl(events_path, events)
    except OSError as exc:
        raise PipelineError(
            "events_master.jsonl 写入失败，请检查磁盘空间与结构化目录权限。"
        ) from exc


@dataclass
class ProcessSummary:
    """一次增量清洗的简要统计。"""

    queue_count: int
    unchanged_count: int
    processed_files: int = 0
    skipped_files: int = 0
    failed_files: int = 0
    newly_written_events: int = 0
    total_events: int = 0
    warnings: list[str] = field(default_factory=list)


@dataclass
class CaseStatistics:
    """菜单概览与自检共用的只读统计结果。"""

    case_name: str
    total_events: int
    earliest_timestamp: str
    latest_timestamp: str
    extension_counts: dict[str, int]
    pending_time_count: int
    precision_counts: dict[str, int]
    source_counts: dict[str, int]


def load_ingest_stage() -> ModuleType:
    """加载数字开头的摄取脚本，同时让其相对导入归属 src 包。"""

    global _INGEST_MODULE
    if _INGEST_MODULE is not None:
        return _INGEST_MODULE
    script_path = Path(__file__).resolve().parent / "01_ingest_and_clean.py"
    module_name = "src.ingest_stage_impl"
    spec = importlib.util.spec_from_file_location(module_name, script_path)
    if spec is None or spec.loader is None:
        raise PipelineError("无法载入增量摄取模块，请检查安装文件是否完整。")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    _INGEST_MODULE = module
    return module


def initialize_example_case(cases_root: Path = CASES_ROOT) -> Path:
    """启动时幂等初始化标准示例案件，不覆盖已有案件数据。"""

    stage = load_ingest_stage()
    example_case = cases_root / "示例测试案件"
    if example_case.is_symlink():
        raise PipelineError("示例测试案件目录不能是符号链接。")
    if not example_case.exists():
        stage.create_case_workspace(cases_root, "示例测试案件")
    else:
        stage.ensure_case_structure(example_case)
    return example_case


def _validate_event_record(raw_event: Any, source: str) -> dict[str, Any]:
    if not isinstance(raw_event, dict):
        raise PipelineError(f"{source} 不是 JSON 对象，已停止处理以保护历史事件。")
    missing = [key for key in EVENT_KEYS if key not in raw_event]
    extra = [key for key in raw_event if key not in EVENT_KEYS]
    if missing:
        raise PipelineError(f"{source} 缺少字段：{', '.join(missing)}。")
    if extra:
        raise PipelineError(f"{source} 含有结构外字段：{', '.join(extra)}。")

    event_id = raw_event["event_id"]
    if not isinstance(event_id, str) or EVENT_ID_PATTERN.fullmatch(event_id) is None:
        raise PipelineError(f"{source} 的 event_id 格式不正确。")
    timestamp = raw_event["timestamp"]
    try:
        parsed_time = datetime.strptime(timestamp, "%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError) as exc:
        raise PipelineError(f"{source} 的 timestamp 格式不正确。") from exc
    normalized_time = parsed_time.strftime("%Y-%m-%d %H:%M:%S")
    if normalized_time != timestamp:
        raise PipelineError(f"{source} 的 timestamp 未使用标准两位月日时分秒格式。")
    precision = raw_event["time_precision"]
    if precision not in VALID_PRECISIONS:
        raise PipelineError(f"{source} 的 time_precision 不在允许范围内。")
    source_type = raw_event["source_type"]
    if source_type not in VALID_SOURCE_TYPES:
        raise PipelineError(f"{source} 的 source_type 不在允许范围内。")

    speaker = raw_event["speaker_or_author"]
    content = raw_event["content"]
    note = raw_event["manual_note"]
    star = raw_event["manual_star"]
    if not isinstance(speaker, str) or not isinstance(content, str) or not isinstance(note, str):
        raise PipelineError(f"{source} 的文本字段类型不正确。")
    if not isinstance(star, bool):
        raise PipelineError(f"{source} 的 manual_star 必须是 true 或 false。")
    anchor = raw_event["jump_anchor"]
    if not isinstance(anchor, dict) or any(key not in anchor for key in ANCHOR_KEYS):
        raise PipelineError(f"{source} 的 jump_anchor 结构不正确。")
    if any(key not in ANCHOR_KEYS for key in anchor):
        raise PipelineError(f"{source} 的 jump_anchor 含有结构外字段。")
    if any(not isinstance(anchor[key], str) for key in ANCHOR_KEYS):
        raise PipelineError(f"{source} 的 jump_anchor 字段必须为字符串。")
    if not anchor["relative_path"].startswith("./01_raw_evidence/"):
        raise PipelineError(f"{source} 的 jump_anchor.relative_path 指向原始证据目录之外。")

    return {key: copy.deepcopy(raw_event[key]) for key in EVENT_KEYS}


def load_events(events_path: Path) -> list[dict[str, Any]]:
    """严格读取统一时间轴；发现坏行时停止写入，避免丢弃历史记录。"""

    if not events_path.exists():
        return []
    events: list[dict[str, Any]] = []
    try:
        content = events_path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError) as exc:
        raise PipelineError("events_master.jsonl 无法以 UTF-8 读取，已停止处理。") from exc
    for line_number, line in enumerate(content.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            raw_event = json.loads(line)
        except json.JSONDecodeError as exc:
            raise PipelineError(
                f"events_master.jsonl 第 {line_number} 行不是合法 JSON，"
                "为避免丢失历史记录已停止写入。"
            ) from exc
        events.append(
            _validate_event_record(raw_event, f"events_master.jsonl 第 {line_number} 行")
        )
    return events


def _exact_event_signature(event: dict[str, Any]) -> str:
    anchor = event["jump_anchor"]
    signature_fields = [
        anchor["relative_path"],
        anchor["location"],
        event["timestamp"],
        event["time_precision"],
        event["source_type"],
        event["speaker_or_author"],
        event["content"],
    ]
    return json.dumps(signature_fields, ensure_ascii=False, separators=(",", ":"))


def _anchor_signature(event: dict[str, Any]) -> str:
    anchor = event["jump_anchor"]
    signature_fields = [
        anchor["relative_path"],
        anchor["location"],
        event["timestamp"],
        event["source_type"],
        event["speaker_or_author"],
    ]
    return json.dumps(signature_fields, ensure_ascii=False, separators=(",", ":"))


def _carry_old_metadata(
    old_source_events: list[dict[str, Any]],
    new_events: list[dict[str, Any]],
) -> None:
    """先精确匹配，再为剩余已标记事件按相同锚点迁移编号、星标和备注。"""

    exact_queues: dict[str, deque[dict[str, Any]]] = defaultdict(deque)
    marked_anchor_queues: dict[str, deque[dict[str, Any]]] = defaultdict(deque)
    for old_event in old_source_events:
        exact_queues[_exact_event_signature(old_event)].append(old_event)
        if old_event["manual_star"] or old_event["manual_note"]:
            marked_anchor_queues[_anchor_signature(old_event)].append(old_event)

    used_old_ids: set[int] = set()
    for new_event in new_events:
        queue = exact_queues.get(_exact_event_signature(new_event))
        while queue and id(queue[0]) in used_old_ids:
            queue.popleft()
        if queue:
            matched = queue.popleft()
            new_event["event_id"] = matched["event_id"]
            new_event["manual_star"] = matched["manual_star"]
            new_event["manual_note"] = matched["manual_note"]
            used_old_ids.add(id(matched))

    for new_event in new_events:
        if new_event["event_id"]:
            continue
        queue = marked_anchor_queues.get(_anchor_signature(new_event))
        while queue and id(queue[0]) in used_old_ids:
            queue.popleft()
        if queue:
            matched = queue.popleft()
            new_event["event_id"] = matched["event_id"]
            new_event["manual_star"] = matched["manual_star"]
            new_event["manual_note"] = matched["manual_note"]
            used_old_ids.add(id(matched))


def _event_sort_key(event: dict[str, Any]) -> tuple[str, str, str, str, str]:
    anchor = event["jump_anchor"]
    return (
        event["timestamp"],
        anchor["relative_path"].casefold(),
        anchor["location"].casefold(),
        event["source_type"],
        event["speaker_or_author"].casefold(),
    )


def _assign_missing_event_ids(
    events: list[dict[str, Any]],
    all_historical_events: list[dict[str, Any]],
) -> None:
    """按时间顺序为新增事件分配 EV_YYYYMMDD_序号，并避免与历史编号碰撞。"""

    used_ids: set[str] = set()
    max_sequence: dict[str, int] = defaultdict(int)
    for historical_event in all_historical_events:
        event_id = historical_event["event_id"]
        used_ids.add(event_id)
        matched = EVENT_ID_PATTERN.fullmatch(event_id)
        if matched is not None:
            date_key, sequence_text = matched.groups()
            max_sequence[date_key] = max(max_sequence[date_key], int(sequence_text))
    for event in events:
        used_ids.add(event["event_id"])

    for event in events:
        if event["event_id"]:
            continue
        date_key = event["timestamp"][:10].replace("-", "")
        sequence = max_sequence[date_key] + 1
        candidate_id = f"EV_{date_key}_{sequence:04d}"
        while candidate_id in used_ids:
            sequence += 1
            candidate_id = f"EV_{date_key}_{sequence:04d}"
        event["event_id"] = candidate_id
        used_ids.add(candidate_id)
        max_sequence[date_key] = sequence


def _refresh_manifest_record(
    *,
    candidate: Any,
    status: str,
    message: str,
    event_count: int,
    processed_at: str,
) -> dict[str, Any]:
    return {
        "sha256": candidate.sha256,
        "size_bytes": candidate.size_bytes,
        "mtime_ns": candidate.mtime_ns,
        "processed_at": processed_at,
        "status": status,
        "message": message,
        "event_count": event_count,
    }


def process_case(
    case_dir: Path,
    log_callback: Callable[[str], None] = print,
) -> ProcessSummary:
    """执行一次增量扫描与解析，仅替换成功解析且在本次变化的来源事件。"""

    stage = load_ingest_stage()
    case_dir = case_dir.resolve()
    try:
        scan_result = stage.scan_case(case_dir)
    except stage.IngestError as exc:
        raise PipelineError(str(exc)) from exc

    structured_dir = case_dir / STRUCTURED_DIR_NAME
    events_path = structured_dir / EVENTS_NAME
    manifest_path = structured_dir / MANIFEST_NAME
    old_events = load_events(events_path)
    try:
        old_events, _manual_links, _state_meta = apply_workbench_state(
            case_dir,
            old_events,
        )
    except WorkbenchStateError as exc:
        raise PipelineError(str(exc)) from exc
    summary = ProcessSummary(
        queue_count=len(scan_result.queue),
        unchanged_count=scan_result.unchanged_count,
        warnings=list(scan_result.warnings),
        total_events=len(old_events),
    )
    log_callback(
        f"扫描完成：原始材料 {len(scan_result.all_files)} 个，"
        f"已是最新 {scan_result.unchanged_count} 个，待处理 {len(scan_result.queue)} 个。"
    )
    log_callback(f"已忽略系统垃圾文件 {scan_result.ignored_junk_count} 个。")
    for warning in scan_result.warnings:
        log_callback(f"提示：{warning}")

    manifest = scan_result.manifest
    manifest_files: dict[str, Any] = manifest["files"]
    if not scan_result.queue:
        sorted_events = sorted(old_events, key=_event_sort_key)
        _assign_missing_event_ids(sorted_events, old_events)
        if sorted_events != old_events:
            _write_events_atomic(events_path, sorted_events)
        summary.total_events = len(sorted_events)
        log_callback("没有新增或变更材料，历史事件与人工标记保持不变。")
        return summary

    old_events_by_source: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for event in old_events:
        old_events_by_source[event["jump_anchor"]["relative_path"]].append(event)

    successfully_processed_sources: set[str] = set()
    replacement_events_by_source: dict[str, list[dict[str, Any]]] = {}

    for position, candidate in enumerate(scan_result.queue, start=1):
        prefix = f"[{position}/{len(scan_result.queue)}] {candidate.relative_path}"
        try:
            with isolated_temp_environment(case_dir):
                outcome = parse_file(candidate.path, case_dir, candidate.sha256)
            hash_after_parse = sha256_file(candidate.path)
        except (ParseError, OSError, ValueError) as exc:
            error_message = (
                str(exc)
                if isinstance(exc, (ParseError, ValueError))
                else "原始文件在解析期间不可读取。"
            )
            manifest_files[candidate.relative_path] = _refresh_manifest_record(
                candidate=candidate,
                status="failed",
                message=error_message,
                event_count=len(old_events_by_source.get(candidate.relative_path, [])),
                processed_at=stage.now_text(),
            )
            summary.failed_files += 1
            log_callback(f"{prefix}：处理失败。{error_message} 已保留旧事件，下次扫描会重试。")
            continue

        if hash_after_parse != candidate.sha256:
            error_message = "原始文件在解析期间发生变化，本次结果已放弃。"
            manifest_files[candidate.relative_path] = _refresh_manifest_record(
                candidate=candidate,
                status="failed",
                message=error_message,
                event_count=len(old_events_by_source.get(candidate.relative_path, [])),
                processed_at=stage.now_text(),
            )
            summary.failed_files += 1
            log_callback(f"{prefix}：{error_message} 已保留旧事件，下次扫描会重试。")
            continue

        manifest_files[candidate.relative_path] = _refresh_manifest_record(
            candidate=candidate,
            status=outcome.status,
            message=outcome.message,
            event_count=len(outcome.events),
            processed_at=stage.now_text(),
        )
        if outcome.status == "processed":
            new_events = copy.deepcopy(outcome.events)
            _carry_old_metadata(
                old_events_by_source.get(candidate.relative_path, []),
                new_events,
            )
            replacement_events_by_source[candidate.relative_path] = new_events
            successfully_processed_sources.add(candidate.relative_path)
            summary.processed_files += 1
            summary.newly_written_events += len(new_events)
            log_callback(f"{prefix}：{outcome.message}")
        else:
            summary.skipped_files += 1
            log_callback(f"{prefix}：{outcome.message}")

    combined_events: list[dict[str, Any]] = [
        copy.deepcopy(event)
        for event in old_events
        if event["jump_anchor"]["relative_path"] not in successfully_processed_sources
    ]
    for candidate in scan_result.queue:
        if candidate.relative_path in replacement_events_by_source:
            combined_events.extend(replacement_events_by_source[candidate.relative_path])

    combined_events.sort(key=_event_sort_key)
    _assign_missing_event_ids(combined_events, old_events)
    _write_events_atomic(events_path, combined_events)
    try:
        stage.save_manifest(manifest_path, manifest)
    except (stage.IngestError, OSError) as exc:
        raise PipelineError(str(exc)) from exc

    summary.total_events = len(combined_events)
    log_callback(
        f"清洗汇总：成功 {summary.processed_files} 个，跳过 {summary.skipped_files} 个，"
        f"失败 {summary.failed_files} 个；时间轴现有 {summary.total_events} 条事件。"
    )
    return summary


def _count_current_raw_extensions(case_dir: Path) -> dict[str, int]:
    raw_root = case_dir / RAW_DIR_NAME
    counts: Counter[str] = Counter()
    if not raw_root.is_dir() or raw_root.is_symlink():
        return {}
    for current_root, directories, filenames in os.walk(raw_root, followlinks=False):
        directories[:] = sorted(
            [
                name
                for name in directories
                if not is_system_junk_name(name)
                and not (Path(current_root) / name).is_symlink()
            ],
            key=str.casefold,
        )
        for filename in sorted(filenames, key=str.casefold):
            if is_system_junk_name(filename):
                continue
            file_path = Path(current_root) / filename
            if file_path.is_symlink():
                continue
            extension = file_path.suffix.casefold() or "无扩展名"
            counts[extension] += 1
    return dict(sorted(counts.items(), key=lambda item: (-item[1], item[0].casefold())))


def collect_case_statistics(case_dir: Path) -> CaseStatistics:
    """基于实际原始文件和当前时间轴生成概览。"""

    case_dir = case_dir.resolve()
    if not case_dir.is_dir():
        raise PipelineError(f"案件目录不存在：{case_dir}")
    events = load_events(case_dir / STRUCTURED_DIR_NAME / EVENTS_NAME)
    extension_counts = _count_current_raw_extensions(case_dir)
    precision_counts = Counter(event["time_precision"] for event in events)
    source_counts = Counter(event["source_type"] for event in events)
    timestamps = [event["timestamp"] for event in events]
    return CaseStatistics(
        case_name=case_dir.name,
        total_events=len(events),
        earliest_timestamp=min(timestamps) if timestamps else "暂无",
        latest_timestamp=max(timestamps) if timestamps else "暂无",
        extension_counts=extension_counts,
        pending_time_count=sum(1 for event in events if event["time_precision"] != "exact"),
        precision_counts=dict(sorted(precision_counts.items())),
        source_counts=dict(sorted(source_counts.items())),
    )


def render_statistics(statistics: CaseStatistics) -> str:
    """将统计对象整理为适合中文终端阅读的文本。"""

    lines = [
        f"案件名称：{statistics.case_name}",
        f"事件总数：{statistics.total_events} 条",
        f"时间跨度：{statistics.earliest_timestamp} 至 {statistics.latest_timestamp}",
        f"时间待核实：{statistics.pending_time_count} 条（日期级或文件修改时间）",
    ]
    if statistics.extension_counts:
        extension_text = "、".join(
            f"{extension.upper() if extension.startswith('.') else extension} {count} 个"
            for extension, count in statistics.extension_counts.items()
        )
        lines.append(f"原始文件格式：{extension_text}")
    else:
        lines.append("原始文件格式：暂无原始材料")
    if statistics.precision_counts:
        precision_text = "、".join(
            f"{label} {statistics.precision_counts.get(key, 0)} 条"
            for key, label in (
                ("exact", "精确时间"),
                ("date_only", "仅日期"),
                ("file_mtime", "文件修改时间"),
            )
        )
        lines.append(f"时间精度分布：{precision_text}")
    if statistics.source_counts:
        source_text = "、".join(
            f"{source_type} {count} 条"
            for source_type, count in statistics.source_counts.items()
        )
        lines.append(f"事件来源分布：{source_text}")
    return "\n".join(lines)
