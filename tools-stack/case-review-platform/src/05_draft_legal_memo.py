"""阶段三模板驱动型《案情简介与法律分析》生成器入口。"""

from __future__ import annotations

import sys
from pathlib import Path

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from src.legal_memo_engine import (
        MemoError,
        MemoGenerationResult,
        discover_templates,
        generate_legal_memo,
        parse_template,
        resolve_template_reference,
        validate_builtin_templates,
    )
    from src.utils import APP_ROOT, CASES_ROOT
else:
    from .legal_memo_engine import (
        MemoError,
        MemoGenerationResult,
        discover_templates,
        generate_legal_memo,
        parse_template,
        resolve_template_reference,
        validate_builtin_templates,
    )
    from .utils import APP_ROOT, CASES_ROOT


def format_template_list(templates: list[Path]) -> str:
    lines: list[str] = []
    for index, path in enumerate(templates, start=1):
        try:
            spec = parse_template(path)
            lines.append(
                f"  [{index}] {path.name}（{path.suffix.upper().lstrip('.')}，{len(spec.sections)} 节）"
            )
        except MemoError:
            lines.append(f"  [{index}] {path.name}（当前无法解析）")
    return "\n".join(lines)


def choose_template_interactive(templates_dir: Path = APP_ROOT / "templates") -> Path | None:
    """在终端列出 templates/ 中全部 DOCX/Markdown 模板供数字选择。"""

    templates = discover_templates(templates_dir)
    if not templates:
        print("未找到可用模板。请把历史案件的 .docx 或 .md 模板放入项目 templates/ 目录。")
        return None
    print("\n请选择文书模板：")
    print(format_template_list(templates))
    while True:
        try:
            selection = input("请输入模板序号（输入 0 返回）：").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n已取消模板选择。")
            return None
        if selection == "0":
            return None
        if selection.isdigit() and 1 <= int(selection) <= len(templates):
            return templates[int(selection) - 1]
        print("模板序号无效，请输入列表中显示的数字。")


def run_for_case(
    case_dir: Path,
    template: str | Path | None = None,
    *,
    allow_llm: bool = True,
    log_callback=print,
) -> MemoGenerationResult:
    """供菜单与命令行共用的生成流程。"""

    resolve_case = Path(case_dir).resolve()
    if not resolve_case.is_dir() or not (resolve_case / "01_raw_evidence").is_dir():
        raise MemoError(f"未找到标准案件工作区：{case_dir}")
    template_path = (
        resolve_template_reference(template)
        if template is not None
        else choose_template_interactive()
    )
    if template_path is None:
        raise MemoError("已取消模板选择，未生成法律文书。")
    return generate_legal_memo(
        resolve_case,
        template_path,
        allow_llm=allow_llm,
        log_callback=log_callback,
    )


def _print_help() -> None:
    print("阶段三《案情简介与法律分析》生成器")
    print("用法：python src/05_draft_legal_memo.py --list")
    print("      python src/05_draft_legal_memo.py --case 案件名或路径 [--template 模板名或序号] [--offline]")
    print("模板来自 templates/ 下的 .docx 与 .md；输出同时生成 Word 与 Markdown。")


def main(arguments: list[str] | None = None) -> int:
    received = sys.argv[1:] if arguments is None else arguments
    if received in (["-h"], ["--help"]):
        _print_help()
        return 0
    if received == ["--list"]:
        try:
            validate_builtin_templates(APP_ROOT / "templates")
        except MemoError as exc:
            print(f"模板检查失败：{exc}", file=sys.stderr)
            return 1
        print("可用模板：")
        print(format_template_list(discover_templates(APP_ROOT / "templates")))
        return 0

    allow_llm = "--offline" not in received
    cleaned = [item for item in received if item != "--offline"]
    case_argument = ""
    template_argument: str | None = None
    index = 0
    while index < len(cleaned):
        token = cleaned[index]
        if token == "--case" and index + 1 < len(cleaned):
            case_argument = cleaned[index + 1]
            index += 2
            continue
        if token == "--template" and index + 1 < len(cleaned):
            template_argument = cleaned[index + 1]
            index += 2
            continue
        print(f"无法识别的参数：{token}", file=sys.stderr)
        return 2
    if not case_argument:
        print("缺少 --case 参数。使用 --help 查看用法。", file=sys.stderr)
        return 2
    named_case = CASES_ROOT / case_argument
    case_path = named_case if named_case.exists() else Path(case_argument).expanduser()
    if not case_path.is_dir():
        print(f"未找到案件工作区：{case_argument}", file=sys.stderr)
        return 1
    if template_argument is None and not sys.stdin.isatty():
        print("非交互环境必须通过 --template 指定模板名称或序号。", file=sys.stderr)
        return 2
    try:
        result = run_for_case(
            case_path,
            template_argument,
            allow_llm=allow_llm,
        )
    except (MemoError, OSError) as exc:
        print(f"文书生成失败：{exc}", file=sys.stderr)
        return 1
    print(f"文书归档目录：{result.docx_path.parent}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
