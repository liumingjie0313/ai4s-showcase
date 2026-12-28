"""多模态统一转译器入口：单文件解析接口与案件级命令行入口。"""

from __future__ import annotations

import sys
from pathlib import Path

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from src.multimodal_engine import (
        SUPPORTED_EXTENSIONS,
        ParseError,
        ParseOutcome,
        parse_file,
    )
    from src.pipeline import PipelineError, process_case
    from src.utils import CASES_ROOT, sha256_file
else:
    from .multimodal_engine import (
        SUPPORTED_EXTENSIONS,
        ParseError,
        ParseOutcome,
        parse_file,
    )
    from .pipeline import PipelineError, process_case
    from .utils import CASES_ROOT, sha256_file


def parse_single_file(
    path: Path,
    case_dir: Path,
    file_hash: str | None = None,
) -> ParseOutcome:
    """供其他模块调用的单文件解析接口；未传入哈希时只读计算一次。"""

    source_path = Path(path)
    resolved_case = Path(case_dir).resolve()
    try:
        source_path.resolve().relative_to(resolved_case / "01_raw_evidence")
    except ValueError as exc:
        raise ParseError("待解析文件必须位于案件 01_raw_evidence 目录内。") from exc
    digest = file_hash or sha256_file(source_path)
    return parse_file(source_path, resolved_case, digest)


def _print_help() -> None:
    print("多模态统一转译器")
    print("用法：python src/02_multimodal_parser.py --case 案件名称或路径")
    print("本命令会扫描案件队列，并处理 DOCX、HTML、TXT、PDF、图片、音视频及未知格式文件。")
    print(f"当前支持扩展名：{', '.join(sorted(SUPPORTED_EXTENSIONS))}")


def main(arguments: list[str]) -> int:
    if arguments in (["-h"], ["--help"]):
        _print_help()
        return 0
    if len(arguments) != 2 or arguments[0] != "--case":
        print("参数不正确。请使用 --case 指定案件名称或路径；使用 --help 查看说明。", file=sys.stderr)
        return 2
    case_argument = arguments[1]
    named_case = CASES_ROOT / case_argument
    case_path = named_case if named_case.exists() else Path(case_argument).expanduser()
    if not case_path.is_dir() or not (case_path / "01_raw_evidence").is_dir():
        print(f"未找到标准案件工作区：{case_argument}", file=sys.stderr)
        return 1
    try:
        summary = process_case(case_path.resolve())
    except (PipelineError, ParseError, OSError) as exc:
        print(f"解析失败：{exc}", file=sys.stderr)
        return 1
    if summary.failed_files:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
