"""可选 OCR 通道：调用用户制作的 PaddleOCR 转换 skill，并保持本地回退能力。"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from .utils import (
    APP_ROOT,
    CACHE_DIR_NAME,
    clean_extracted_text,
    safe_component,
    sha256_file,
)

SKILL_SCRIPT_RELATIVE = Path(
    "paddleocr-pdf-to-markdown/scripts/pdf_to_markdown.py"
)


class OcrSkillError(RuntimeError):
    """转换 skill 无法调用或未产出结果时的中文错误。"""


def find_ocr_skill_script() -> Path | None:
    """查找用户制作的转换 skill；支持环境变量覆盖。"""

    candidates: list[Path] = []
    override = os.environ.get("CASEWORK_OCR_SKILL_DIR", "").strip()
    if override:
        override_path = Path(override).expanduser()
        candidates.extend(
            [
                override_path,
                override_path / "scripts" / "pdf_to_markdown.py",
                override_path / "pdf_to_markdown.py",
            ]
        )
    candidates.append(Path.home() / ".codex" / "skills" / SKILL_SCRIPT_RELATIVE)
    for candidate in candidates:
        if candidate.is_file():
            return candidate.resolve()
    return None


def get_ocr_provider_mode() -> str:
    mode = os.environ.get("CASEWORK_OCR_PROVIDER", "auto").strip().casefold()
    return mode if mode in {"auto", "local", "skill"} else "auto"


def resolve_ocr_provider() -> str:
    """返回本次应使用的 OCR 通道：skill 或 local。"""

    mode = get_ocr_provider_mode()
    if mode == "local":
        return "local"
    if find_ocr_skill_script() is None:
        return "local"
    if not os.environ.get("PADDLEOCR_ACCESS_TOKEN", "").strip():
        return "local"
    return "skill"


def describe_ocr_provider() -> tuple[str, str]:
    """不调用 API，返回当前配置下 OCR 通道的中文说明。"""

    mode = get_ocr_provider_mode()
    script = find_ocr_skill_script()
    token_ready = bool(os.environ.get("PADDLEOCR_ACCESS_TOKEN", "").strip())
    if mode == "local":
        return "local", "已设置为仅使用本地 RapidOCR，不调用云端 API"
    if mode == "skill":
        if script is None:
            return "skill", "已强制使用 PaddleOCR 转换 skill，但未找到 skill 脚本"
        if not token_ready:
            return "skill", "已强制使用 PaddleOCR 转换 skill，但未配置 PADDLEOCR_ACCESS_TOKEN"
        return "skill", "已强制使用 PaddleOCR 转换 skill（托管 API）"
    if script is not None and token_ready:
        return "skill", "已发现 PaddleOCR 转换 skill 与 Token，将优先使用托管 API，失败自动回退本地 OCR"
    return "local", "未检测到完整的 skill 配置，将使用本地 RapidOCR"


def _skill_timeout() -> int:
    raw_value = os.environ.get("CASEWORK_OCR_SKILL_TIMEOUT", "1900").strip()
    try:
        timeout = int(raw_value)
    except ValueError:
        timeout = 1900
    return min(max(timeout, 30), 7200)


def run_skill_ocr(image_path: Path, case_dir: Path) -> str:
    """通过转换 skill 识别单张图片，并把 Markdown 与资源写入案件缓存。"""

    script = find_ocr_skill_script()
    if script is None:
        raise OcrSkillError("未找到 PaddleOCR 转换 skill 脚本。")
    if not os.environ.get("PADDLEOCR_ACCESS_TOKEN", "").strip():
        raise OcrSkillError("未配置 PADDLEOCR_ACCESS_TOKEN，无法调用 PaddleOCR 托管 OCR。")

    source_path = image_path.resolve(strict=True)
    resolved_case = case_dir.resolve(strict=True)
    cache_base = resolved_case / CACHE_DIR_NAME
    if cache_base.is_symlink():
        raise OcrSkillError("检测到 .tmp_cache 为符号链接，为保护原始证据已停止 OCR。")
    output_dir = (
        cache_base
        / "ocr_skill"
        / f"{safe_component(source_path.stem)}_{sha256_file(source_path)[:10]}"
    )
    output_dir.mkdir(parents=True, exist_ok=True)
    expected_markdown = output_dir / source_path.with_suffix(".md").name

    command = [
        sys.executable,
        str(script),
        str(source_path),
        "--include-images",
        "--no-recursive",
        "--overwrite",
        "--output-dir",
        str(output_dir),
        "--workers",
        "1",
    ]
    try:
        completed = subprocess.run(
            command,
            cwd=str(APP_ROOT),
            env=os.environ.copy(),
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=_skill_timeout(),
        )
    except subprocess.TimeoutExpired as exc:
        raise OcrSkillError("PaddleOCR 转换 skill 调用超时，请检查网络或稍后重试。") from exc
    except OSError as exc:
        raise OcrSkillError("PaddleOCR 转换 skill 无法启动，请检查 Python 与 skill 文件。") from exc

    if completed.returncode != 0:
        raise OcrSkillError(
            "PaddleOCR 转换 skill 调用失败，请检查 Token、网络、文件大小或当日页数配额。"
        )
    if not expected_markdown.is_file():
        raise OcrSkillError("PaddleOCR 转换 skill 未生成预期的 Markdown 结果文件。")
    try:
        markdown = expected_markdown.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError) as exc:
        raise OcrSkillError("PaddleOCR 转换 skill 已返回结果，但 Markdown 无法读取。") from exc
    return clean_extracted_text(markdown)
