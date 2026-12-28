"""将案件梳理工作平台注册到本机 Agent 技能目录。"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
SKILL_NAME = "case-review-platform"
PROJECT_POINTER = ".project_root"


class InstallError(RuntimeError):
    """技能安装或同步失败时的中文错误。"""


def standard_skill_roots() -> list[Path]:
    roots: list[Path] = []
    codex_home = os.environ.get("CODEX_HOME", "").strip()
    if codex_home:
        roots.append(Path(codex_home).expanduser() / "skills")
    roots.extend(
        [
            Path.home() / ".codex" / "skills",
            Path.home() / ".workbuddy" / "skills",
            Path.home() / ".gemini" / "config" / "skills",
            Path.home() / ".agents" / "skills",
        ]
    )
    deduplicated: list[Path] = []
    seen: set[str] = set()
    for root in roots:
        key = os.path.normcase(str(root.expanduser().absolute()))
        if key not in seen:
            seen.add(key)
            deduplicated.append(root.expanduser())
    return deduplicated


def agent_name_for_root(root: Path) -> str:
    normalized = str(root).replace("\\", "/").casefold()
    if "/.workbuddy/" in normalized:
        return "WorkBuddy"
    if "/.gemini/config/skills" in normalized:
        return "Antigravity"
    if "/.codex/" in normalized:
        return "Codex"
    if "/.agents/" in normalized:
        return "通用 Agents"
    return "自定义 Agent"


def verify_project_files() -> None:
    required = (
        PROJECT_ROOT / "run.py",
        PROJECT_ROOT / "SKILL.md",
        PROJECT_ROOT / "src" / "06_generate_study_note.py",
    )
    missing = [str(path) for path in required if not path.is_file()]
    if missing:
        raise InstallError("项目不完整，缺少必要文件：" + "、".join(missing))
    skill_text = (PROJECT_ROOT / "SKILL.md").read_text(encoding="utf-8")
    if "name: case-review-platform" not in skill_text or "场景 A" not in skill_text:
        raise InstallError("SKILL.md 缺少标准技能名称或场景路由，已停止安装。")


def registration_state(target: Path) -> str:
    if not target.exists() and not target.is_symlink():
        return "未注册"
    if target.is_symlink():
        try:
            resolved = target.resolve(strict=True)
        except OSError:
            return "失效符号链接"
        return "已链接到当前项目" if resolved == PROJECT_ROOT else "被其他项目占用"
    if target.is_dir():
        pointer = target / PROJECT_POINTER
        if pointer.is_file():
            try:
                pointed = Path(pointer.read_text(encoding="utf-8").splitlines()[0]).expanduser().resolve()
            except (OSError, UnicodeError, IndexError):
                return "代理文件损坏"
            return "已同步代理到当前项目" if pointed == PROJECT_ROOT else "被其他项目占用"
        if (target / "SKILL.md").is_file():
            return "存在同名其他技能"
    return "存在同名冲突文件"


def _create_symlink_or_junction(target: Path, mode: str) -> str:
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        target.symlink_to(PROJECT_ROOT, target_is_directory=True)
        return "符号链接"
    except OSError as symlink_error:
        if mode == "symlink":
            raise InstallError(f"创建符号链接失败：{symlink_error}") from symlink_error
        if os.name == "nt":
            completed = subprocess.run(
                ["cmd", "/c", "mklink", "/J", str(target), str(PROJECT_ROOT)],
                check=False,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            if completed.returncode == 0 and target.exists():
                return "Windows 目录联接"
        return ""


def _write_copy_proxy(target: Path) -> str:
    target.mkdir(parents=True, exist_ok=True)
    try:
        source_skill = PROJECT_ROOT / "SKILL.md"
        content = source_skill.read_text(encoding="utf-8")
        temporary_skill = target / ".SKILL.md.install.tmp"
        temporary_skill.write_text(content, encoding="utf-8", newline="\n")
        os.replace(temporary_skill, target / "SKILL.md")
        pointer_temporary = target / ".project_root.install.tmp"
        pointer_temporary.write_text(str(PROJECT_ROOT) + "\n", encoding="utf-8", newline="\n")
        os.replace(pointer_temporary, target / PROJECT_POINTER)
    except OSError as exc:
        raise InstallError("写入技能代理文件失败，请检查目标目录权限。") from exc
    return "轻量代理同步"


def install_one(root: Path, mode: str) -> str:
    target = root / SKILL_NAME
    state = registration_state(target)
    if state in {"已链接到当前项目", "已同步代理到当前项目"}:
        if state == "已同步代理到当前项目":
            return _write_copy_proxy(target)
        return "已注册，无需重复操作"
    if state != "未注册":
        raise InstallError(
            f"{target} 已存在且不是本项目可管理的注册项（{state}），为防覆盖已停止。"
        )
    root.mkdir(parents=True, exist_ok=True)
    if mode in {"auto", "symlink"}:
        linked_mode = _create_symlink_or_junction(target, mode)
        if linked_mode:
            return linked_mode
    if mode in {"auto", "copy"}:
        return _write_copy_proxy(target)
    raise InstallError(f"不支持的安装模式：{mode}")


def _print_check(roots: list[Path]) -> None:
    print("本地 Agent 技能目录检测：")
    for root in roots:
        status = "存在" if root.is_dir() else "未创建"
        target_state = registration_state(root / SKILL_NAME)
        print(
            f"  - [{agent_name_for_root(root)}] {root}  [{status}]  "
            f"{SKILL_NAME}：{target_state}"
        )
    print(f"当前技能源：{PROJECT_ROOT}")


def _print_help() -> None:
    print("案件梳理工作平台 Skill 安装器")
    print("用法：python install_skill.py [--check] [--yes] [--target 技能根目录]... [--mode auto|symlink|copy]")
    print("  --check       只检测 Codex、WorkBuddy、Antigravity 等常见技能目录，不写入")
    print("  --yes         跳过交互确认，适合自动化")
    print("  --target DIR  注册到指定 Agent 技能根目录，可重复")
    print("  --mode auto   默认优先符号链接/Windows 目录联接，失败时写轻量代理")
    print("  --mode copy   只写 SKILL.md 与 .project_root 轻量代理，不复制案件和 .venv")


def main(arguments: list[str] | None = None) -> int:
    received = sys.argv[1:] if arguments is None else arguments
    if received in (["-h"], ["--help"]):
        _print_help()
        return 0
    check_only = False
    skip_confirmation = False
    mode = "auto"
    custom_targets: list[Path] = []
    index = 0
    while index < len(received):
        token = received[index]
        if token == "--check":
            check_only = True
            index += 1
            continue
        if token == "--yes":
            skip_confirmation = True
            index += 1
            continue
        if token == "--target" and index + 1 < len(received):
            custom_targets.append(Path(received[index + 1]).expanduser())
            index += 2
            continue
        if token == "--mode" and index + 1 < len(received):
            mode = received[index + 1].strip().casefold()
            if mode not in {"auto", "symlink", "copy"}:
                print("安装模式只能是 auto、symlink 或 copy。", file=sys.stderr)
                return 2
            index += 2
            continue
        print(f"无法识别或缺少值的参数：{token}", file=sys.stderr)
        return 2

    try:
        verify_project_files()
    except InstallError as exc:
        print(f"安装检查失败：{exc}", file=sys.stderr)
        return 1
    detected = standard_skill_roots()
    check_roots = custom_targets if custom_targets else detected
    if check_only:
        _print_check(check_roots)
        return 0
    if custom_targets:
        roots = custom_targets
    else:
        existing = [root for root in detected if root.is_dir()]
        roots = existing or [detected[0]]
    print(f"技能源目录：{PROJECT_ROOT}")
    print("将注册到：")
    for root in roots:
        print(f"  - {root / SKILL_NAME}（当前：{registration_state(root / SKILL_NAME)}）")
    print("注册方式：链接/junction 让技能始终读取本项目最新代码；无法链接时写入轻量 SKILL 代理并指向本项目。")
    if not skip_confirmation:
        try:
            confirmation = input("确认注册或同步以上技能位置？请输入 y 确认，其他输入取消：").strip().casefold()
        except (EOFError, KeyboardInterrupt):
            print("\n已取消技能注册。")
            return 0
        if confirmation not in {"y", "yes"}:
            print("未确认，已取消技能注册。")
            return 0
    failed = False
    for root in roots:
        try:
            result = install_one(root, mode)
            print(f"  [成功] {root / SKILL_NAME}：{result}")
        except InstallError as exc:
            failed = True
            print(f"  [失败] {root / SKILL_NAME}：{exc}", file=sys.stderr)
    if failed:
        return 1
    print("Skill 注册完成。新开或刷新 Agent 对话后，上传案件文件并使用自然语言即可触发。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
