"""多模态文件解析实现；所有重型依赖均在真正处理对应格式时按需加载。"""

from __future__ import annotations

import re
import shutil
import subprocess
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .ocr_service import (
    OcrSkillError,
    get_ocr_provider_mode,
    resolve_ocr_provider,
    run_skill_ocr,
)
from .utils import (
    CACHE_DIR_NAME,
    ParsedTimestamp,
    clean_extracted_text,
    extract_timestamp_from_filename,
    extract_timestamp_from_text,
    file_mtime_timestamp,
    find_ffmpeg_executable,
    find_timestamp_matches,
    format_duration,
    safe_component,
    safe_read_text,
    to_posix_relative,
    top_nonempty_lines,
)

CHAT_DOCX_EXTENSIONS = {".docx"}
CHAT_TEXT_EXTENSIONS = {".html", ".htm", ".txt"}
PDF_EXTENSIONS = {".pdf"}
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}
VIDEO_EXTENSIONS = {".mp4", ".mov", ".avi", ".mkv"}
AUDIO_EXTENSIONS = {".mp3", ".m4a", ".wav"}
SUPPORTED_EXTENSIONS = (
    CHAT_DOCX_EXTENSIONS
    | CHAT_TEXT_EXTENSIONS
    | PDF_EXTENSIONS
    | IMAGE_EXTENSIONS
    | VIDEO_EXTENSIONS
    | AUDIO_EXTENSIONS
)

FFMPEG_MISSING_MESSAGE = (
    "未检测到可用 ffmpeg，已跳过音视频解析。请在平台虚拟环境中执行"
    "“python -m pip install --no-cache-dir imageio-ffmpeg”后重新运行平台。"
)


class ParseError(RuntimeError):
    """带中文提示的单文件解析错误。"""


@dataclass
class ParseOutcome:
    """单个文件的统一解析结果。"""

    events: list[dict[str, Any]]
    status: str
    message: str


_OCR_ENGINE: Any | None = None
_OCR_INITIALIZATION_FAILED = False
_SKILL_OCR_DISABLED_REASON: str | None = None
_OCR_PROVIDER_NOTICE_SHOWN = False


def _make_event(
    *,
    timestamp: ParsedTimestamp,
    source_type: str,
    speaker_or_author: str,
    content: str,
    relative_path: str,
    location: str,
    preview_image: str = "",
) -> dict[str, Any]:
    """构造不含内部辅助字段的标准事件，event_id 由流水线统一分配。"""

    return {
        "event_id": "",
        "timestamp": timestamp.timestamp,
        "time_precision": timestamp.precision,
        "source_type": source_type,
        "speaker_or_author": speaker_or_author.strip() or "未知",
        "content": clean_extracted_text(content),
        "jump_anchor": {
            "relative_path": relative_path,
            "location": location,
            "preview_image": preview_image,
        },
        "manual_star": False,
        "manual_note": "",
    }


def _fallback_timestamp_with_filename(path: Path) -> ParsedTimestamp:
    return extract_timestamp_from_filename(path) or file_mtime_timestamp(path)


def _fallback_timestamp_with_text(path: Path, text: str) -> ParsedTimestamp:
    top_text = top_nonempty_lines(text, 8)
    return (
        extract_timestamp_from_text(top_text)
        or extract_timestamp_from_filename(path)
        or file_mtime_timestamp(path)
    )


def _effective_character_count(text: str) -> int:
    return len(re.findall(r"[\u4e00-\u9fffA-Za-z0-9]", text))


def _strip_marker_decorations(value: str) -> str:
    return value.strip(" \t[]【】()（）<>《》|｜-—–:：")


def _looks_like_speaker_only(text: str) -> bool:
    candidate = _strip_marker_decorations(text)
    if not candidate or len(candidate) > 24:
        return False
    if any(mark in candidate for mark in "，。！？；,.!?;：:"):
        return False
    if re.match(r"^(?:https?://|www\.)", candidate, flags=re.IGNORECASE):
        return False
    if extract_timestamp_from_text(candidate) is not None:
        return False
    return True


def _split_speaker_prefix(text: str) -> tuple[str, str] | None:
    positions = [index for index in (text.find(":"), text.find("：")) if index >= 0]
    if not positions:
        return None
    split_at = min(positions)
    speaker = _strip_marker_decorations(text[:split_at])
    body = text[split_at + 1 :].strip()
    if not speaker or len(speaker) > 24:
        return None
    if any(mark in speaker for mark in "，。！？；,.!?;"):
        return None
    if re.match(r"^(?:https?|www)$", speaker, flags=re.IGNORECASE):
        return None
    if speaker.casefold() in {"时间", "time", "日期", "date", "内容", "content"}:
        return None
    return speaker, body


def _extract_docx_lines(path: Path) -> list[str]:
    try:
        from docx import Document
        from docx.oxml.table import CT_Tbl
        from docx.oxml.text.paragraph import CT_P
        from docx.table import Table
        from docx.text.paragraph import Paragraph
    except ImportError as exc:
        raise ParseError("缺少 python-docx，无法解析 DOCX 聊天记录。") from exc

    try:
        document = Document(str(path))
    except Exception as exc:
        raise ParseError("DOCX 文件无法打开，可能已损坏或设置了访问密码。") from exc

    lines: list[str] = []
    for item in document.element.body.iterchildren():
        if isinstance(item, CT_P):
            paragraph_text = Paragraph(item, document).text
            if paragraph_text.strip():
                lines.extend(paragraph_text.splitlines())
                lines.append("")
        elif isinstance(item, CT_Tbl):
            table = Table(item, document)
            for row in table.rows:
                cells: list[str] = []
                for cell in row.cells:
                    cell_text = clean_extracted_text(cell.text).replace("\n", " / ")
                    if cell_text and (not cells or cells[-1] != cell_text):
                        cells.append(cell_text)
                if cells:
                    lines.append(" | ".join(cells))
                    lines.append("")
    return lines


def _extract_html_lines(path: Path) -> list[str]:
    try:
        from bs4 import BeautifulSoup
    except ImportError as exc:
        raise ParseError("缺少 beautifulsoup4，无法解析 HTML 聊天记录。") from exc

    html = safe_read_text(path)
    try:
        soup = BeautifulSoup(html, "html.parser")
    except Exception as exc:
        raise ParseError("HTML 文件无法解析，请确认文件编码与内容完整。") from exc
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    for break_tag in soup.find_all("br"):
        break_tag.replace_with("\n")
    paragraph_marker = "CASEWORK_PARAGRAPH_BREAK_7E9D"
    for block_tag in soup.find_all(["p", "li", "blockquote", "article", "section"]):
        block_tag.insert_before(paragraph_marker)
        block_tag.insert_after(paragraph_marker)
    text = soup.get_text("\n", strip=True)
    lines: list[str] = []
    for raw_line in text.splitlines():
        if paragraph_marker in raw_line:
            if lines and lines[-1] != "":
                lines.append("")
            continue
        stripped = raw_line.strip()
        if stripped:
            lines.append(stripped)
    return lines


def _read_chat_lines(path: Path) -> list[str]:
    suffix = path.suffix.casefold()
    if suffix == ".docx":
        return _extract_docx_lines(path)
    if suffix in {".html", ".htm"}:
        return _extract_html_lines(path)
    text = clean_extracted_text(safe_read_text(path))
    return text.splitlines()


def _next_nonempty_line(lines: list[str], current_index: int) -> str | None:
    for candidate in lines[current_index + 1 :]:
        stripped = candidate.strip()
        if stripped:
            return stripped
    return None


def _parse_chat_messages(
    lines: list[str],
    *,
    fallback_time: ParsedTimestamp,
) -> list[dict[str, Any]]:
    """将聊天行流拆成消息，兼容时间戳行、企业微信字段块和“发言人: 内容”格式。"""

    messages: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None

    def start_message(parsed_time: ParsedTimestamp | None = None) -> dict[str, Any]:
        nonlocal current
        current = {
            "time": parsed_time or fallback_time,
            "has_explicit_time": parsed_time is not None,
            "speaker": None,
            "lines": [],
        }
        return current

    def finish_message() -> None:
        nonlocal current
        if current is not None and current["lines"]:
            messages.append(current)
        current = None

    for index, raw_line in enumerate(lines):
        line = raw_line.strip()
        if not line:
            if current is not None and current["lines"]:
                finish_message()
            continue

        speaker_metadata = re.match(
            r"^(?:发言人|发送人|发送者|昵称)\s*[:：]\s*(.+)$", line
        )
        if speaker_metadata:
            speaker = speaker_metadata.group(1).strip()
            if current is None or current["lines"]:
                finish_message()
                start_message()
            assert current is not None
            current["speaker"] = speaker
            continue

        time_metadata = re.match(r"^(?:消息|发送|聊天)?时间\s*[:：]\s*(.+)$", line)
        if time_metadata:
            parsed_time = extract_timestamp_from_text(time_metadata.group(1))
            if parsed_time is not None:
                if current is None or current["lines"]:
                    finish_message()
                    start_message(parsed_time)
                else:
                    assert current is not None
                    current["time"] = parsed_time
                    current["has_explicit_time"] = True
                continue

        content_metadata = re.match(r"^(?:消息)?内容\s*[:：]\s*(.*)$", line)
        if content_metadata:
            if current is None or (current["lines"] and current["has_explicit_time"]):
                finish_message()
                start_message()
            assert current is not None
            body = content_metadata.group(1).strip()
            if body:
                current["lines"].append(body)
            continue

        timestamp_matches = find_timestamp_matches(line)
        if timestamp_matches:
            timestamp_match = timestamp_matches[0]
            if current is None or current["has_explicit_time"] or current["lines"]:
                finish_message()
                start_message(timestamp_match.parsed)
            elif not current["has_explicit_time"] and not current["lines"] and current["speaker"]:
                finish_message()
                start_message(timestamp_match.parsed)
            assert current is not None
            current["time"] = timestamp_match.parsed
            current["has_explicit_time"] = True

            leading = _strip_marker_decorations(line[: timestamp_match.start])
            tail = _strip_marker_decorations(line[timestamp_match.end :])
            if leading and _looks_like_speaker_only(leading):
                current["speaker"] = leading

            if tail:
                table_parts = [part.strip() for part in re.split(r"[|｜]", tail) if part.strip()]
                if len(table_parts) >= 2 and _looks_like_speaker_only(table_parts[0]):
                    current["speaker"] = table_parts[0]
                    current["lines"].append(" ".join(table_parts[1:]))
                else:
                    speaker_and_body = _split_speaker_prefix(tail)
                    if speaker_and_body is not None:
                        current["speaker"] = speaker_and_body[0]
                        if speaker_and_body[1]:
                            current["lines"].append(speaker_and_body[1])
                    elif _looks_like_speaker_only(tail):
                        current["speaker"] = tail
                    else:
                        current["lines"].append(tail)
            continue

        speaker_and_body = _split_speaker_prefix(line)
        if speaker_and_body is not None:
            if current is None or current["lines"]:
                finish_message()
                start_message()
            assert current is not None
            current["speaker"] = speaker_and_body[0]
            if speaker_and_body[1]:
                current["lines"].append(speaker_and_body[1])
            continue

        if current is None:
            start_message()
        assert current is not None
        if (
            current["has_explicit_time"]
            and not current["speaker"]
            and not current["lines"]
            and _looks_like_speaker_only(line)
        ):
            next_line = _next_nonempty_line(lines, index)
            if next_line is not None and not find_timestamp_matches(next_line):
                current["speaker"] = line
                continue
        current["lines"].append(line)

    finish_message()
    return messages


def _parse_chat_file(
    path: Path,
    case_dir: Path,
    file_hash: str,
    source_type: str,
) -> list[dict[str, Any]]:
    del file_hash
    lines = _read_chat_lines(path)
    fallback_time = file_mtime_timestamp(path)
    messages = _parse_chat_messages(lines, fallback_time=fallback_time)
    relative_path = to_posix_relative(path, case_dir)
    events: list[dict[str, Any]] = []
    for message_index, message in enumerate(messages, start=1):
        content = clean_extracted_text("\n".join(message["lines"]))
        if not content:
            continue
        events.append(
            _make_event(
                timestamp=message["time"],
                source_type=source_type,
                speaker_or_author=message["speaker"] or path.name,
                content=content,
                relative_path=relative_path,
                location=f"第{message_index}条消息",
            )
        )
    return events


def _run_ocr(image_path: Path, case_dir: Path) -> str:
    global _OCR_ENGINE, _OCR_INITIALIZATION_FAILED
    global _SKILL_OCR_DISABLED_REASON, _OCR_PROVIDER_NOTICE_SHOWN

    if resolve_ocr_provider() == "skill" and _SKILL_OCR_DISABLED_REASON is None:
        if not _OCR_PROVIDER_NOTICE_SHOWN:
            print(
                "OCR 提示：检测到 PaddleOCR 转换 skill，本批次将调用托管 API；"
                "设置 CASEWORK_OCR_PROVIDER=local 可强制仅使用本地 OCR。"
            )
            _OCR_PROVIDER_NOTICE_SHOWN = True
        try:
            return run_skill_ocr(image_path, case_dir)
        except OcrSkillError as exc:
            if get_ocr_provider_mode() == "skill":
                raise ParseError(f"PaddleOCR 转换 skill 调用失败：{exc}") from exc
            _SKILL_OCR_DISABLED_REASON = str(exc)
            print(
                f"OCR 提示：PaddleOCR 转换 skill 暂不可用（{exc}），"
                "本批次后续 OCR 将自动使用本地 RapidOCR。"
            )

    if _OCR_INITIALIZATION_FAILED:
        raise ParseError("本地 OCR 初始化失败，请重新创建虚拟环境并安装依赖。")
    if _OCR_ENGINE is None:
        try:
            from rapidocr_onnxruntime import RapidOCR
        except ImportError as exc:
            raise ParseError("缺少 rapidocr_onnxruntime，无法执行本地 OCR。") from exc
        try:
            _OCR_ENGINE = RapidOCR()
        except Exception as exc:
            _OCR_INITIALIZATION_FAILED = True
            raise ParseError("本地 OCR 模型初始化失败，请检查虚拟环境依赖是否完整。") from exc

    try:
        result, _elapsed = _OCR_ENGINE(str(image_path))
    except Exception as exc:
        raise ParseError("图片 OCR 执行失败，请确认图片未损坏且格式可读取。") from exc
    if not result:
        return ""

    text_parts: list[str] = []
    for item in result:
        if not isinstance(item, (list, tuple)) or len(item) < 2:
            continue
        text_value = item[1]
        if isinstance(text_value, str) and text_value.strip():
            text_parts.append(text_value.strip())
    return clean_extracted_text("\n".join(text_parts))


def _ensure_cache_child(case_dir: Path, cache_child: Path) -> None:
    cache_base = case_dir / CACHE_DIR_NAME
    if cache_base.is_symlink():
        raise ParseError("检测到 .tmp_cache 为符号链接，为保护原始证据已停止写入。")
    cache_root = cache_base.resolve()
    resolved_parent = cache_child.parent.resolve()
    try:
        resolved_parent.relative_to(cache_root)
    except ValueError as exc:
        raise ParseError("缓存路径超出案件临时目录，已停止写入。") from exc
    if cache_child.is_symlink():
        raise ParseError("检测到缓存符号链接，为保护原始证据已停止写入。")


def _parse_pdf(
    path: Path,
    case_dir: Path,
    file_hash: str,
) -> list[dict[str, Any]]:
    try:
        import pymupdf
    except ImportError as exc:
        raise ParseError("缺少 PyMuPDF，无法解析 PDF 文档。") from exc

    try:
        document = pymupdf.open(str(path))
    except Exception as exc:
        raise ParseError("PDF 文件无法打开，可能已损坏。") from exc

    events: list[dict[str, Any]] = []
    relative_path = to_posix_relative(path, case_dir)
    page_cache_dir = (
        case_dir
        / CACHE_DIR_NAME
        / "pdf_pages"
        / f"{safe_component(path.stem)}_{file_hash[:10]}"
    )
    try:
        if document.needs_pass:
            raise ParseError("PDF 已加密，无法直接读取，请先人工确认访问权限。")
        for page in document:
            page_number = page.number + 1
            try:
                raw_text = clean_extracted_text(page.get_text("text", sort=True))
            except Exception as exc:
                raise ParseError(f"PDF 第{page_number}页文本提取失败。") from exc

            final_text = raw_text
            preview_image = ""
            if _effective_character_count(raw_text) < 20:
                _ensure_cache_child(case_dir, page_cache_dir)
                page_cache_dir.mkdir(parents=True, exist_ok=True)
                page_image = page_cache_dir / f"page_{page_number:04d}.png"
                _ensure_cache_child(case_dir, page_image)
                try:
                    pixmap = page.get_pixmap(matrix=pymupdf.Matrix(2.0, 2.0), alpha=False)
                    pixmap.save(str(page_image))
                except Exception as exc:
                    raise ParseError(f"PDF 第{page_number}页渲染失败，无法进行扫描页 OCR。") from exc
                ocr_text = _run_ocr(page_image, case_dir)
                if ocr_text:
                    final_text = ocr_text
                preview_image = to_posix_relative(page_image, case_dir)

            if not final_text:
                continue
            timestamp = _fallback_timestamp_with_text(path, final_text)
            events.append(
                _make_event(
                    timestamp=timestamp,
                    source_type="pdf",
                    speaker_or_author=path.name,
                    content=final_text,
                    relative_path=relative_path,
                    location=f"第{page_number}页",
                    preview_image=preview_image,
                )
            )
    finally:
        document.close()
    return events


def _parse_image(
    path: Path,
    case_dir: Path,
    file_hash: str,
) -> list[dict[str, Any]]:
    del file_hash
    content = _run_ocr(path, case_dir)
    if not content:
        return []
    timestamp = _fallback_timestamp_with_text(path, content)
    return [
        _make_event(
            timestamp=timestamp,
            source_type="image_ocr",
            speaker_or_author=path.name,
            content=content,
            relative_path=to_posix_relative(path, case_dir),
            location="整图",
        )
    ]


def _run_ffmpeg(arguments: list[str], failure_message: str) -> None:
    try:
        completed = subprocess.run(
            arguments,
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except OSError as exc:
        raise ParseError(f"{failure_message} 无法启动本机 ffmpeg。") from exc
    if completed.returncode != 0:
        raise ParseError(f"{failure_message}（ffmpeg 退出码 {completed.returncode}）。")


def _wav_duration(wav_path: Path) -> float:
    try:
        with wave.open(str(wav_path), "rb") as handle:
            frame_rate = handle.getframerate()
            if frame_rate <= 0:
                return 0.0
            return handle.getnframes() / float(frame_rate)
    except (OSError, wave.Error):
        return 0.0


def _probe_media_duration(path: Path, ffprobe: str) -> float | None:
    try:
        completed = subprocess.run(
            [
                ffprobe,
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                str(path),
            ],
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if completed.returncode == 0:
            return float(completed.stdout.strip().splitlines()[0])
    except (OSError, ValueError, IndexError):
        return None
    return None


def _probe_duration_with_ffmpeg(path: Path, ffmpeg: str) -> float | None:
    """ffprobe 不存在时，从 ffmpeg 的中文/英文媒体信息行读取总时长。"""

    try:
        completed = subprocess.run(
            [ffmpeg, "-hide_banner", "-i", str(path)],
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        matched = re.search(
            r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)",
            completed.stderr,
        )
        if matched:
            hours, minutes, seconds = matched.groups()
            return int(hours) * 3600 + int(minutes) * 60 + float(seconds)
    except (OSError, ValueError):
        return None
    return None


def _extract_audio(
    source_path: Path,
    case_dir: Path,
    file_hash: str,
    ffmpeg: str,
    failure_message: str,
) -> Path:
    audio_dir = case_dir / CACHE_DIR_NAME / "audio"
    _ensure_cache_child(case_dir, audio_dir)
    audio_dir.mkdir(parents=True, exist_ok=True)
    output_path = audio_dir / f"{safe_component(source_path.stem)}_{file_hash[:10]}.wav"
    _ensure_cache_child(case_dir, output_path)
    _run_ffmpeg(
        [
            ffmpeg,
            "-nostdin",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-i",
            str(source_path),
            "-vn",
            "-ac",
            "1",
            "-ar",
            "16000",
            "-c:a",
            "pcm_s16le",
            str(output_path),
        ],
        failure_message,
    )
    if not output_path.exists() or output_path.stat().st_size == 0:
        raise ParseError(f"{failure_message} 未能生成有效音频缓存。")
    return output_path


def _extract_video_frames(
    source_path: Path,
    case_dir: Path,
    file_hash: str,
    ffmpeg: str,
) -> list[Path]:
    frames_dir = (
        case_dir
        / CACHE_DIR_NAME
        / "frames"
        / f"{safe_component(source_path.stem)}_{file_hash[:10]}"
    )
    _ensure_cache_child(case_dir, frames_dir)
    if frames_dir.exists() and not frames_dir.is_symlink():
        shutil.rmtree(frames_dir)
    frames_dir.mkdir(parents=True, exist_ok=True)
    output_pattern = frames_dir / "frame_%06d.png"
    _run_ffmpeg(
        [
            ffmpeg,
            "-nostdin",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-i",
            str(source_path),
            "-vf",
            "select='isnan(prev_selected_t)+gte(t-prev_selected_t,5)'",
            "-fps_mode",
            "vfr",
            str(output_pattern),
        ],
        "视频抽帧失败",
    )
    return sorted(frames_dir.glob("frame_*.png"))


def _transcribe_audio(
    audio_path: Path,
    case_dir: Path,
) -> tuple[list[tuple[float, str]], str]:
    """返回语音片段与提示；模型缓存被限制在案件 .tmp_cache 内。"""

    try:
        from faster_whisper import WhisperModel
    except ImportError:
        return [], "本地未安装 faster-whisper，已保留 16kHz 单声道音频锚点。"

    model_name = "small"
    model_cache = case_dir / CACHE_DIR_NAME / "models" / "faster-whisper"
    _ensure_cache_child(case_dir, model_cache)
    model_cache.mkdir(parents=True, exist_ok=True)
    try:
        model = WhisperModel(
            model_name,
            device="cpu",
            compute_type="int8",
            download_root=str(model_cache),
        )
        segments, _info = model.transcribe(str(audio_path), vad_filter=True)
        transcript_segments: list[tuple[float, str]] = []
        for segment in segments:
            text = clean_extracted_text(segment.text)
            if text:
                transcript_segments.append((float(segment.start), text))
        if transcript_segments:
            return transcript_segments, ""
        return [], "语音转写未得到有效文本，已保留 16kHz 单声道音频锚点。"
    except Exception:
        return [], "本地语音转写未能完成，已保留 16kHz 单声道音频锚点。"


def _audio_events(
    *,
    audio_path: Path,
    duration: float,
    warning: str,
    base_timestamp: ParsedTimestamp,
    relative_path: str,
    author: str,
    case_dir: Path,
) -> list[dict[str, Any]]:
    segments, transcription_warning = _transcribe_audio(audio_path, case_dir)
    warnings = "; ".join(item for item in (warning, transcription_warning) if item)
    cached_audio = to_posix_relative(audio_path, case_dir)
    if segments:
        return [
            _make_event(
                timestamp=base_timestamp,
                source_type="audio",
                speaker_or_author=author,
                content=text,
                relative_path=relative_path,
                location=format_duration(offset_seconds),
                preview_image=cached_audio,
            )
            for offset_seconds, text in segments
        ]
    summary = f"音频已保存供后续转写或人工收听，时长 {format_duration(duration)}。"
    if warnings:
        summary = f"{summary}{warnings}"
    return [
        _make_event(
            timestamp=base_timestamp,
            source_type="audio",
            speaker_or_author=author,
            content=summary,
            relative_path=relative_path,
            location="00:00:00",
            preview_image=cached_audio,
        )
    ]


def _parse_audio(
    path: Path,
    case_dir: Path,
    file_hash: str,
    ffmpeg: str,
) -> list[dict[str, Any]]:
    try:
        audio_path = _extract_audio(
            path,
            case_dir,
            file_hash,
            ffmpeg,
            "音频提取失败",
        )
    except ParseError as exc:
        raise ParseError("音频无法读取，请确认文件格式受 ffmpeg 支持且未损坏。") from exc
    duration = _wav_duration(audio_path)
    return _audio_events(
        audio_path=audio_path,
        duration=duration,
        warning="",
        base_timestamp=_fallback_timestamp_with_filename(path),
        relative_path=to_posix_relative(path, case_dir),
        author=path.name,
        case_dir=case_dir,
    )


def _parse_video(
    path: Path,
    case_dir: Path,
    file_hash: str,
    ffmpeg: str,
) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    relative_path = to_posix_relative(path, case_dir)
    base_timestamp = _fallback_timestamp_with_filename(path)
    warnings: list[str] = []

    audio_path: Path | None = None
    try:
        audio_path = _extract_audio(
            path,
            case_dir,
            file_hash,
            ffmpeg,
            "视频音轨提取失败",
        )
    except ParseError:
        warnings.append("该视频未检测到可提取音轨。")

    frames = _extract_video_frames(path, case_dir, file_hash, ffmpeg)
    for frame_index, frame_path in enumerate(frames):
        frame_text = _run_ocr(frame_path, case_dir)
        if not frame_text:
            continue
        offset_seconds = frame_index * 5
        events.append(
            _make_event(
                timestamp=base_timestamp,
                source_type="video_ocr",
                speaker_or_author=path.name,
                content=frame_text,
                relative_path=relative_path,
                location=format_duration(offset_seconds),
                preview_image=to_posix_relative(frame_path, case_dir),
            )
        )

    if audio_path is not None:
        duration = _wav_duration(audio_path)
        events.extend(
            _audio_events(
                audio_path=audio_path,
                duration=duration,
                warning="",
                base_timestamp=base_timestamp,
                relative_path=relative_path,
                author=path.name,
                case_dir=case_dir,
            )
        )
    elif not events:
        ffprobe = shutil.which("ffprobe")
        duration = (
            _probe_media_duration(path, ffprobe)
            if ffprobe
            else _probe_duration_with_ffmpeg(path, ffmpeg)
        )
        warning = "\n".join(warnings) if warnings else ""
        events.append(
            _make_event(
                timestamp=base_timestamp,
                source_type="video_ocr",
                speaker_or_author=path.name,
                content=(
                    f"已完成每 5 秒抽帧与音轨检测，未识别到录屏文字或音频，"
                    f"视频时长 {format_duration(duration)}。{warning}"
                ),
                relative_path=relative_path,
                location="00:00:00",
            )
        )
    return events


def _parse_other(path: Path, case_dir: Path) -> list[dict[str, Any]]:
    return [
        _make_event(
            timestamp=file_mtime_timestamp(path),
            source_type="other",
            speaker_or_author=path.name,
            content="暂不支持自动解析此文件格式，已保留原始文件供人工查看。",
            relative_path=to_posix_relative(path, case_dir),
            location="整文件",
        )
    ]


def parse_file(
    path: Path,
    case_dir: Path,
    file_hash: str,
) -> ParseOutcome:
    """按扩展名分发到对应解析器；单个文件失败由上层记录后继续处理其他文件。"""

    suffix = path.suffix.casefold()
    try:
        if suffix in CHAT_DOCX_EXTENSIONS:
            events = _parse_chat_file(path, case_dir, file_hash, "chat_docx")
            message = f"解析完成，共生成 {len(events)} 条事件。"
            return ParseOutcome(events, "processed", message)
        if suffix in CHAT_TEXT_EXTENSIONS:
            events = _parse_chat_file(path, case_dir, file_hash, "other")
            message = f"解析完成，共生成 {len(events)} 条事件。"
            return ParseOutcome(events, "processed", message)
        if suffix in PDF_EXTENSIONS:
            events = _parse_pdf(path, case_dir, file_hash)
            message = f"解析完成，共生成 {len(events)} 条事件。"
            return ParseOutcome(events, "processed", message)
        if suffix in IMAGE_EXTENSIONS:
            events = _parse_image(path, case_dir, file_hash)
            message = (
                f"OCR 完成，共生成 {len(events)} 条事件。"
                if events
                else "OCR 完成，未识别到有效文字。"
            )
            return ParseOutcome(events, "processed", message)
        if suffix in VIDEO_EXTENSIONS or suffix in AUDIO_EXTENSIONS:
            ffmpeg = find_ffmpeg_executable()
            if ffmpeg is None:
                return ParseOutcome([], "skipped_missing_ffmpeg", FFMPEG_MISSING_MESSAGE)
            if suffix in VIDEO_EXTENSIONS:
                events = _parse_video(path, case_dir, file_hash, ffmpeg)
                message = f"视频抽帧与音轨处理完成，共生成 {len(events)} 条事件。"
            else:
                events = _parse_audio(path, case_dir, file_hash, ffmpeg)
                message = f"音频提取完成，共生成 {len(events)} 条事件。"
            return ParseOutcome(events, "processed", message)

        events = _parse_other(path, case_dir)
        return ParseOutcome(events, "processed", "文件已登记为待人工查看材料。")
    except ParseError:
        raise
    except Exception as exc:
        raise ParseError("解析过程中发生未预期错误，已保留其余材料并继续处理。") from exc
