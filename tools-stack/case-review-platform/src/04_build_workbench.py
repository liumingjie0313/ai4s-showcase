"""阶段二单文件 HTML 工作台生成器与精简交付包打包器。"""

from __future__ import annotations

import html
import importlib.util
import json
import os
import shutil
import sys
import zipfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from types import ModuleType
from typing import Any, Callable

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from src.pipeline import PipelineError, load_events
    from src.utils import (
        APP_ROOT,
        CACHE_DIR_NAME,
        CASES_ROOT,
        EVENTS_NAME,
        RAW_DIR_NAME,
        STRUCTURED_DIR_NAME,
        atomic_write_text,
        is_system_junk_name,
        normalize_relative_path,
        safe_component,
        to_posix_relative,
    )
    from src.workbench_state import (
        WorkbenchStateError,
        apply_workbench_state,
    )
    from src.workbench_template import HTML_TEMPLATE
else:
    from .pipeline import PipelineError, load_events
    from .utils import (
        APP_ROOT,
        CACHE_DIR_NAME,
        CASES_ROOT,
        EVENTS_NAME,
        RAW_DIR_NAME,
        STRUCTURED_DIR_NAME,
        atomic_write_text,
        is_system_junk_name,
        normalize_relative_path,
        safe_component,
        to_posix_relative,
    )
    from .workbench_state import (
        WorkbenchStateError,
        apply_workbench_state,
    )
    from .workbench_template import HTML_TEMPLATE

WORKBENCH_FILENAME = "案件侦查工作台.html"
RED_FLAGS_FILENAME = "red_flags.json"
DELIVERY_DIR_NAME = "交付包"
DATA_PLACEHOLDER = "__WORKBENCH_DATA_JSON__"
TITLE_PLACEHOLDER = "__CASE_TITLE__"


class WorkbenchError(RuntimeError):
    """工作台生成或交付打包失败时的中文错误。"""


@dataclass
class BuildSummary:
    html_path: Path
    event_count: int
    flag_count: int
    manual_link_count: int
    available_file_count: int
    used_local_detective: bool


@dataclass
class DeliverySummary:
    zip_path: Path
    html_path: Path
    included_raw_paths: list[str]
    skipped_raw_paths: list[str]
    fallback_all_events: bool
    archive_size: int


def _iso_now() -> str:
    return datetime.now().astimezone().replace(microsecond=0).isoformat()


def _load_dimensions_meta(app_root: Path) -> list[dict[str, Any]]:
    rules_path = app_root / "rules" / "red_flag_dimensions.json"
    try:
        payload = json.loads(rules_path.read_text(encoding="utf-8-sig"))
        dimensions = payload["dimensions"]
        if not isinstance(dimensions, list):
            raise TypeError
    except (OSError, UnicodeError, json.JSONDecodeError, KeyError, TypeError) as exc:
        raise WorkbenchError("病灶维度规则无法读取，请检查 rules/red_flag_dimensions.json。") from exc
    return [
        {
            "id": item["id"],
            "code": item.get("code", "GEN"),
            "name": item["name"],
            "english_name": item.get("english_name", ""),
            "description": item.get("description", ""),
            "severity_weight": item.get("severity_weight", 1.0),
            "color": item.get("color", "#596579"),
        }
        for item in dimensions
        if isinstance(item, dict) and isinstance(item.get("id"), str)
    ]


def _load_detective_module() -> ModuleType:
    module_name = "src.anomaly_detective_runtime"
    if module_name in sys.modules:
        return sys.modules[module_name]
    script_path = Path(__file__).resolve().parent / "03_anomaly_detective.py"
    spec = importlib.util.spec_from_file_location(module_name, script_path)
    if spec is None or spec.loader is None:
        raise WorkbenchError("无法载入双引擎侦查模块，请检查 src/03_anomaly_detective.py。")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


def _list_available_raw_files(case_dir: Path) -> list[dict[str, str]]:
    raw_root = case_dir / RAW_DIR_NAME
    files: list[dict[str, str]] = []
    if not raw_root.is_dir() or raw_root.is_symlink():
        return files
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
            if file_path.is_symlink() or not file_path.is_file():
                continue
            relative = to_posix_relative(file_path, case_dir)
            files.append(
                {
                    "relative_path": relative,
                    "name": filename,
                    "extension": file_path.suffix.casefold(),
                }
            )
    return files


def _load_red_flags(case_dir: Path) -> dict[str, Any]:
    path = case_dir / STRUCTURED_DIR_NAME / RED_FLAGS_FILENAME
    try:
        payload = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise WorkbenchError(
            "red_flags.json 无法读取或已损坏，请重新运行菜单 [3] 生成侦查报告。"
        ) from exc
    if not isinstance(payload, dict) or not isinstance(payload.get("flags"), list):
        raise WorkbenchError("red_flags.json 结构不正确，请重新运行菜单 [3]。")
    return payload


def _safe_json_for_html(payload: Any) -> str:
    serialized = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    return (
        serialized.replace("&", "\\u0026")
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def _render_html(payload: dict[str, Any], case_name: str) -> str:
    safe_data = _safe_json_for_html(payload)
    case_title = html.escape(case_name, quote=True)
    return (
        HTML_TEMPLATE.replace(TITLE_PLACEHOLDER, case_title)
        .replace(DATA_PLACEHOLDER, safe_data)
    )


def _build_payload(
    *,
    case_dir: Path,
    events: list[dict[str, Any]],
    links: list[dict[str, str]],
    state_meta: dict[str, Any],
    red_flags: dict[str, Any],
    available_files: list[dict[str, str]],
) -> dict[str, Any]:
    saved_at = state_meta.get("saved_at") or _iso_now()
    llm_info = red_flags.get("llm") if isinstance(red_flags.get("llm"), dict) else {}
    engine_message = str(llm_info.get("message") or red_flags.get("guidance") or "")
    return {
        "meta": {
            "schema_version": 1,
            "case_name": case_dir.name,
            "generated_at": _iso_now(),
            "engine_mode": red_flags.get("engine_mode", "not_run"),
            "engine_message": engine_message,
            "dimensions": red_flags.get("dimensions") or _load_dimensions_meta(APP_ROOT),
        },
        "events": events,
        "red_flags": red_flags.get("flags", []),
        "local_radar": red_flags.get("local_radar", {}),
        "thresholds": red_flags.get("thresholds", {}),
        "available_files": available_files,
        "initial_state": {
            "schema_version": 1,
            "case_name": case_dir.name,
            "saved_at": saved_at,
            "events": {
                event["event_id"]: {
                    "manual_star": event["manual_star"],
                    "manual_note": event["manual_note"],
                }
                for event in events
            },
            "manual_links": links,
        },
    }


def build_workbench(
    case_dir: Path,
    *,
    log_callback: Callable[[str], None] = print,
) -> BuildSummary:
    """合并人工状态、按需补跑本地初筛并生成单文件 HTML 工作台。"""

    case_dir = case_dir.resolve()
    events_path = case_dir / STRUCTURED_DIR_NAME / EVENTS_NAME
    if not events_path.exists():
        raise WorkbenchError("案件缺少 events_master.jsonl，请先完成阶段一清洗。")
    red_flags_path = case_dir / STRUCTURED_DIR_NAME / RED_FLAGS_FILENAME
    try:
        events = load_events(events_path)
        events, links, state_meta = apply_workbench_state(
            case_dir,
            events,
            create_baseline=True,
        )
    except (PipelineError, WorkbenchStateError) as exc:
        raise WorkbenchError(str(exc)) from exc

    red_flags: dict[str, Any] | None = None
    if red_flags_path.exists():
        try:
            candidate_report = _load_red_flags(case_dir)
            heat_map = candidate_report.get("local_radar", {}).get("event_heat", {})
            report_ids = set(heat_map) if isinstance(heat_map, dict) else set()
            event_ids = {event["event_id"] for event in events}
            if report_ids == event_ids:
                red_flags = candidate_report
        except WorkbenchError:
            log_callback("既有 red_flags.json 无法读取，将用零 Token 本地初筛重新生成。")

    used_local_detective = False
    if red_flags is None:
        reason = "尚未发现与当前时间轴匹配的 red_flags.json"
        log_callback(f"{reason}，自动执行零 Token 本地统计初筛……")
        detective = _load_detective_module()
        try:
            detective.run_detective(
                case_dir,
                log_callback=log_callback,
                allow_llm=False,
            )
        except Exception as exc:
            raise WorkbenchError(f"自动本地初筛失败：{exc}") from exc
        used_local_detective = True
        red_flags = _load_red_flags(case_dir)

    available_files = _list_available_raw_files(case_dir)
    payload = _build_payload(
        case_dir=case_dir,
        events=events,
        links=links,
        state_meta=state_meta,
        red_flags=red_flags,
        available_files=available_files,
    )
    rendered = _render_html(payload, case_dir.name)
    html_path = case_dir / WORKBENCH_FILENAME
    try:
        atomic_write_text(html_path, rendered)
    except OSError as exc:
        raise WorkbenchError("案件侦查工作台.html 写入失败，请检查磁盘空间与目录权限。") from exc
    log_callback(
        f"工作台已生成：{html_path}（{len(events)} 条事件，{len(red_flags['flags'])} 条病灶，"
        f"{len(links)} 条手动关联）"
    )
    return BuildSummary(
        html_path=html_path,
        event_count=len(events),
        flag_count=len(red_flags["flags"]),
        manual_link_count=len(links),
        available_file_count=len(available_files),
        used_local_detective=used_local_detective,
    )


def select_core_evidence_paths(
    events: list[dict[str, Any]],
    flags: list[dict[str, Any]],
    links: list[dict[str, str]],
) -> tuple[list[str], bool]:
    """选取红旗、星标和手动关联命中的原始材料；全部为空时回退全部事件文件。"""

    events_by_id = {event["event_id"]: event for event in events}
    selected: set[str] = set()
    for flag in flags:
        raw_ids = flag.get("related_event_ids", [])
        if isinstance(raw_ids, list):
            for event_id in raw_ids:
                event = events_by_id.get(event_id)
                if event is not None:
                    selected.add(event["jump_anchor"]["relative_path"])
    for event in events:
        if event["manual_star"]:
            selected.add(event["jump_anchor"]["relative_path"])
    for link in links:
        selected.add(link["relative_path"])
    fallback_all = not selected
    if fallback_all:
        selected = {event["jump_anchor"]["relative_path"] for event in events}
    return sorted(selected, key=str.casefold), fallback_all


def _resolve_raw_file(case_dir: Path, relative_path: str) -> Path | None:
    try:
        normalized = normalize_relative_path(relative_path)
    except ValueError:
        return None
    if not normalized.startswith("./01_raw_evidence/"):
        return None
    raw_root = (case_dir / RAW_DIR_NAME).resolve()
    candidate = case_dir / normalized[2:]
    if candidate.is_symlink():
        return None
    try:
        resolved = candidate.resolve(strict=True)
        resolved.relative_to(raw_root)
    except (OSError, ValueError):
        return None
    if not resolved.is_file():
        return None
    return resolved


def _unique_zip_path(output_dir: Path, base_name: str) -> Path:
    candidate = output_dir / f"{base_name}.zip"
    index = 2
    while candidate.exists():
        candidate = output_dir / f"{base_name}_{index}.zip"
        index += 1
    return candidate


def package_case_delivery(
    case_dir: Path,
    *,
    log_callback: Callable[[str], None] = print,
) -> DeliverySummary:
    """刷新工作台后，将 HTML 与命中原件保持相对路径结构压成精简 zip。"""

    case_dir = case_dir.resolve()
    build_workbench(case_dir, log_callback=log_callback)
    try:
        events = load_events(case_dir / STRUCTURED_DIR_NAME / EVENTS_NAME)
        events, links, _state_meta = apply_workbench_state(case_dir, events)
    except (PipelineError, WorkbenchStateError) as exc:
        raise WorkbenchError(str(exc)) from exc
    red_flags = _load_red_flags(case_dir)
    available_files = _list_available_raw_files(case_dir)
    core_paths, fallback_all = select_core_evidence_paths(
        events,
        red_flags["flags"],
        links,
    )
    included: list[str] = []
    skipped: list[str] = []
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    package_root_name = f"{safe_component(case_dir.name, 42)}_精简交付包"
    output_dir = case_dir / DELIVERY_DIR_NAME
    output_dir.mkdir(parents=True, exist_ok=True)
    output_zip = _unique_zip_path(output_dir, f"{package_root_name}_{timestamp}")
    cache_base = case_dir / CACHE_DIR_NAME
    if cache_base.is_symlink():
        raise WorkbenchError("检测到 .tmp_cache 为符号链接，为保护原始证据已停止打包。")
    stage_dir = cache_base / "delivery_stage" / f"{timestamp}_{os.getpid()}"
    if stage_dir.exists():
        shutil.rmtree(stage_dir)
    stage_dir.mkdir(parents=True, exist_ok=True)
    package_root = stage_dir / package_root_name
    package_root.mkdir(parents=True, exist_ok=True)
    html_source = case_dir / WORKBENCH_FILENAME

    try:
        for relative_path in core_paths:
            source = _resolve_raw_file(case_dir, relative_path)
            if source is None:
                skipped.append(relative_path)
                continue
            target = package_root / relative_path[2:]
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
            included.append(relative_path)
        included_set = set(included)
        packaged_payload = _build_payload(
            case_dir=case_dir,
            events=events,
            links=links,
            state_meta=_state_meta,
            red_flags=red_flags,
            available_files=[
                item
                for item in available_files
                if item["relative_path"] in included_set
            ],
        )
        atomic_write_text(
            package_root / WORKBENCH_FILENAME,
            _render_html(packaged_payload, case_dir.name),
        )
        temporary_zip = stage_dir / "delivery.zip"
        with zipfile.ZipFile(
            temporary_zip,
            mode="w",
            compression=zipfile.ZIP_DEFLATED,
            compresslevel=6,
        ) as archive:
            for file_path in sorted(package_root.rglob("*")):
                if file_path.is_file():
                    archive.write(
                        file_path,
                        arcname=(Path(package_root_name) / file_path.relative_to(package_root)).as_posix(),
                    )
        os.replace(temporary_zip, output_zip)
        archive_size = output_zip.stat().st_size
    except OSError as exc:
        raise WorkbenchError("精简交付包写入失败，请检查磁盘空间与目录权限。") from exc
    finally:
        shutil.rmtree(stage_dir, ignore_errors=True)
        parent = stage_dir.parent
        try:
            if parent.exists() and not any(parent.iterdir()):
                parent.rmdir()
        except OSError:
            log_callback("提示：交付打包临时父目录将在下次清理缓存时移除。")

    for relative_path in skipped:
        log_callback(f"提示：历史事件引用的原件已不在材料目录，未打入交付包：{relative_path}")
    selection_note = "未发现红旗/星标/手动关联，已回退包含全部事件原件" if fallback_all else "仅包含红旗、星标、手动关联命中的核心原件"
    log_callback(
        f"精简交付包已生成：{output_zip}（HTML 1 个，原件 {len(included)} 个，"
        f"{selection_note}，大小 {archive_size / 1024:.1f} KB）"
    )
    return DeliverySummary(
        zip_path=output_zip,
        html_path=html_source,
        included_raw_paths=included,
        skipped_raw_paths=skipped,
        fallback_all_events=fallback_all,
        archive_size=archive_size,
    )


def _print_help() -> None:
    print("阶段二 HTML 工作台生成与精简打包器")
    print("用法：python src/04_build_workbench.py --case 案件名称或路径 [--package]")
    print("默认生成/刷新 案件侦查工作台.html；加 --package 生成精简 .zip 交付包。")


def main(arguments: list[str] | None = None) -> int:
    received = sys.argv[1:] if arguments is None else arguments
    if received in (["-h"], ["--help"]):
        _print_help()
        return 0
    package = "--package" in received
    cleaned = [item for item in received if item != "--package"]
    if len(cleaned) != 2 or cleaned[0] != "--case":
        print("参数不正确。请使用 --case 指定案件名称或路径。", file=sys.stderr)
        return 2
    named_case = CASES_ROOT / cleaned[1]
    case_path = named_case if named_case.exists() else Path(cleaned[1]).expanduser()
    if not case_path.is_dir():
        print(f"未找到案件工作区：{cleaned[1]}", file=sys.stderr)
        return 1
    try:
        if package:
            package_case_delivery(case_path.resolve())
        else:
            build_workbench(case_path.resolve())
    except (WorkbenchError, PipelineError, WorkbenchStateError, OSError) as exc:
        print(f"处理失败：{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
