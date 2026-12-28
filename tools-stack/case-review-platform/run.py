"""案件梳理工作平台阶段一至阶段四的中文交互菜单启动器。"""

from __future__ import annotations

import importlib
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parent
if str(APP_ROOT) not in sys.path:
    sys.path.insert(0, str(APP_ROOT))

from src.pipeline import (  # noqa: E402
    PipelineError,
    collect_case_statistics,
    initialize_example_case,
    load_ingest_stage,
    load_events,
    process_case,
    render_statistics,
)
from src.agent_tools import AgentCopyError, safe_copy_sources_to_raw  # noqa: E402
from src.ocr_service import describe_ocr_provider  # noqa: E402
from src.utils import (  # noqa: E402
    CACHE_DIR_NAME,
    CASES_ROOT,
    EVENTS_NAME,
    MANIFEST_NAME,
    RAW_DIR_NAME,
    REVIEW_DIR_NAME,
    STRUCTURED_DIR_NAME,
    find_ffmpeg_executable,
    isolated_temp_environment,
    safely_clear_case_cache,
)

_SCRIPT_MODULES: dict[str, object] = {}
LEGAL_MEMOS_DIR_NAME = "04_legal_memos"
SOP_PATH = APP_ROOT / "docs" / "操作手册_SOP.md"


def _load_script_module(filename: str, module_name: str):
    if module_name in _SCRIPT_MODULES:
        return _SCRIPT_MODULES[module_name]
    script_path = APP_ROOT / "src" / filename
    spec = importlib.util.spec_from_file_location(module_name, script_path)
    if spec is None or spec.loader is None:
        raise PipelineError(f"无法载入阶段二模块：{filename}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    _SCRIPT_MODULES[module_name] = module
    return module


def _load_detective():
    return _load_script_module("03_anomaly_detective.py", "src.stage2_detective_cli")


def _load_builder():
    return _load_script_module("04_build_workbench.py", "src.stage2_builder_cli")


def _load_memo_writer():
    return _load_script_module("05_draft_legal_memo.py", "src.stage3_memo_cli")


def _load_study_writer():
    return _load_script_module("06_generate_study_note.py", "src.stage4_study_cli")


def _print_help() -> None:
    print("案件梳理工作平台｜阶段一至阶段四")
    print("用法：")
    print("  python run.py                         启动中文交互菜单")
    print("  python run.py --self-check            检查目录、模块与必需依赖")
    print("  python run.py --process 案件名或路径   直接执行一次增量扫描与清洗")
    print("  python run.py --stats 案件名或路径     直接查看案件清洗统计")
    print("  python run.py --detective 案件名或路径 运行双引擎病灶侦查")
    print("  python run.py --workbench 案件名或路径 生成/刷新交互式 HTML 工作台")
    print("  python run.py --package 案件名或路径   一键打包精简案件交付包")
    print("  python run.py --memo 案件名或路径 [--template 名称] [--offline]")
    print("                                         按历史模板撰写《案情简介与法律分析》")
    print("  python run.py --study 案件名或路径 [--offline]")
    print("                                         生成事后《实习实务学习复盘笔记》")
    print("  python run.py --manual                查看全局操作手册路径与快速提示")
    print("  python run.py --init \"案件名\"          只创建新案件标准工作区")
    print("  python run.py --auto --case \"案件名\" [--source \"文件或目录\"]")
    print("                                         自动建案/安全复制/清洗/侦查/生成工作台")
    print("  python run.py --cache-info 案件名或路径 查看 .tmp_cache 占用（只读）")
    print("  python run.py --clear-cache 案件名或路径 --confirm \"确认清理\"")


def _resolve_case_argument(argument: str) -> Path:
    stage = load_ingest_stage()
    try:
        return stage.resolve_case_argument(CASES_ROOT, argument)
    except stage.IngestError as exc:
        raise PipelineError(str(exc)) from exc


def _choose_case(
    prompt: str,
    current_case: Path | None = None,
) -> Path | None:
    stage = load_ingest_stage()
    cases = stage.list_case_workspaces(CASES_ROOT)
    if not cases:
        print("目前没有案件工作区，请先使用 [1] 新建案件。")
        return None
    print(f"\n{prompt}")
    for index, case_path in enumerate(cases, start=1):
        marker = "（当前）" if current_case is not None and case_path == current_case else ""
        print(f"  [{index}] {case_path.name}{marker}")
    print("  [0] 返回主菜单")
    while True:
        try:
            selection = input("请输入案件序号：").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n已取消案件选择。")
            return None
        if selection == "0":
            return None
        if selection.isdigit() and 1 <= int(selection) <= len(cases):
            return cases[int(selection) - 1]
        print("序号无效，请输入列表中显示的数字。")


def _require_current_case(current_case: Path | None) -> Path | None:
    if current_case is not None and current_case.is_dir():
        return current_case
    print("尚未指定当前案件，请先从列表中选择。")
    return _choose_case("请选择要设为当前案件的工作区：")


def _menu_new_case(current_case: Path | None) -> Path | None:
    stage = load_ingest_stage()
    print("\n【新建案件工作区】")
    try:
        case_name = input("请输入案件名称（输入 0 返回）：").strip()
    except (EOFError, KeyboardInterrupt):
        print("\n已取消新建案件。")
        return current_case
    if case_name == "0":
        return current_case
    try:
        case_path = stage.create_case_workspace(CASES_ROOT, case_name)
    except (stage.IngestError, OSError) as exc:
        print(f"新建失败：{exc}")
        return current_case
    print(f"已创建案件：{case_path.name}")
    print(f"原始材料目录：{case_path / RAW_DIR_NAME}")
    print("请将原始证据原样复制到该目录，无需重命名，也不要修改或删除原件。")
    return case_path


def _menu_process_case(current_case: Path | None) -> Path | None:
    selected_case = _choose_case("请选择要扫描并清洗的案件：", current_case)
    if selected_case is None:
        return current_case
    print(f"\n开始处理案件：{selected_case.name}")
    try:
        summary = process_case(selected_case)
    except (PipelineError, OSError) as exc:
        print(f"清洗失败：{exc}")
        return selected_case
    if summary.failed_files:
        print(f"有 {summary.failed_files} 个文件处理失败，请根据上方中文提示修正后再次扫描。")
    else:
        print("本次增量清洗已完成。")
    print(f"统一时间轴：{selected_case / STRUCTURED_DIR_NAME / EVENTS_NAME}")
    print(f"处理指纹清单：{selected_case / STRUCTURED_DIR_NAME / MANIFEST_NAME}")
    return selected_case


def _menu_run_detective(current_case: Path | None) -> Path | None:
    selected_case = _choose_case("请选择要运行病灶侦查的案件：", current_case)
    if selected_case is None:
        return current_case
    print(f"\n开始双引擎病灶侦查：{selected_case.name}")
    print("本地规则初筛不消耗 Token；若配置了 LLM_API_KEY，将仅扫描高热度窗口。")
    detective = _load_detective()
    try:
        summary = detective.run_detective(selected_case)
    except Exception as exc:
        print(f"病灶侦查失败：{exc}")
        return selected_case
    print(
        f"侦查模式：{summary.engine_mode}；最终病灶 {summary.final_flag_count} 条，"
        f"其中高危 {sum(1 for item in _read_flag_rows(summary.output_path) if item.get('severity') == 'high')} 条。"
    )
    print(f"结构化报告：{summary.output_path}")
    return selected_case


def _read_flag_rows(report_path: Path) -> list[dict]:
    try:
        payload = json.loads(report_path.read_text(encoding="utf-8-sig"))
        rows = payload.get("flags", [])
        return rows if isinstance(rows, list) else []
    except (OSError, ValueError, TypeError):
        return []


def _menu_build_workbench(current_case: Path | None) -> Path | None:
    selected_case = _require_current_case(current_case)
    if selected_case is None:
        return current_case
    print(f"\n正在生成交互式 HTML 侦查工作台：{selected_case.name}")
    builder = _load_builder()
    try:
        summary = builder.build_workbench(selected_case)
    except Exception as exc:
        print(f"工作台生成失败：{exc}")
        return selected_case
    print(f"工作台已就绪：{summary.html_path}")
    print(
        f"包含 {summary.event_count} 条事件、{summary.flag_count} 条病灶、"
        f"{summary.manual_link_count} 条手动关联；双击 HTML 即可离线打开。"
    )
    print("请用浏览器打开后通过“保存回工作台状态”写回标记；再次运行本菜单会合并这些标记。")
    return selected_case


def _menu_package_delivery(current_case: Path | None) -> Path | None:
    selected_case = _require_current_case(current_case)
    if selected_case is None:
        return current_case
    print(f"\n正在打包精简交付包：{selected_case.name}")
    print("打包器会先刷新工作台，再仅提取 HTML 与红旗、星标、手动关联命中的核心原件。")
    builder = _load_builder()
    try:
        summary = builder.package_case_delivery(selected_case)
    except Exception as exc:
        print(f"交付包生成失败：{exc}")
        return selected_case
    print(f"精简交付包：{summary.zip_path}")
    print(f"已收入原始核心原件 {len(summary.included_raw_paths)} 个；.tmp_cache 与未命中噪音文件已剔除。")
    if summary.skipped_raw_paths:
        print(f"另有 {len(summary.skipped_raw_paths)} 个历史引用原件已不在材料目录，详见上方提示。")
    return selected_case


def _menu_draft_legal_memo(current_case: Path | None) -> Path | None:
    selected_case = _require_current_case(current_case)
    if selected_case is None:
        return current_case
    print(f"\n【按历史模板撰写《案情简介与法律分析》】")
    memo_writer = _load_memo_writer()
    template_path = memo_writer.choose_template_interactive(APP_ROOT / "templates")
    if template_path is None:
        return selected_case
    print(
        f"已选择模板：{template_path.name}\n"
        "生成前将自动同步工作台最新星标、律师批注和手动关联；"
        "未配置 LLM_API_KEY 时自动使用离线证据化汇编。"
    )
    try:
        result = memo_writer.run_for_case(selected_case, template_path)
    except Exception as exc:
        print(f"法律文书生成失败：{exc}")
        return selected_case
    print(f"文书归档目录：{result.docx_path.parent}")
    return selected_case


def _menu_generate_study_note(current_case: Path | None) -> Path | None:
    selected_case = _require_current_case(current_case)
    if selected_case is None:
        return current_case
    print(f"\n【生成事后《实习实务学习复盘笔记》】")
    print("将自动同步工作台批注，并汇总事件、病灶、星标及 04_legal_memos 最新法律文书。")
    study_writer = _load_study_writer()
    try:
        result = study_writer.generate_study_note(selected_case)
    except Exception as exc:
        print(f"复盘笔记生成失败：{exc}")
        return selected_case
    print(f"复盘笔记归档目录：{result.note_path.parent}")
    return selected_case


def _menu_show_manual() -> None:
    print("\n【全局操作手册与快速提示】")
    print(f"手册路径：{SOP_PATH}")
    if SOP_PATH.is_file():
        print("手册状态：已就绪，可用任意 Markdown 编辑器、浏览器或记事本打开。")
    else:
        print("手册状态：未找到，请检查 docs/操作手册_SOP.md 是否完整拷贝。")
    print("标准顺序：新建案件 [1] → 放入原件 → 清洗 [2] → 侦查 [3] → 网页阅卷并保存状态 [4]")
    print("成果闭环：撰写法律文书 [6] → 生成实习复盘 [7] → 统计 [8] → 打包交付 [5]")
    print("保密提示：设置 CASEWORK_OCR_PROVIDER=local 可禁用云端 OCR；不配置 LLM_API_KEY 时不会调用大模型。")


def _parse_auto_options(tokens: list[str]) -> tuple[str, list[Path]]:
    case_name = ""
    sources: list[Path] = []
    index = 0
    while index < len(tokens):
        token = tokens[index]
        if token == "--case" and index + 1 < len(tokens):
            case_name = tokens[index + 1]
            index += 2
            continue
        if token == "--source" and index + 1 < len(tokens):
            sources.append(Path(tokens[index + 1]).expanduser())
            index += 2
            continue
        raise PipelineError(f"无法识别的 --auto 参数：{token}")
    if not case_name.strip():
        raise PipelineError("--auto 必须通过 --case 指定案件名称。")
    return case_name, sources


def _run_auto_pipeline(case_name: str, sources: list[Path]) -> int:
    """Agent 单入口：建案或复用案件、安全复制、清洗、侦查并刷新工作台。"""

    stage = load_ingest_stage()
    try:
        valid_name = stage.validate_case_name(case_name)
    except stage.IngestError as exc:
        raise PipelineError(str(exc)) from exc
    case_dir = CASES_ROOT / valid_name
    created = False
    if case_dir.exists():
        if case_dir.is_symlink():
            raise PipelineError("目标案件目录是符号链接，已拒绝自动写入。")
        stage.ensure_case_structure(case_dir)
        print(f"自动流程：复用已有案件“{valid_name}”。")
    else:
        case_dir = stage.create_case_workspace(CASES_ROOT, valid_name)
        created = True
        print(f"自动流程：已新建案件“{valid_name}”。")
    copy_summary = None
    if sources:
        copy_summary = safe_copy_sources_to_raw(case_dir, sources)
    else:
        print("自动流程：未传入 --source，直接处理案件 01_raw_evidence 现有材料。")

    process_summary = process_case(case_dir)
    detective = _load_detective()
    detective_summary = detective.run_detective(case_dir)
    builder = _load_builder()
    build_summary = builder.build_workbench(case_dir)

    events = load_events(case_dir / STRUCTURED_DIR_NAME / EVENTS_NAME)
    report_path = case_dir / STRUCTURED_DIR_NAME / "red_flags.json"
    report = {}
    try:
        report = json.loads(report_path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, TypeError):
        report = {}
    flags = report.get("flags", []) if isinstance(report.get("flags"), list) else []
    high_flags = [flag for flag in flags if flag.get("severity") == "high"]
    time_span = (
        f"{events[0]['timestamp']} 至 {events[-1]['timestamp']}"
        if events
        else "暂无事件"
    )
    print("\n========== 自动流水线摘要 ==========")
    print(f"案件状态：{'新建' if created else '已存在并增量更新'}")
    print(f"案件名称：{valid_name}")
    print(f"案件目录：{case_dir}")
    if copy_summary is not None:
        print(
            f"外部材料归档：新增 {copy_summary.copied_count}；同哈希跳过 {copy_summary.identical_count}；"
            f"重名另存 {copy_summary.conflict_renamed_count}；失败 {copy_summary.failed_count}"
        )
    print(
        f"清洗结果：事件 {len(events)} 条；跳过/未变 {process_summary.unchanged_count}；"
        f"失败文件 {process_summary.failed_files}"
    )
    print(f"时间跨度：{time_span}")
    print(
        f"病灶侦查：{len(flags)} 条（高危 {len(high_flags)} 条，模式 {detective_summary.engine_mode}）"
    )
    for flag in flags[:3]:
        print(
            f"  - [{flag.get('severity', '')}] {flag.get('title', '')}："
            f"{flag.get('summary', '')}"
        )
    print(f"工作台 HTML：{build_summary.html_path}")
    print("====================================")
    failed = (
        (process_summary.failed_files > 0)
        or (copy_summary is not None and copy_summary.failed_count > 0)
    )
    return 1 if failed else 0


def _cli_cache_info(case_dir: Path) -> int:
    cache = case_dir / CACHE_DIR_NAME
    before = _directory_size_bytes(cache)
    symlink_note = "（.tmp_cache 为符号链接，清理将被拒绝）" if cache.is_symlink() else ""
    print(f"案件：{case_dir.name}")
    print(f"缓存目录：{cache}{symlink_note}")
    print(f"当前占用：{_format_mb(before)}（{before} 字节）")
    print("如需清理，必须由用户明确回复“确认清理”，随后运行 --clear-cache 并提供该确认文本。")
    return 0


def _cli_verified_cache_clear(case_dir: Path, confirmation: str) -> int:
    if confirmation != "确认清理":
        print("未执行清理：需要用户明确提供确认文本“确认清理”。")
        return 2
    cache = case_dir / CACHE_DIR_NAME
    before = _directory_size_bytes(cache)
    protected_before = _protected_case_snapshot(case_dir)
    try:
        safely_clear_case_cache(case_dir)
    except ValueError as exc:
        print(f"清理失败：{exc}", file=sys.stderr)
        return 1
    except OSError:
        print("清理失败：缓存目录无法删除，请检查占用或目录权限。", file=sys.stderr)
        return 1
    try:
        protected_after = _protected_case_snapshot(case_dir)
    except OSError:
        print("缓存已清理，但清理后受保护目录快照失败，请人工核查。", file=sys.stderr)
        return 1
    changed = [
        name for name in protected_before if protected_before[name] != protected_after.get(name)
    ]
    after = _directory_size_bytes(cache)
    if changed:
        print(
            "严重警告：受保护目录与清理前不一致：" + "、".join(changed),
            file=sys.stderr,
        )
        return 1
    print(f"安全清理完成：清理前 {_format_mb(before)}，清理后 {_format_mb(after)}。")
    for name, state in protected_after.items():
        if state.get("state") == "directory":
            print(
                f"  - {name}：完好（{state.get('file_count', 0)} 个文件，"
                f"{state.get('directory_count', 0)} 个目录项）"
            )
        else:
            print(f"  - {name}：保持原状")
    print("完整性校验通过：原始证据、结构化数据、复盘笔记与法律文书未被修改。")
    return 0


def _menu_show_statistics(current_case: Path | None) -> Path | None:
    selected_case = _require_current_case(current_case)
    if selected_case is None:
        return current_case
    try:
        statistics = collect_case_statistics(selected_case)
    except (PipelineError, OSError) as exc:
        print(f"读取统计失败：{exc}")
        return selected_case
    print("\n【案件清洗统计概览】")
    print(render_statistics(statistics))
    return selected_case


def _directory_size_bytes(directory: Path) -> int:
    if not directory.exists() or directory.is_symlink() or not directory.is_dir():
        return 0
    total = 0
    for current_root, directories, filenames in os.walk(directory, followlinks=False):
        current_path = Path(current_root)
        directories[:] = [
            name for name in directories if not (current_path / name).is_symlink()
        ]
        for filename in filenames:
            file_path = current_path / filename
            if file_path.is_symlink():
                continue
            try:
                if file_path.is_file():
                    total += file_path.stat().st_size
            except OSError:
                continue
    return total


def _format_mb(byte_count: int) -> str:
    return f"{byte_count / (1024 * 1024):.2f} MB"


def _protected_case_snapshot(case_dir: Path) -> dict[str, dict[str, object]]:
    """记录四个受保护目录的路径、文件元数据和符号链接目标。"""

    protected_names = (
        RAW_DIR_NAME,
        STRUCTURED_DIR_NAME,
        REVIEW_DIR_NAME,
        LEGAL_MEMOS_DIR_NAME,
    )
    snapshot: dict[str, dict[str, object]] = {}
    for name in protected_names:
        directory = case_dir / name
        if directory.is_symlink():
            snapshot[name] = {
                "state": "symlink",
                "target": os.readlink(directory),
            }
            continue
        if not directory.exists():
            snapshot[name] = {"state": "missing", "entries": []}
            continue
        if not directory.is_dir():
            snapshot[name] = {"state": "not_directory", "entries": []}
            continue
        entries: list[tuple[object, ...]] = []
        for current_root, directories, filenames in os.walk(directory, followlinks=False):
            current_path = Path(current_root)
            directories.sort(key=str.casefold)
            filenames.sort(key=str.casefold)
            relative_root = current_path.relative_to(directory).as_posix()
            entries.append(("dir", relative_root))
            for child_name in list(directories):
                child_path = current_path / child_name
                if child_path.is_symlink():
                    entries.append(
                        (
                            "symlink",
                            child_path.relative_to(directory).as_posix(),
                            os.readlink(child_path),
                        )
                    )
                    directories.remove(child_name)
            for filename in filenames:
                file_path = current_path / filename
                relative_path = file_path.relative_to(directory).as_posix()
                if file_path.is_symlink():
                    entries.append(("symlink", relative_path, os.readlink(file_path)))
                    continue
                try:
                    stat_result = file_path.stat()
                except OSError:
                    entries.append(("unreadable", relative_path))
                    continue
                entries.append(
                    (
                        "file",
                        relative_path,
                        stat_result.st_size,
                        stat_result.st_mtime_ns,
                    )
                )
        snapshot[name] = {
            "state": "directory",
            "entries": sorted(entries, key=lambda item: tuple(str(part) for part in item)),
            "file_count": sum(1 for entry in entries if entry and entry[0] == "file"),
            "directory_count": sum(1 for entry in entries if entry and entry[0] == "dir"),
        }
    return snapshot


def _menu_clear_cache(current_case: Path | None) -> Path | None:
    selected_case = _require_current_case(current_case)
    if selected_case is None:
        return current_case
    cache_path = selected_case / CACHE_DIR_NAME
    protected_names = (
        RAW_DIR_NAME,
        STRUCTURED_DIR_NAME,
        REVIEW_DIR_NAME,
        LEGAL_MEMOS_DIR_NAME,
    )
    print("\n【安全清理临时缓存】")
    print(f"将清理：{cache_path}")
    cache_before: int | None = None
    if cache_path.is_symlink():
        print("缓存占用：无法统计（检测到 .tmp_cache 为符号链接，安全清理将拒绝执行）")
    else:
        cache_before = _directory_size_bytes(cache_path)
        print(f"清理前缓存占用：{_format_mb(cache_before)}（{cache_before} 字节）")
    print("只删除 .tmp_cache 内的页面图片、抽帧、音频中间件、模型缓存和运行临时文件。")
    print("受保护目录：" + "、".join(protected_names))
    print("清理前后将核对受保护目录的文件清单、大小、修改时间与符号链接目标。")
    try:
        protected_before = _protected_case_snapshot(selected_case)
    except OSError:
        print("清理失败：无法读取受保护目录用于完整性校验，未删除任何缓存。")
        return selected_case
    try:
        confirmation = input('请输入 CONFIRM 确认清理，其他内容均视为取消：').strip()
    except (EOFError, KeyboardInterrupt):
        print("\n已取消清理。")
        return selected_case
    if confirmation != "CONFIRM":
        print("确认文本不一致，已取消清理，未删除任何文件。")
        return selected_case
    try:
        safely_clear_case_cache(selected_case)
    except ValueError as exc:
        print(f"清理失败：{exc}")
        return selected_case
    except OSError:
        print("清理失败：缓存目录无法删除，请检查文件是否正在被占用以及目录权限是否足够。")
        return selected_case
    try:
        protected_after = _protected_case_snapshot(selected_case)
    except OSError:
        print("警告：缓存已清理，但清理后无法完成受保护目录快照，请人工核对案件目录。")
        return selected_case
    changed_directories = [
        name
        for name in protected_names
        if protected_before.get(name) != protected_after.get(name)
    ]
    cache_after = _directory_size_bytes(cache_path)
    if changed_directories:
        print(
            "严重警告：检测到受保护目录状态与清理前不一致："
            + "、".join(changed_directories)
            + "。请立即停止写入并人工核查。"
        )
        return selected_case
    print("清理后完整性校验通过，四个受保护目录均与清理前一致：")
    for name in protected_names:
        state = protected_after[name]
        if state.get("state") == "directory":
            print(
                f"  - {name}：完好（{state.get('file_count', 0)} 个文件，"
                f"{state.get('directory_count', 0)} 个目录项）"
            )
        elif state.get("state") == "missing":
            print(f"  - {name}：清理前未创建，清理后保持原状")
        elif state.get("state") == "symlink":
            print(f"  - {name}：符号链接保持原状，目标未变")
        else:
            print(f"  - {name}：保持原状")
    if not cache_path.is_symlink():
        print(
            f"缓存占用：清理前 {_format_mb(cache_before or 0)}，"
            f"清理后 {_format_mb(cache_after)}"
        )
        if cache_after != 0:
            print("提示：缓存目录重建后存在新的运行临时文件，可稍后再次清理。")
    print("原始证据、结构化数据、复盘笔记与法律文书均未被清理操作修改。")
    return selected_case


def _print_menu(current_case: Path | None) -> None:
    current_name = current_case.name if current_case is not None and current_case.is_dir() else "未选择"
    print("\n" + "=" * 58)
    print("                 案件梳理工作平台｜阶段一至阶段四")
    print("=" * 58)
    print(f"当前案件：{current_name}")
    print("  [1] 新建案件工作区")
    print("  [2] 扫描并清洗案件材料（支持增量追加新文件）")
    print("  [3] 运行双引擎病灶侦查（扫描问题出在哪）")
    print("  [4] 生成/刷新交互式HTML侦查工作台")
    print("  [5] 一键打包精简案件交付包（可发给同事）")
    print("  [6] 按历史模板撰写《案情简介与法律分析》（输出Word与Markdown）")
    print("  [7] 生成事后《实习实务学习复盘笔记》")
    print("  [8] 查看当前案件清洗统计概览")
    print("  [9] 安全清理当前案件临时缓存 (.tmp_cache)")
    print("  [10] 查看操作手册路径与快速提示")
    print("  [0] 退出")


def run_interactive() -> int:
    try:
        initialize_example_case()
    except (PipelineError, OSError) as exc:
        print(f"初始化示例案件失败：{exc}", file=sys.stderr)
        return 1

    current_case: Path | None = None
    print("欢迎使用案件梳理工作平台。默认本地处理；仅启用云端 OCR 或 LLM 时会提交到已配置的服务。")
    while True:
        _print_menu(current_case)
        try:
            choice = input("请输入功能序号：").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n已退出案件梳理工作平台。")
            return 0
        if choice == "1":
            current_case = _menu_new_case(current_case)
        elif choice == "2":
            current_case = _menu_process_case(current_case)
        elif choice == "3":
            current_case = _menu_run_detective(current_case)
        elif choice == "4":
            current_case = _menu_build_workbench(current_case)
        elif choice == "5":
            current_case = _menu_package_delivery(current_case)
        elif choice == "6":
            current_case = _menu_draft_legal_memo(current_case)
        elif choice == "7":
            current_case = _menu_generate_study_note(current_case)
        elif choice == "8":
            current_case = _menu_show_statistics(current_case)
        elif choice == "9":
            current_case = _menu_clear_cache(current_case)
        elif choice == "10":
            _menu_show_manual()
        elif choice == "0":
            print("已退出案件梳理工作平台。")
            return 0
        else:
            print("功能序号无效，请输入 1 至 10 或 0。")


def run_self_check() -> int:
    """不启动交互循环，验证目录、核心模块、依赖与示例清单。"""

    failures: list[str] = []
    try:
        example_case = initialize_example_case()
        stage = load_ingest_stage()
        required_paths = (
            example_case / RAW_DIR_NAME,
            example_case / STRUCTURED_DIR_NAME,
            example_case / REVIEW_DIR_NAME,
            example_case / CACHE_DIR_NAME,
            example_case / STRUCTURED_DIR_NAME / MANIFEST_NAME,
            example_case / STRUCTURED_DIR_NAME / EVENTS_NAME,
        )
        if all(path.exists() for path in required_paths):
            print("[通过] 标准案件目录与结构化文件已就绪")
        else:
            failures.append("示例案件标准目录或文件不完整")

        manifest = stage.load_manifest(
            example_case / STRUCTURED_DIR_NAME / MANIFEST_NAME,
            example_case.name,
        )
        if isinstance(manifest.get("files"), dict):
            print("[通过] 清单读取与路径规范化正常")
        else:
            failures.append("manifest.json 结构检查未通过")

        example_events = load_events(
            example_case / STRUCTURED_DIR_NAME / EVENTS_NAME
        )
        if isinstance(example_events, list):
            print("[通过] 时间轴事件结构检查正常")
        else:
            failures.append("events_master.jsonl 结构检查未通过")

        import_name = "src.pipeline"
        importlib.import_module(import_name)
        print("[通过] 核心模块导入正常")

        try:
            detective = _load_detective()
            dimension_rules, _lexicon = detective.load_rule_bundle(APP_ROOT)
            dimension_ids = {item["id"] for item in dimension_rules["dimensions"]}
            required_dimensions = set(detective.REQUIRED_DIMENSION_IDS)
            if required_dimensions <= dimension_ids:
                print("[通过] 五大法律病灶规则与关键词词库校验正常")
            else:
                failures.append("五大法律病灶维度配置不完整")
        except Exception:
            failures.append("阶段二病灶侦查规则或模块无法载入")

        try:
            builder = _load_builder()
            template = builder.HTML_TEMPLATE
            required_template_markers = (
                "__WORKBENCH_DATA_JSON__",
                "drawer-open",
                "data-video-target",
                "showDirectoryPicker",
                "manual_links",
                "localStorage",
            )
            if all(marker in template for marker in required_template_markers):
                print("[通过] HTML 工作台单文件模板与交互能力标记正常")
            else:
                failures.append("HTML 工作台模板缺少必要的交互能力")
        except Exception:
            failures.append("阶段二 HTML 工作台生成模块无法载入")

        try:
            memo_writer = _load_memo_writer()
            template_count, template_section_count = memo_writer.validate_builtin_templates(
                APP_ROOT / "templates"
            )
            if template_count >= 2 and template_section_count >= 10:
                print(
                    f"[通过] 阶段三模板解析正常：{template_count} 个模板，"
                    f"共 {template_section_count} 个章节骨架"
                )
            else:
                failures.append("内置 DOCX/Markdown 默认模板不完整")
        except Exception:
            failures.append("阶段三模板解析或法律文书模块无法载入")

        try:
            study_writer = _load_study_writer()
            fixed_count, law_count, procedural_count = study_writer.validate_study_generator()
            if fixed_count == 5 and law_count >= 8 and procedural_count >= 4:
                print(
                    f"[通过] 阶段四复盘器结构正常：固定 {fixed_count} 节，"
                    f"{law_count} 条实体法索引，{procedural_count} 类程序法主题"
                )
            else:
                failures.append("阶段四复盘器固定结构或检索索引不完整")
        except Exception:
            failures.append("阶段四复盘笔记生成模块无法载入")

        try:
            if not SOP_PATH.is_file():
                failures.append("缺少全局操作手册 docs/操作手册_SOP.md")
            else:
                sop_text = SOP_PATH.read_text(encoding="utf-8")
                sop_markers = (
                    "平台功能全景图",
                    "标准六步走",
                    "自定义扩展",
                    "精简交付包",
                    "跨电脑迁移",
                    "磁盘空间维护",
                    "CASEWORK_OCR_PROVIDER=local",
                    "LLM_API_KEY",
                    ".venv",
                    ".tmp_cache",
                )
                if all(marker in sop_text for marker in sop_markers):
                    print("[通过] 全局操作手册六大板块与关键安全提示完整")
                else:
                    failures.append("全局操作手册缺少必要板块或安全提示")
        except OSError:
            failures.append("全局操作手册无法读取")

        dependency_checks = (
            ("docx", "python-docx"),
            ("imageio_ffmpeg", "imageio-ffmpeg"),
            ("pymupdf", "pymupdf"),
            ("PIL", "pillow"),
            ("bs4", "beautifulsoup4"),
            ("rapidocr_onnxruntime", "rapidocr_onnxruntime"),
        )
        with isolated_temp_environment(example_case):
            for import_name, package_name in dependency_checks:
                try:
                    importlib.import_module(import_name)
                    print(f"[通过] 必需依赖可导入：{package_name}")
                except Exception:
                    failures.append(f"必需依赖无法导入：{package_name}")
            ffmpeg_path = find_ffmpeg_executable()
            if ffmpeg_path is None:
                failures.append("未找到可用的 ffmpeg，可执行文件缺失")
            else:
                try:
                    version_result = subprocess.run(
                        [ffmpeg_path, "-version"],
                        check=False,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                    )
                    if version_result.returncode == 0 and version_result.stdout:
                        version_line = version_result.stdout.splitlines()[0]
                        print(f"[通过] ffmpeg 可执行：{version_line}")
                    else:
                        failures.append("ffmpeg 已找到但无法正常运行")
                except OSError:
                    failures.append("ffmpeg 可执行文件无法启动")
            _ocr_provider, ocr_description = describe_ocr_provider()
            print(f"[信息] OCR 配置：{ocr_description}")
    except Exception:
        failures.append("自检过程发生异常，请检查目录权限后重新执行自检")

    if failures:
        print("自检未通过：", file=sys.stderr)
        for failure in failures:
            print(f"  [未通过] {failure}", file=sys.stderr)
        print(
            "请确认已激活 .venv 并执行 "
            "pip install --no-cache-dir --ignore-requires-python -r requirements.txt",
            file=sys.stderr,
        )
        return 1
    print("阶段一至阶段四自检通过：目录、规则、模板、复盘器、操作手册、生成模块和必需依赖均正常。")
    return 0


def main(arguments: list[str]) -> int:
    if not arguments:
        return run_interactive()
    if arguments in (["-h"], ["--help"]):
        _print_help()
        return 0
    if arguments == ["--self-check"]:
        return run_self_check()
    if arguments == ["--manual"]:
        _menu_show_manual()
        return 0
    if len(arguments) == 2 and arguments[0] == "--init":
        stage = load_ingest_stage()
        try:
            case_path = stage.create_case_workspace(CASES_ROOT, arguments[1])
        except (stage.IngestError, OSError) as exc:
            print(f"初始化案件失败：{exc}", file=sys.stderr)
            return 1
        print(f"案件工作区已创建：{case_path}")
        print(f"原始证据目录：{case_path / RAW_DIR_NAME}")
        return 0
    if arguments and arguments[0] == "--auto":
        try:
            case_name, sources = _parse_auto_options(arguments[1:])
            return _run_auto_pipeline(case_name, sources)
        except (PipelineError, AgentCopyError, OSError, RuntimeError) as exc:
            print(f"自动流水线失败：{exc}", file=sys.stderr)
            return 1
    if len(arguments) == 2 and arguments[0] == "--cache-info":
        try:
            case_path = _resolve_case_argument(arguments[1])
        except (PipelineError, OSError) as exc:
            print(f"读取缓存信息失败：{exc}", file=sys.stderr)
            return 1
        return _cli_cache_info(case_path)
    if arguments and arguments[0] == "--clear-cache":
        case_argument = ""
        confirmation = ""
        index = 1
        while index < len(arguments):
            if arguments[index] == "--case" and index + 1 < len(arguments):
                case_argument = arguments[index + 1]
                index += 2
                continue
            if arguments[index] == "--confirm" and index + 1 < len(arguments):
                confirmation = arguments[index + 1]
                index += 2
                continue
            if not case_argument and not arguments[index].startswith("--"):
                case_argument = arguments[index]
                index += 1
                continue
            print(
                "参数不正确。用法：python run.py --clear-cache 案件名或路径 --confirm \"确认清理\"",
                file=sys.stderr,
            )
            return 2
        if not case_argument:
            print("缺少案件名称或路径。", file=sys.stderr)
            return 2
        try:
            case_path = _resolve_case_argument(case_argument)
        except (PipelineError, OSError) as exc:
            print(f"案件解析失败：{exc}", file=sys.stderr)
            return 1
        return _cli_verified_cache_clear(case_path, confirmation)
    if len(arguments) == 2 and arguments[0] == "--process":
        try:
            case_path = _resolve_case_argument(arguments[1])
            summary = process_case(case_path)
        except (PipelineError, OSError) as exc:
            print(f"处理失败：{exc}", file=sys.stderr)
            return 1
        return 1 if summary.failed_files else 0
    if len(arguments) == 2 and arguments[0] == "--stats":
        try:
            case_path = _resolve_case_argument(arguments[1])
            print(render_statistics(collect_case_statistics(case_path)))
        except (PipelineError, OSError) as exc:
            print(f"统计失败：{exc}", file=sys.stderr)
            return 1
        return 0
    if len(arguments) == 2 and arguments[0] == "--detective":
        try:
            case_path = _resolve_case_argument(arguments[1])
            summary = _load_detective().run_detective(case_path)
        except (PipelineError, OSError, RuntimeError) as exc:
            print(f"侦查失败：{exc}", file=sys.stderr)
            return 1
        print(f"侦查报告已写入：{summary.output_path}")
        return 0
    if len(arguments) == 2 and arguments[0] == "--workbench":
        try:
            case_path = _resolve_case_argument(arguments[1])
            summary = _load_builder().build_workbench(case_path)
        except (PipelineError, OSError, RuntimeError) as exc:
            print(f"工作台生成失败：{exc}", file=sys.stderr)
            return 1
        print(f"交互式工作台已生成：{summary.html_path}")
        return 0
    if len(arguments) == 2 and arguments[0] == "--package":
        try:
            case_path = _resolve_case_argument(arguments[1])
            summary = _load_builder().package_case_delivery(case_path)
        except (PipelineError, OSError, RuntimeError) as exc:
            print(f"交付包生成失败：{exc}", file=sys.stderr)
            return 1
        print(f"精简交付包已生成：{summary.zip_path}")
        return 0
    if arguments and arguments[0] == "--memo" and len(arguments) >= 2:
        case_argument = arguments[1]
        template_argument: str | None = None
        allow_llm = "--offline" not in arguments[2:]
        remaining = [item for item in arguments[2:] if item != "--offline"]
        if remaining:
            if len(remaining) != 2 or remaining[0] != "--template":
                print(
                    "参数不正确。--memo 用法：python run.py --memo 案件名 [--template 名称] [--offline]",
                    file=sys.stderr,
                )
                return 2
            template_argument = remaining[1]
        try:
            case_path = _resolve_case_argument(case_argument)
            result = _load_memo_writer().run_for_case(
                case_path,
                template_argument,
                allow_llm=allow_llm,
            )
        except (PipelineError, OSError, RuntimeError) as exc:
            print(f"法律文书生成失败：{exc}", file=sys.stderr)
            return 1
        return 0
    if arguments and arguments[0] == "--study" and len(arguments) in {2, 3}:
        case_argument = arguments[1]
        trailing = arguments[2:]
        if trailing and trailing != ["--offline"]:
            print(
                "参数不正确。--study 用法：python run.py --study 案件名 [--offline]",
                file=sys.stderr,
            )
            return 2
        try:
            case_path = _resolve_case_argument(case_argument)
            _load_study_writer().generate_study_note(
                case_path,
                allow_llm=not bool(trailing),
            )
        except (PipelineError, OSError, RuntimeError) as exc:
            print(f"复盘笔记生成失败：{exc}", file=sys.stderr)
            return 1
        return 0
    print("参数无法识别。使用 --help 查看可用命令。", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
