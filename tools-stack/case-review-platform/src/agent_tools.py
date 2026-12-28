"""Agent 单入口自动化辅助：安全复制外部上传材料，不移动或删除源文件。"""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .utils import is_system_junk_name, sha256_file


class AgentCopyError(RuntimeError):
    """Agent 外部材料归档失败时的中文错误。"""


@dataclass
class CopySummary:
    source_count: int = 0
    copied_count: int = 0
    identical_count: int = 0
    conflict_renamed_count: int = 0
    ignored_junk_count: int = 0
    skipped_symlink_count: int = 0
    skipped_inside_raw_count: int = 0
    failed_count: int = 0
    copied_targets: list[str] = field(default_factory=list)
    renamed_targets: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _ensure_safe_parent(raw_root: Path, destination: Path) -> None:
    """逐级创建目标父目录，拒绝穿过符号链接写入。"""

    relative_parts = destination.parent.relative_to(raw_root).parts
    current = raw_root
    for part in relative_parts:
        current = current / part
        if current.is_symlink():
            raise AgentCopyError(f"目标路径经过符号链接，已拒绝写入：{current}")
        # 兼容注入式 sitecustomize：部分运行环境代理了 Path.mkdir 且未正确实现
        # exist_ok=True，目录已存在时仍抛 FileExistsError。改为先判存在再创建，
        # 语义与原写法完全一致，同时保留符号链接与目录类型校验。
        if not current.exists():
            try:
                current.mkdir()
            except FileExistsError:
                if not current.is_dir() or current.is_symlink():
                    raise
        if not current.is_dir():
            raise AgentCopyError(f"目标父路径不是目录，已拒绝写入：{current}")


def _unique_conflict_destination(destination: Path) -> Path:
    index = 2
    while True:
        candidate = destination.with_name(
            f"{destination.stem}__副本{index}{destination.suffix}"
        )
        if not candidate.exists() and not candidate.is_symlink():
            return candidate
        index += 1


def _iter_source_files(
    source: Path,
    summary: CopySummary,
    warnings: list[str],
) -> list[tuple[Path, Path]]:
    if source.is_file():
        return [(source, Path(source.name))]
    if not source.is_dir():
        raise AgentCopyError(f"源路径既不是普通文件也不是目录：{source}")
    files: list[tuple[Path, Path]] = []
    for current_root, directories, filenames in os.walk(source, followlinks=False):
        current_path = Path(current_root)
        directories.sort(key=str.casefold)
        filenames.sort(key=str.casefold)
        kept_directories: list[str] = []
        for directory_name in directories:
            directory = current_path / directory_name
            if directory.is_symlink():
                summary.skipped_symlink_count += 1
                warnings.append(f"已跳过源目录中的符号链接：{directory}")
                continue
            kept_directories.append(directory_name)
        directories[:] = kept_directories
        for filename in filenames:
            file_path = current_path / filename
            if file_path.is_symlink():
                summary.skipped_symlink_count += 1
                warnings.append(f"已跳过源目录中的符号链接文件：{file_path}")
                continue
            if is_system_junk_name(filename):
                summary.ignored_junk_count += 1
                continue
            if not file_path.is_file():
                summary.failed_count += 1
                warnings.append(f"已跳过非普通文件：{file_path}")
                continue
            files.append((file_path, file_path.relative_to(source)))
    return files


def safe_copy_sources_to_raw(
    case_dir: Path,
    source_paths: list[Path],
    *,
    log_callback: Callable[[str], None] = print,
) -> CopySummary:
    """把外部文件或目录内容安全复制进原始证据区，绝不覆盖、移动或删除源文件。"""

    case_dir = case_dir.resolve(strict=True)
    raw_root = case_dir / "01_raw_evidence"
    if raw_root.is_symlink():
        raise AgentCopyError("案件 01_raw_evidence 是符号链接，为保护原件已停止复制。")
    if not raw_root.is_dir():
        raise AgentCopyError(f"案件缺少原始证据目录：{raw_root}")
    summary = CopySummary(source_count=len(source_paths))
    for raw_source in source_paths:
        try:
            source = Path(raw_source).expanduser().resolve(strict=True)
        except OSError as exc:
            raise AgentCopyError(f"无法读取上传附件或源路径：{raw_source}") from exc
        resolved_raw = raw_root.resolve(strict=True)
        if source == resolved_raw or resolved_raw in source.parents:
            summary.skipped_inside_raw_count += 1
            summary.warnings.append(f"源路径已经位于案件原始证据区，无需重复复制：{source}")
            continue
        files = _iter_source_files(source, summary, summary.warnings)
        if not files:
            summary.warnings.append(f"源路径中没有可归档的普通文件：{source}")
            continue
        for source_file, relative_path in files:
            destination = raw_root / relative_path
            try:
                destination_relative = destination.relative_to(raw_root)
                if any(part in {"", ".", ".."} for part in destination_relative.parts):
                    raise AgentCopyError(f"源路径存在目录穿越，已拒绝：{source_file}")
                _ensure_safe_parent(raw_root, destination)
                source_hash = sha256_file(source_file)
                target = destination
                renamed = False
                if target.exists() or target.is_symlink():
                    if (
                        target.is_file()
                        and not target.is_symlink()
                        and sha256_file(target) == source_hash
                    ):
                        summary.identical_count += 1
                        continue
                    target = _unique_conflict_destination(destination)
                    renamed = True
                if target.exists() or target.is_symlink():
                    raise AgentCopyError(f"目标文件仍存在冲突：{target}")
                temporary_target = target.with_name(
                    f".{target.name}.{os.getpid()}.agent_copy.tmp"
                )
                try:
                    shutil.copy2(source_file, temporary_target)
                    if sha256_file(temporary_target) != source_hash:
                        raise AgentCopyError(f"复制后哈希校验不一致：{source_file}")
                    os.replace(temporary_target, target)
                finally:
                    if temporary_target.exists():
                        temporary_target.unlink()
                if sha256_file(target) != source_hash:
                    try:
                        target.unlink()
                    except OSError:
                        summary.warnings.append(f"校验失败且无法回滚新副本：{target}")
                    raise AgentCopyError(f"复制后哈希校验不一致：{source_file}")
                summary.copied_count += 1
                relative_target = target.relative_to(case_dir).as_posix()
                summary.copied_targets.append(relative_target)
                if renamed:
                    summary.conflict_renamed_count += 1
                    summary.renamed_targets.append(relative_target)
            except AgentCopyError as exc:
                summary.failed_count += 1
                summary.warnings.append(str(exc))
            except OSError as exc:
                summary.failed_count += 1
                summary.warnings.append(f"复制文件失败：{source_file}（{exc}）")
    for warning in summary.warnings:
        log_callback(f"安全复制提示：{warning}")
    log_callback(
        f"安全复制完成：新增 {summary.copied_count} 个，同哈希跳过 {summary.identical_count} 个，"
        f"重名冲突另存 {summary.conflict_renamed_count} 个，忽略垃圾 {summary.ignored_junk_count} 个，"
        f"失败 {summary.failed_count} 个；源文件保持原状。"
    )
    return summary
