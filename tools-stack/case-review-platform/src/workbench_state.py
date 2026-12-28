"""阶段二人工状态层：批注、星标与手动关联的校验、合并和持久化。"""

from __future__ import annotations

import copy
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from .utils import (
    CACHE_DIR_NAME,
    STRUCTURED_DIR_NAME,
    atomic_write_json,
    atomic_write_jsonl,
    normalize_relative_path,
)

STATE_FILENAME = "workbench_state.json"
MANUAL_LINKS_FILENAME = "manual_links.json"
STATE_SCHEMA_VERSION = 1
EVENT_ID_RE = re.compile(r"^EV_\d{8}_\d+$")


class WorkbenchStateError(RuntimeError):
    """人工状态文件损坏或结构非法时必须停止写入。"""


def iso_now() -> str:
    return datetime.now().astimezone().replace(microsecond=0).isoformat()


def _state_path(case_dir: Path) -> Path:
    return case_dir / STRUCTURED_DIR_NAME / STATE_FILENAME


def _links_path(case_dir: Path) -> Path:
    return case_dir / STRUCTURED_DIR_NAME / MANUAL_LINKS_FILENAME


def _validate_links(raw_links: Any, source: str) -> list[dict[str, str]]:
    if not isinstance(raw_links, list):
        raise WorkbenchStateError(f"{source} 中的 manual_links 必须是数组。")
    normalized_links: list[dict[str, str]] = []
    seen_ids: set[str] = set()
    for index, raw_link in enumerate(raw_links, start=1):
        if not isinstance(raw_link, dict):
            raise WorkbenchStateError(f"{source} 第 {index} 条手动关联不是对象。")
        link_id = raw_link.get("link_id")
        event_id = raw_link.get("event_id")
        relative_path = raw_link.get("relative_path")
        if not isinstance(link_id, str) or not link_id.strip():
            raise WorkbenchStateError(f"{source} 第 {index} 条手动关联缺少 link_id。")
        if not isinstance(event_id, str) or EVENT_ID_RE.fullmatch(event_id) is None:
            raise WorkbenchStateError(f"{source} 第 {index} 条手动关联的 event_id 不合法。")
        if not isinstance(relative_path, str):
            raise WorkbenchStateError(f"{source} 第 {index} 条手动关联缺少 relative_path。")
        try:
            normalized_path = normalize_relative_path(relative_path)
        except ValueError as exc:
            raise WorkbenchStateError(f"{source} 第 {index} 条关联路径越界。") from exc
        if not normalized_path.startswith("./01_raw_evidence/"):
            raise WorkbenchStateError(f"{source} 第 {index} 条关联必须指向原始证据目录。")
        if link_id in seen_ids:
            raise WorkbenchStateError(f"{source} 中存在重复 link_id：{link_id}")
        seen_ids.add(link_id)
        fields: dict[str, str] = {
            "link_id": link_id.strip(),
            "event_id": event_id,
            "relative_path": normalized_path,
            "location": "",
            "label": "",
            "note": "",
            "created_at": "",
        }
        for field_name in ("location", "label", "note", "created_at"):
            value = raw_link.get(field_name, "")
            if not isinstance(value, str):
                raise WorkbenchStateError(
                    f"{source} 第 {index} 条手动关联的 {field_name} 必须是字符串。"
                )
            fields[field_name] = value
        normalized_links.append(fields)
    return normalized_links


def normalize_workbench_state(payload: Any) -> dict[str, Any]:
    """校验从浏览器导出或保存的状态 JSON。"""

    if not isinstance(payload, dict):
        raise WorkbenchStateError("工作台状态文件必须是 JSON 对象。")
    raw_events = payload.get("events", {})
    if not isinstance(raw_events, dict):
        raise WorkbenchStateError("工作台状态文件中的 events 必须是对象。")
    normalized_events: dict[str, dict[str, Any]] = {}
    for event_id, raw_override in raw_events.items():
        if not isinstance(event_id, str) or EVENT_ID_RE.fullmatch(event_id) is None:
            raise WorkbenchStateError(f"工作台状态中存在不合法的 event_id：{event_id}")
        if not isinstance(raw_override, dict):
            raise WorkbenchStateError(f"工作台状态中 {event_id} 的批注结构不正确。")
        manual_star = raw_override.get("manual_star", False)
        manual_note = raw_override.get("manual_note", "")
        if not isinstance(manual_star, bool):
            raise WorkbenchStateError(f"工作台状态中 {event_id} 的 manual_star 必须是布尔值。")
        if not isinstance(manual_note, str):
            raise WorkbenchStateError(f"工作台状态中 {event_id} 的 manual_note 必须是字符串。")
        normalized_events[event_id] = {
            "manual_star": manual_star,
            "manual_note": manual_note,
        }
    links = _validate_links(payload.get("manual_links", []), "工作台状态文件")
    saved_at = payload.get("saved_at", "")
    case_name = payload.get("case_name", "")
    if not isinstance(saved_at, str) or not isinstance(case_name, str):
        raise WorkbenchStateError("工作台状态文件的 saved_at 或 case_name 类型不正确。")
    return {
        "schema_version": STATE_SCHEMA_VERSION,
        "case_name": case_name,
        "saved_at": saved_at,
        "events": normalized_events,
        "manual_links": links,
    }


def load_workbench_state(case_dir: Path) -> dict[str, Any] | None:
    """读取阶段二工作台状态；不存在返回 None，损坏则停止处理。"""

    path = _state_path(case_dir)
    if not path.exists():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise WorkbenchStateError(
            "workbench_state.json 无法读取或格式损坏，已停止处理以保护人工批注。"
        ) from exc
    return normalize_workbench_state(payload)


def load_manual_links_file(case_dir: Path) -> list[dict[str, str]]:
    path = _links_path(case_dir)
    if not path.exists():
        return []
    try:
        payload = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise WorkbenchStateError(
            "manual_links.json 无法读取或格式损坏，已停止处理以保护手动关联。"
        ) from exc
    if isinstance(payload, dict):
        raw_links = payload.get("links", [])
    else:
        raise WorkbenchStateError("manual_links.json 必须是包含 links 数组的对象。")
    return _validate_links(raw_links, "manual_links.json")


def write_manual_links_file(case_dir: Path, links: list[dict[str, str]]) -> None:
    normalized_links = _validate_links(links, "手动关联列表")
    payload = {
        "schema_version": STATE_SCHEMA_VERSION,
        "updated_at": iso_now(),
        "links": normalized_links,
    }
    try:
        atomic_write_json(_links_path(case_dir), payload)
    except OSError as exc:
        raise WorkbenchStateError("manual_links.json 写入失败，请检查磁盘空间与目录权限。") from exc


def write_workbench_state_file(
    case_dir: Path,
    events: list[dict[str, Any]],
    links: list[dict[str, str]],
    saved_at: str,
) -> dict[str, Any]:
    """写出所有事件的当前人工标记和关联，便于浏览器继续导入或直接保存。"""

    normalized_links = _validate_links(links, "工作台状态")
    state = {
        "schema_version": STATE_SCHEMA_VERSION,
        "case_name": case_dir.name,
        "saved_at": saved_at or iso_now(),
        "events": {
            event["event_id"]: {
                "manual_star": event["manual_star"],
                "manual_note": event["manual_note"],
            }
            for event in events
        },
        "manual_links": normalized_links,
    }
    try:
        atomic_write_json(_state_path(case_dir), state)
    except OSError as exc:
        raise WorkbenchStateError(
            "workbench_state.json 写入失败，请检查磁盘空间与目录权限。"
        ) from exc
    return state


def apply_workbench_state(
    case_dir: Path,
    events: list[dict[str, Any]],
    *,
    create_baseline: bool = False,
) -> tuple[list[dict[str, Any]], list[dict[str, str]], dict[str, Any]]:
    """将已保存的工作台状态合并到事件，并同步人工关联文件。"""

    updated_events = copy.deepcopy(events)
    state = load_workbench_state(case_dir)
    file_links = load_manual_links_file(case_dir)
    if state is None:
        links = file_links
        saved_at = ""
        if create_baseline:
            state = write_workbench_state_file(case_dir, updated_events, links, saved_at)
            saved_at = state["saved_at"]
        return updated_events, links, {"state_loaded": state is not None, "saved_at": saved_at}

    changed_events = False
    event_by_id = {event["event_id"]: event for event in updated_events}
    for event_id, override in state["events"].items():
        event = event_by_id.get(event_id)
        if event is None:
            continue
        if event["manual_star"] != override["manual_star"]:
            event["manual_star"] = override["manual_star"]
            changed_events = True
        if event["manual_note"] != override["manual_note"]:
            event["manual_note"] = override["manual_note"]
            changed_events = True

    links = state["manual_links"]
    if file_links != links:
        write_manual_links_file(case_dir, links)
    if changed_events:
        try:
            atomic_write_jsonl(
                case_dir / STRUCTURED_DIR_NAME / "events_master.jsonl",
                updated_events,
            )
        except OSError as exc:
            raise WorkbenchStateError(
                "人工状态写回 events_master.jsonl 失败，请检查目录权限与磁盘空间。"
            ) from exc
    if create_baseline:
        state = write_workbench_state_file(
            case_dir,
            updated_events,
            links,
            state["saved_at"],
        )
    return updated_events, links, {
        "state_loaded": True,
        "saved_at": state["saved_at"],
    }


def clean_cache_reference(path_value: str) -> bool:
    """供打包器判断某个预览路径是否位于临时缓存。"""

    normalized = path_value.replace("\\", "/")
    return normalized.startswith(f"./{CACHE_DIR_NAME}/")
