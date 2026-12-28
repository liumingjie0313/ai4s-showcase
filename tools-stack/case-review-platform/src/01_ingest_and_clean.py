"""增量摄取器：初始化案件目录、只读扫描原始证据并计算待处理队列。"""

from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from src.utils import (
        CACHE_DIR_NAME,
        CASES_ROOT,
        EVENTS_NAME,
        MANIFEST_NAME,
        RAW_DIR_NAME,
        REVIEW_DIR_NAME,
        STRUCTURED_DIR_NAME,
        atomic_write_json,
        atomic_write_jsonl,
        find_ffmpeg_executable,
        is_system_junk_name,
        normalize_relative_path,
        sha256_file,
        to_posix_relative,
    )
else:
    from .utils import (
        CACHE_DIR_NAME,
        CASES_ROOT,
        EVENTS_NAME,
        MANIFEST_NAME,
        RAW_DIR_NAME,
        REVIEW_DIR_NAME,
        STRUCTURED_DIR_NAME,
        atomic_write_json,
        atomic_write_jsonl,
        find_ffmpeg_executable,
        is_system_junk_name,
        normalize_relative_path,
        sha256_file,
        to_posix_relative,
    )

MANIFEST_SCHEMA_VERSION = 1
MEDIA_EXTENSIONS = {
    ".mp4",
    ".mov",
    ".avi",
    ".mkv",
    ".mp3",
    ".m4a",
    ".wav",
}


class IngestError(RuntimeError):
    """带中文提示的摄取或清单错误。"""


@dataclass(frozen=True)
class RawFileCandidate:
    """一个实际存在于原始证据目录的只读文件候选。"""

    path: Path
    relative_path: str
    sha256: str
    size_bytes: int
    mtime_ns: int

    @property
    def extension(self) -> str:
        return self.path.suffix.casefold()


@dataclass
class ScanResult:
    """扫描结果；queue 仅包含新增、变更或需重试的文件。"""

    case_dir: Path
    all_files: list[RawFileCandidate]
    queue: list[RawFileCandidate]
    unchanged_count: int
    ignored_junk_count: int
    warnings: list[str]
    manifest: dict[str, Any]


def now_text() -> str:
    return datetime.now().replace(microsecond=0).strftime("%Y-%m-%d %H:%M:%S")


def validate_case_name(case_name: str) -> str:
    """校验案件名，阻止绝对路径、目录穿越和跨平台非法字符。"""

    cleaned = case_name.strip()
    if not cleaned:
        raise IngestError("案件名称不能为空。")
    if len(cleaned) > 80:
        raise IngestError("案件名称不能超过 80 个字符。")
    if cleaned in {".", ".."} or cleaned.startswith("."):
        raise IngestError("案件名称不能为点目录，也不能以英文句点开头。")
    if cleaned.endswith((" ", ".")):
        raise IngestError("案件名称不能以空格或英文句点结尾。")
    if any(character in cleaned for character in '/\\:*?"<>|'):
        raise IngestError('案件名称不能包含 / \\ : * ? " < > | 等字符。')
    if any(ord(character) < 32 for character in cleaned):
        raise IngestError("案件名称不能包含不可见控制字符。")
    return cleaned


def build_empty_manifest(case_name: str) -> dict[str, Any]:
    return {
        "schema_version": MANIFEST_SCHEMA_VERSION,
        "case_name": case_name,
        "updated_at": now_text(),
        "files": {},
    }


def ensure_case_structure(case_dir: Path) -> None:
    """幂等建立标准案件结构，只补齐缺失文件，不覆盖任何已有数据。"""

    case_dir = case_dir.resolve()
    for directory_name in (
        RAW_DIR_NAME,
        STRUCTURED_DIR_NAME,
        REVIEW_DIR_NAME,
        CACHE_DIR_NAME,
    ):
        target = case_dir / directory_name
        if target.is_symlink():
            raise IngestError(f"案件子目录 {directory_name} 不能是符号链接。")
        try:
            target.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise IngestError(f"无法创建案件子目录 {directory_name}，请检查目录权限。") from exc

    structured_dir = case_dir / STRUCTURED_DIR_NAME
    manifest_path = structured_dir / MANIFEST_NAME
    events_path = structured_dir / EVENTS_NAME
    try:
        if not manifest_path.exists():
            atomic_write_json(manifest_path, build_empty_manifest(case_dir.name))
        if not events_path.exists():
            atomic_write_jsonl(events_path, [])
    except OSError as exc:
        raise IngestError("无法初始化案件结构化文件，请检查目录权限与磁盘空间。") from exc


def create_case_workspace(cases_root: Path, case_name: str) -> Path:
    """新建独立案件工作区；重名时拒绝覆盖。"""

    valid_name = validate_case_name(case_name)
    cases_root.mkdir(parents=True, exist_ok=True)
    case_dir = cases_root / valid_name
    if case_dir.exists():
        raise IngestError(f"案件“{valid_name}”已存在，请改用其他名称或在已有案件中追加材料。")
    try:
        case_dir.mkdir(parents=False, exist_ok=False)
    except OSError as exc:
        raise IngestError("无法创建案件目录，请检查案件库目录权限与磁盘空间。") from exc
    ensure_case_structure(case_dir)
    return case_dir


def list_case_workspaces(cases_root: Path) -> list[Path]:
    """按名称排序列出包含标准原始证据目录的案件工作区。"""

    if not cases_root.exists():
        return []
    return sorted(
        [
            item
            for item in cases_root.iterdir()
            if item.is_dir()
            and not item.is_symlink()
            and not item.name.startswith(".")
            and (item / RAW_DIR_NAME).is_dir()
        ],
        key=lambda item: item.name.casefold(),
    )


def resolve_case_argument(cases_root: Path, case_argument: str) -> Path:
    """接受案件名或路径，始终返回真实存在的案件目录。"""

    named_path = cases_root / case_argument
    candidate = named_path if named_path.exists() else Path(case_argument).expanduser()
    if not candidate.exists() or not candidate.is_dir():
        raise IngestError(f"未找到案件工作区：{case_argument}")
    resolved = candidate.resolve()
    if not (resolved / RAW_DIR_NAME).is_dir():
        raise IngestError(f"该目录不是标准案件工作区（缺少 {RAW_DIR_NAME}）：{resolved}")
    return resolved


def load_manifest(manifest_path: Path, case_name: str) -> dict[str, Any]:
    """读取并校验清单，损坏时停止处理以避免丢失人工状态。"""

    if not manifest_path.exists():
        return build_empty_manifest(case_name)
    try:
        payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise IngestError("manifest.json 无法读取或格式损坏，已停止处理以防覆盖历史清单。") from exc
    if not isinstance(payload, dict) or not isinstance(payload.get("files"), dict):
        raise IngestError("manifest.json 结构不正确，缺少 files 映射，已停止处理。")
    normalized_files: dict[str, Any] = {}
    for raw_key, record in payload["files"].items():
        if not isinstance(raw_key, str) or not isinstance(record, dict):
            raise IngestError("manifest.json 中存在无法识别的文件记录，已停止处理。")
        try:
            normalized_key = normalize_relative_path(raw_key)
        except ValueError as exc:
            raise IngestError("manifest.json 中存在绝对路径或目录穿越，已停止处理。") from exc
        if normalized_key in normalized_files:
            raise IngestError("manifest.json 中存在规范化后重复的路径，请先人工核对清单。")
        normalized_files[normalized_key] = record
    payload["files"] = normalized_files
    payload.setdefault("schema_version", MANIFEST_SCHEMA_VERSION)
    payload.setdefault("case_name", case_name)
    payload.setdefault("updated_at", "")
    return payload


def save_manifest(manifest_path: Path, manifest: dict[str, Any]) -> None:
    manifest["schema_version"] = MANIFEST_SCHEMA_VERSION
    manifest["updated_at"] = now_text()
    try:
        atomic_write_json(manifest_path, manifest)
    except OSError as exc:
        raise IngestError("manifest.json 写入失败，请检查目录权限与磁盘空间。") from exc


def _walk_raw_directory(case_dir: Path) -> tuple[list[Path], int, list[str]]:
    raw_root = case_dir / RAW_DIR_NAME
    if raw_root.is_symlink():
        raise IngestError("原始证据目录不能是符号链接，已停止扫描。")
    if not raw_root.is_dir():
        raise IngestError(f"案件缺少原始证据目录：{raw_root}")

    discovered: list[Path] = []
    ignored_junk = 0
    warnings: list[str] = []

    def walk(directory: Path) -> None:
        nonlocal ignored_junk
        try:
            entries = sorted(os.scandir(directory), key=lambda item: item.name.casefold())
        except OSError as exc:
            raise IngestError(f"无法读取原始证据子目录：{directory}") from exc
        for entry in entries:
            entry_path = directory / entry.name
            if entry.is_symlink():
                warnings.append(
                    f"已跳过符号链接：{to_posix_relative(entry_path, case_dir)}"
                )
                continue
            if entry.is_dir(follow_symlinks=False):
                walk(entry_path)
                continue
            if not entry.is_file(follow_symlinks=False):
                warnings.append(
                    f"已跳过非普通文件：{to_posix_relative(entry_path, case_dir)}"
                )
                continue
            if is_system_junk_name(entry.name):
                ignored_junk += 1
                continue
            discovered.append(entry_path)

    walk(raw_root)
    discovered.sort(key=lambda item: to_posix_relative(item, case_dir).casefold())
    return discovered, ignored_junk, warnings


def _record_needs_processing(
    record: dict[str, Any] | None,
    file_hash: str,
    extension: str,
    ffmpeg_available: bool,
) -> bool:
    if record is None:
        return True
    if record.get("sha256") != file_hash:
        return True
    status = record.get("status")
    if status == "processed":
        return False
    if status == "failed":
        return True
    if status == "skipped_missing_ffmpeg":
        return ffmpeg_available and extension in MEDIA_EXTENSIONS
    return True


def scan_case(case_dir: Path) -> ScanResult:
    """只读扫描并对比 manifest，按“相对路径 + SHA256”生成增量队列。"""

    case_dir = case_dir.resolve()
    if not case_dir.is_dir():
        raise IngestError(f"案件目录不存在：{case_dir}")
    ensure_case_structure(case_dir)
    structured_dir = case_dir / STRUCTURED_DIR_NAME
    manifest = load_manifest(structured_dir / MANIFEST_NAME, case_dir.name)
    manifest_files: dict[str, Any] = manifest["files"]
    discovered, ignored_junk, warnings = _walk_raw_directory(case_dir)
    ffmpeg_available = find_ffmpeg_executable() is not None

    all_files: list[RawFileCandidate] = []
    queue: list[RawFileCandidate] = []
    unchanged_count = 0
    for path in discovered:
        relative_path = to_posix_relative(path, case_dir)
        try:
            stat_result = path.stat()
            file_hash = sha256_file(path)
        except OSError as exc:
            raise IngestError(f"无法读取原始证据文件：{relative_path}") from exc
        candidate = RawFileCandidate(
            path=path,
            relative_path=relative_path,
            sha256=file_hash,
            size_bytes=stat_result.st_size,
            mtime_ns=stat_result.st_mtime_ns,
        )
        all_files.append(candidate)
        if _record_needs_processing(
            manifest_files.get(relative_path),
            file_hash,
            candidate.extension,
            ffmpeg_available,
        ):
            queue.append(candidate)
        else:
            unchanged_count += 1

    return ScanResult(
        case_dir=case_dir,
        all_files=all_files,
        queue=queue,
        unchanged_count=unchanged_count,
        ignored_junk_count=ignored_junk,
        warnings=warnings,
        manifest=manifest,
    )


def _print_help() -> None:
    print("增量摄取器：只读扫描案件原始证据，仅输出新增或变更文件的处理队列。")
    print("用法：python src/01_ingest_and_clean.py --case 案件名称或路径")


def main(arguments: list[str] | None = None) -> int:
    received = sys.argv[1:] if arguments is None else arguments
    if received in (["-h"], ["--help"]):
        _print_help()
        return 0
    if len(received) != 2 or received[0] != "--case":
        print("参数不正确。请使用 --case 指定案件名称或路径；使用 --help 查看说明。", file=sys.stderr)
        return 2
    try:
        case_dir = resolve_case_argument(CASES_ROOT, received[1])
        result = scan_case(case_dir)
    except IngestError as exc:
        print(f"扫描失败：{exc}", file=sys.stderr)
        return 1

    print(f"案件：{result.case_dir.name}")
    print(f"原始材料：{len(result.all_files)} 个；未变化：{result.unchanged_count} 个")
    print(f"本次待处理：{len(result.queue)} 个；已忽略系统垃圾文件：{result.ignored_junk_count} 个")
    for candidate in result.queue:
        print(f"  [待处理] {candidate.relative_path}  SHA256={candidate.sha256[:12]}…")
    for warning in result.warnings:
        print(f"  [提示] {warning}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
