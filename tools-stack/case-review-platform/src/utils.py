"""通用工具：哈希、时间解析、路径规范、原子写入与缓存安全处理。"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import shutil
import tempfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator

APP_ROOT = Path(__file__).resolve().parent.parent
CASES_ROOT = APP_ROOT / "cases"
RAW_DIR_NAME = "01_raw_evidence"
STRUCTURED_DIR_NAME = "02_structured_data"
REVIEW_DIR_NAME = "03_study_review"
CACHE_DIR_NAME = ".tmp_cache"
MANIFEST_NAME = "manifest.json"
EVENTS_NAME = "events_master.jsonl"

SYSTEM_JUNK_FILENAMES = {".ds_store", "thumbs.db", "desktop.ini"}
SYSTEM_JUNK_PREFIXES = ("~$",)


@dataclass(frozen=True)
class ParsedTimestamp:
    """规范化后的时间与时间精度。"""

    timestamp: str
    precision: str


@dataclass(frozen=True)
class TimestampMatch:
    """正文中的一次时间命中，保留位置供聊天消息切分使用。"""

    start: int
    end: int
    raw: str
    parsed: ParsedTimestamp


_NUMERIC_DATETIME_RE = re.compile(
    r"(?<!\d)"
    r"(?P<year>(?:19|20)\d{2})(?P<sep>[-/.])(?P<month>1[0-2]|0?[1-9])"
    r"(?P=sep)(?P<day>3[01]|[12]\d|0?[1-9])"
    r"(?:[T\s_]*(?P<hour>2[0-3]|[01]?\d)[:：-](?P<minute>[0-5]?\d)"
    r"(?:[:：-](?P<second>[0-5]?\d))?)?"
    r"(?!\d)"
)

_CHINESE_DATETIME_RE = re.compile(
    r"(?<!\d)"
    r"(?P<year>(?:19|20)\d{2})\s*年\s*"
    r"(?P<month>1[0-2]|0?[1-9])\s*月\s*"
    r"(?P<day>3[01]|[12]\d|0?[1-9])\s*日?"
    r"(?:\s*(?P<hour>2[0-3]|[01]?\d)\s*[:：时]\s*"
    r"(?P<minute>[0-5]?\d)(?:\s*(?:[:：分]\s*(?P<second>[0-5]?\d)\s*秒?|分))?)?"
    r"(?!\d)"
)

_COMPACT_DATETIME_RE = re.compile(
    r"(?<!\d)"
    r"(?P<year>(?:19|20)\d{2})"
    r"(?P<month>0[1-9]|1[0-2])"
    r"(?P<day>0[1-9]|[12]\d|3[01])"
    r"(?:[_\-\sT]?"
    r"(?P<hour>[01]\d|2[0-3])(?P<minute>[0-5]\d)(?P<second>[0-5]\d)?)?"
    r"(?!\d)"
)

_DATETIME_PATTERNS = (
    (_NUMERIC_DATETIME_RE, 0),
    (_CHINESE_DATETIME_RE, 1),
    (_COMPACT_DATETIME_RE, 2),
)


def is_system_junk_name(name: str) -> bool:
    """判断文件名是否为需要跳过的系统垃圾或 Office 临时文件。"""

    lowered = name.casefold()
    return lowered in SYSTEM_JUNK_FILENAMES or name.startswith(SYSTEM_JUNK_PREFIXES)


def sha256_file(path: Path, chunk_size: int = 1024 * 1024) -> str:
    """以流式读取计算文件 SHA256，不修改源文件。"""

    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(chunk_size)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def to_posix_relative(path: Path, base: Path) -> str:
    """转换为以 ./ 开头的 POSIX 相对路径，便于跨平台迁移。"""

    relative = path.relative_to(base).as_posix()
    return relative if relative.startswith("./") else f"./{relative}"


def normalize_relative_path(value: str) -> str:
    """统一历史清单里可能出现的反斜杠与多余 ./ 前缀。"""

    normalized = value.replace("\\", "/")
    while normalized.startswith("./"):
        normalized = normalized[2:]
    if normalized.startswith("/") or re.match(r"^[A-Za-z]:/", normalized):
        raise ValueError(f"检测到非案件相对路径：{value}")
    path_parts = normalized.split("/")
    if not normalized or any(part in {"", ".", ".."} for part in path_parts):
        raise ValueError(f"检测到含目录穿越或空路径段的非规范路径：{value}")
    return f"./{normalized}"


def _parsed_from_groups(groups: dict[str, str | None]) -> ParsedTimestamp | None:
    try:
        year = int(groups["year"] or "")
        month = int(groups["month"] or "")
        day = int(groups["day"] or "")
        hour_raw = groups.get("hour")
        minute_raw = groups.get("minute")
        second_raw = groups.get("second")
        if hour_raw is None:
            hour = 0
            minute = 0
            second = 0
            precision = "date_only"
        else:
            hour = int(hour_raw)
            minute = int(minute_raw or "0")
            second = int(second_raw or "0")
            precision = "exact"
        parsed = datetime(year, month, day, hour, minute, second)
    except (TypeError, ValueError):
        return None
    return ParsedTimestamp(parsed.strftime("%Y-%m-%d %H:%M:%S"), precision)


def find_timestamp_matches(text: str) -> list[TimestampMatch]:
    """找出文本中所有合法日期时间并按出现位置排序。"""

    matches: list[TimestampMatch] = []
    for pattern, pattern_rank in _DATETIME_PATTERNS:
        for match in pattern.finditer(text):
            parsed = _parsed_from_groups(match.groupdict())
            if parsed is None:
                continue
            matches.append(
                TimestampMatch(
                    start=match.start(),
                    end=match.end(),
                    raw=match.group(0),
                    parsed=parsed,
                )
            )
    matches.sort(key=lambda item: (item.start, -(item.end - item.start), _pattern_rank(item)))
    unique: list[TimestampMatch] = []
    occupied_until = -1
    for item in matches:
        if item.start < occupied_until:
            continue
        unique.append(item)
        occupied_until = item.end
    return unique


def _pattern_rank(item: TimestampMatch) -> int:
    for pattern, rank in _DATETIME_PATTERNS:
        check = pattern.fullmatch(item.raw)
        if check is not None:
            return rank
    return 99


def extract_timestamp_from_text(text: str) -> ParsedTimestamp | None:
    """提取文本中最早出现的合法时间。"""

    matches = find_timestamp_matches(text)
    return matches[0].parsed if matches else None


def extract_timestamp_from_filename(path: Path) -> ParsedTimestamp | None:
    """从文件名主体中提取时间，避免扩展名干扰识别。"""

    return extract_timestamp_from_text(path.stem)


def file_mtime_timestamp(path: Path) -> ParsedTimestamp:
    """读取文件修改时间，作为无法识别正文时间时的降级值。"""

    modified = datetime.fromtimestamp(path.stat().st_mtime).replace(microsecond=0)
    return ParsedTimestamp(modified.strftime("%Y-%m-%d %H:%M:%S"), "file_mtime")


def top_nonempty_lines(text: str, count: int = 8) -> str:
    """获取清洗文本最上方若干非空行，用于识别录屏或聊天截图顶部时间。"""

    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return "\n".join(lines[:count])


def clean_extracted_text(text: str) -> str:
    """规范换行和行内空白，同时保留段落与可读字符。"""

    normalized = (
        text.replace("\x00", "")
        .replace("\r\n", "\n")
        .replace("\r", "\n")
        .replace("\xa0", " ")
    )
    cleaned_lines: list[str] = []
    previous_blank = False
    for raw_line in normalized.split("\n"):
        line = re.sub(r"[ \t\f\v]+", " ", raw_line).strip()
        if not line:
            if cleaned_lines and not previous_blank:
                cleaned_lines.append("")
            previous_blank = True
            continue
        cleaned_lines.append(line)
        previous_blank = False
    while cleaned_lines and not cleaned_lines[-1]:
        cleaned_lines.pop()
    return "\n".join(cleaned_lines).strip()


def safe_component(value: str, max_length: int = 48) -> str:
    """生成可跨 Windows/macOS 使用的缓存路径片段。"""

    value = re.sub(r"[^\w\u4e00-\u9fff.-]+", "_", value, flags=re.UNICODE)
    value = value.strip(" ._-")
    if not value:
        value = "file"
    return value[:max_length].rstrip(" ._-") or "file"


def safe_read_text(path: Path) -> str:
    """按常见中文编码依次读取文本，避免因 GBK/UTF-8 差异直接失败。"""

    raw = path.read_bytes()
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16")
    encodings = ("utf-8-sig", "gb18030", "big5", "utf-16")
    for encoding in encodings:
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def find_ffmpeg_executable() -> str | None:
    """优先使用项目虚拟环境内置的静态 ffmpeg，其次查找系统 PATH。"""

    try:
        import imageio_ffmpeg

        bundled = Path(imageio_ffmpeg.get_ffmpeg_exe())
        if bundled.is_file():
            return str(bundled)
    except (ImportError, OSError, RuntimeError):
        system_ffmpeg = shutil.which("ffmpeg")
        if system_ffmpeg:
            return system_ffmpeg
    return shutil.which("ffmpeg")


def atomic_write_text(path: Path, content: str) -> None:
    """先写入同目录临时文件并刷盘，再以原子替换更新目标文件。"""

    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="\n",
            prefix=f".{path.name}.",
            suffix=".tmp",
            dir=path.parent,
            delete=False,
        ) as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
            temporary_path = Path(handle.name)
        os.replace(temporary_path, path)
    finally:
        if temporary_path is not None and temporary_path.exists():
            temporary_path.unlink()


def atomic_write_json(path: Path, payload: Any) -> None:
    """以易读且稳定的 UTF-8 JSON 格式原子写入。"""

    atomic_write_text(path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")


def atomic_write_jsonl(path: Path, records: list[dict[str, Any]]) -> None:
    """一行一个事件原子写入，保持字段原始顺序。"""

    lines = [
        json.dumps(record, ensure_ascii=False, separators=(",", ":"))
        for record in records
    ]
    atomic_write_text(path, "\n".join(lines) + ("\n" if lines else ""))


@contextlib.contextmanager
def isolated_temp_environment(case_dir: Path) -> Iterator[Path]:
    """将解析期间的临时目录约束到案件缓存内，并在结束后清理。"""

    resolved_case = case_dir.resolve(strict=True)
    cache_base = case_dir / CACHE_DIR_NAME
    if cache_base.is_symlink():
        raise ValueError("检测到 .tmp_cache 为符号链接，为保护原始证据已停止解析。")
    if cache_base.exists() and cache_base.resolve(strict=True) != resolved_case / CACHE_DIR_NAME:
        raise ValueError("检测到案件临时缓存路径越界，为保护原始证据已停止解析。")
    runtime_dir = cache_base / "runtime_tmp"
    if runtime_dir.is_symlink():
        raise ValueError("检测到运行临时目录为符号链接，为保护原始证据已停止解析。")
    runtime_dir.mkdir(parents=True, exist_ok=True)
    variable_names = (
        "TMPDIR",
        "TEMP",
        "TMP",
        "XDG_CACHE_HOME",
        "HF_HOME",
        "ORT_DISABLE_TELEMETRY",
        "HF_HUB_DISABLE_TELEMETRY",
        "DO_NOT_TRACK",
    )
    previous_environment = {name: os.environ.get(name) for name in variable_names}
    previous_tempdir = tempfile.tempdir
    for name in ("TMPDIR", "TEMP", "TMP"):
        os.environ[name] = str(runtime_dir)
    os.environ["XDG_CACHE_HOME"] = str(runtime_dir / "cache")
    os.environ["HF_HOME"] = str(runtime_dir / "huggingface")
    os.environ["ORT_DISABLE_TELEMETRY"] = "1"
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
    os.environ["DO_NOT_TRACK"] = "1"
    tempfile.tempdir = str(runtime_dir)
    try:
        yield runtime_dir
    finally:
        tempfile.tempdir = previous_tempdir
        for name, old_value in previous_environment.items():
            if old_value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = old_value
        if runtime_dir.exists() and not runtime_dir.is_symlink():
            shutil.rmtree(runtime_dir, ignore_errors=True)


def format_duration(seconds: float | None) -> str:
    """将秒数转换为 HH:MM:SS。"""

    total = max(0, int(round(seconds or 0)))
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"


def safely_clear_case_cache(case_dir: Path) -> None:
    """仅删除案件内的 .tmp_cache，拒绝符号链接与越界路径。"""

    resolved_case = case_dir.resolve(strict=True)
    cache_dir = case_dir / CACHE_DIR_NAME
    if cache_dir.is_symlink():
        raise ValueError("检测到 .tmp_cache 为符号链接，为保护原始证据已拒绝清理。")
    expected_cache = resolved_case / CACHE_DIR_NAME
    if cache_dir.exists():
        resolved_cache = cache_dir.resolve(strict=True)
        if resolved_cache != expected_cache:
            raise ValueError("缓存目录路径校验失败，为保护原始证据已拒绝清理。")
        shutil.rmtree(cache_dir)
    cache_dir.mkdir(parents=True, exist_ok=True)
