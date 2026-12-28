#!/usr/bin/env python3
"""
律师函 Skill 一键安装器
======================

将自包含的 lawyer-letter-skill 安装到 Codex / Antigravity / WorkBuddy / OpenCode
的 Skill 发现目录，自动适配各平台路径规范，并在安装后验证。

核心机制：
    本 Skill 遵循 Agent Skills 开放标准（SKILL.md + YAML frontmatter）。
    Codex 与 Antigravity 共用 ~/.agents/skills/ 目录，因此"codex + antigravity"
    一次安装即可双平台共用。脚本从 __file__ 推导 PROJECT_ROOT，安装后自包含运行。

用法示例：
    # 一次安装到 Codex + Antigravity（用户级，软链接，推荐）
    python3 install.py --platform all

    # 仅 Codex 项目级安装（复制模式）
    python3 install.py --platform codex --scope project --project-root /path/to/repo --method copy

    # 仅 Antigravity 全局安装
    python3 install.py --platform antigravity --scope user

    # 预览将要执行的操作（不实际安装）
    python3 install.py --platform all --dry-run

    # 查看各平台安装目录
    python3 install.py --show-paths

注意事项：
    - 软链接模式（symlink）：源目录移动/删除会导致 Skill 失效，但更新源码即时生效。
    - 复制模式（copy）：完全独立，可安全移动分发包；源码更新后需重新安装。
    - 凭证 PADDLEOCR_ACCESS_TOKEN 由用户在 shell 中自行设置，本脚本绝不写入。
"""

import argparse
import json
import os
import shutil
import sys
from datetime import datetime

SKILL_NAME = "lawyer-letter-skill"

# 平台 -> Skill 发现目录模板（{home}/{project} 占位）
PLATFORM_PATHS = {
    "codex": {
        "user": os.path.join("~", ".agents", "skills", SKILL_NAME),
        "project": os.path.join("{project}", ".agents", "skills", SKILL_NAME),
        "note": "Codex 用户级 ~/.agents/skills/；项目级 <repo>/.agents/skills/",
    },
    "antigravity": {
        "user": os.path.join("~", ".gemini", "config", "skills", SKILL_NAME),
        "project": os.path.join("{project}", ".agents", "skills", SKILL_NAME),
        "note": "Antigravity 全局 ~/.gemini/config/skills/；工作区 <workspace>/.agents/skills/",
    },
    "workbuddy": {
        "user": os.path.join("~", ".workbuddy", "skills", SKILL_NAME),
        "project": os.path.join("{project}", ".workbuddy", "skills", SKILL_NAME),
        "note": "WorkBuddy 用户级 ~/.workbuddy/skills/",
    },
    "opencode": {
        "user": os.path.join("~", ".config", "opencode", "skills", SKILL_NAME),
        "project": os.path.join("{project}", ".opencode", "skills", SKILL_NAME),
        "note": "OpenCode 用户级 ~/.config/opencode/skills/；项目级 <project>/.opencode/skills/",
    },
}

# --platform all 展开为这些平台（Codex 与 Antigravity 项目级共用 .agents/skills）
PLATFORM_ALL = ["codex", "antigravity"]


def find_payload():
    """定位 payload/lawyer-letter-skill 目录"""
    here = os.path.dirname(os.path.abspath(__file__))
    # 安装器可能位于分发包根目录，也可能位于 adapters/ 下
    candidates = [
        os.path.join(here, "payload", SKILL_NAME),
        os.path.join(os.path.dirname(here), "payload", SKILL_NAME),
        os.path.join(here, SKILL_NAME),
    ]
    for c in candidates:
        if os.path.isfile(os.path.join(c, "SKILL.md")):
            return os.path.abspath(c)
    return None


def resolve_target(platform, scope, project_root):
    """解析平台的目标安装路径"""
    tpl = PLATFORM_PATHS[platform][scope]
    if "{project}" in tpl:
        if not project_root:
            return None
        return os.path.abspath(os.path.expanduser(tpl.replace("{project}", project_root)))
    return os.path.abspath(os.path.expanduser(tpl))


def expand_platforms(platform):
    if platform == "all":
        return PLATFORM_ALL
    return [platform]


def check_skill_manifest(skill_dir):
    """校验 SKILL.md 的 frontmatter 完整性"""
    manifest = os.path.join(skill_dir, "SKILL.md")
    if not os.path.isfile(manifest):
        return False, "缺少 SKILL.md"
    with open(manifest, "r", encoding="utf-8") as f:
        content = f.read()
    if not content.startswith("---"):
        return False, "SKILL.md 缺少 YAML frontmatter"
    header = content.split("---", 2)
    if len(header) < 3:
        return False, "frontmatter 格式不完整"
    fm = header[1]
    if "name:" not in fm:
        return False, "frontmatter 缺少 name 字段"
    if "description:" not in fm:
        return False, "frontmatter 缺少 description 字段"
    return True, "manifest 合法"


def verify_install(target):
    """安装后验证"""
    checks = []
    manifest_ok, msg = check_skill_manifest(target)
    checks.append({"item": "SKILL.md frontmatter", "passed": manifest_ok, "detail": msg})

    required_dirs = ["core", "knowledge", "scripts", "config"]
    for d in required_dirs:
        exists = os.path.isdir(os.path.join(target, d))
        checks.append({"item": f"目录 {d}/", "passed": exists, "detail": "存在" if exists else "缺失"})

    # 抽查关键脚本语法
    key_script = os.path.join(target, "scripts", "amount_calculator", "calculate.py")
    script_ok = os.path.isfile(key_script)
    if script_ok:
        import subprocess
        r = subprocess.run([sys.executable, "-m", "py_compile", key_script],
                           capture_output=True, text=True)
        script_ok = r.returncode == 0
    checks.append({"item": "金额计算脚本语法", "passed": script_ok,
                   "detail": "通过" if script_ok else "失败"})

    all_ok = all(c["passed"] for c in checks)
    return all_ok, checks


def do_install(platform, scope, method, project_root, dry_run, force):
    payload = find_payload()
    if not payload:
        print("错误：未找到 payload/lawyer-letter-skill 目录。", file=sys.stderr)
        print("请确保在分发包根目录或 adapters/ 目录下运行本脚本。", file=sys.stderr)
        return 1

    # 校验 payload
    ok, msg = check_skill_manifest(payload)
    if not ok:
        print(f"错误：payload 校验失败 - {msg}", file=sys.stderr)
        return 1

    platforms = expand_platforms(platform)
    print(f"源目录 (payload): {payload}")
    print(f"安装模式: {method} | 作用域: {scope}")
    if dry_run:
        print("[DRY-RUN] 以下为预览，不实际写入\n")

    results = []
    for pf in platforms:
        target = resolve_target(pf, scope, project_root)
        if not target:
            print(f"跳过 [{pf}]：未指定 --project-root（项目级安装必需）", file=sys.stderr)
            results.append({"platform": pf, "status": "skipped", "reason": "缺少 project-root"})
            continue

        print(f"\n--- 平台: {pf} ---")
        print(f"目标: {target}")

        if dry_run:
            action = "创建软链接" if method == "symlink" else "复制目录"
            print(f"[DRY-RUN] 将{action} -> {target}")
            results.append({"platform": pf, "status": "dry-run", "target": target})
            continue

        # 处理已存在的目标
        if os.path.lexists(target):
            if not force:
                print(f"跳过：目标已存在（使用 --force 覆盖）: {target}", file=sys.stderr)
                results.append({"platform": pf, "status": "skipped", "reason": "目标已存在"})
                continue
            if os.path.islink(target):
                os.unlink(target)
            elif os.path.isdir(target):
                shutil.rmtree(target)
            else:
                os.remove(target)

        os.makedirs(os.path.dirname(target), exist_ok=True)
        try:
            if method == "symlink":
                os.symlink(payload, target)
            else:
                shutil.copytree(payload, target)
        except Exception as e:
            print(f"安装失败: {e}", file=sys.stderr)
            results.append({"platform": pf, "status": "failed", "error": str(e)})
            continue

        # 验证
        verify_ok, checks = verify_install(target)
        for c in checks:
            mark = "OK" if c["passed"] else "FAIL"
            print(f"  [{mark}] {c['item']}: {c['detail']}")
        status = "installed" if verify_ok else "installed_with_warnings"
        results.append({"platform": pf, "status": status, "target": target, "checks": checks})
        print(f"安装{'成功' if verify_ok else '完成但有警告'}: {target}")

    print("\n=== 安装汇总 ===")
    print(json.dumps(results, ensure_ascii=False, indent=2))
    return 0 if all(r["status"] in ("installed", "dry-run") for r in results) else 1


def do_uninstall(platform, scope, project_root):
    platforms = expand_platforms(platform)
    print("=== 卸载 ===")
    for pf in platforms:
        target = resolve_target(pf, scope, project_root)
        if not target:
            print(f"跳过 [{pf}]：未指定 --project-root")
            continue
        if not os.path.lexists(target):
            print(f"[{pf}] 未安装: {target}")
            continue
        if os.path.islink(target):
            os.unlink(target)
            print(f"[{pf}] 已移除软链接: {target}")
        elif os.path.isdir(target):
            shutil.rmtree(target)
            print(f"[{pf}] 已删除目录: {target}")
        else:
            os.remove(target)
            print(f"[{pf}] 已移除文件: {target}")
    return 0


def show_paths(scope, project_root):
    print("=== 各平台 Skill 发现目录 ===\n")
    for pf, cfg in PLATFORM_PATHS.items():
        print(f"[{pf}] {cfg['note']}")
        for sc in ("user", "project"):
            p = resolve_target(pf, sc, project_root)
            if p is None:
                p = "<需指定 --project-root>"
            print(f"  {sc:8s}: {p}")
        print()
    print("提示：Codex 与 Antigravity 的项目级目录同为 .agents/skills/，一次安装双平台共用。")
    return 0


def main():
    parser = argparse.ArgumentParser(description="律师函 Skill 一键安装器")
    parser.add_argument("--platform", default="all",
                        choices=["all", "codex", "antigravity", "workbuddy", "opencode"],
                        help="目标平台（默认 all = Codex + Antigravity）")
    parser.add_argument("--scope", default="user", choices=["user", "project"],
                        help="安装作用域（默认 user）")
    parser.add_argument("--method", default="symlink", choices=["symlink", "copy"],
                        help="安装方式（默认 symlink，源码更新即时生效）")
    parser.add_argument("--project-root", default=None,
                        help="项目根目录（项目级安装必需）")
    parser.add_argument("--dry-run", action="store_true", help="仅预览，不实际安装")
    parser.add_argument("--force", action="store_true", help="覆盖已存在的目标")
    parser.add_argument("--uninstall", action="store_true", help="卸载")
    parser.add_argument("--show-paths", action="store_true", help="显示各平台安装目录")
    args = parser.parse_args()

    if args.show_paths:
        return show_paths(args.scope, args.project_root)
    if args.uninstall:
        return do_uninstall(args.platform, args.scope, args.project_root)
    return do_install(args.platform, args.scope, args.method,
                      args.project_root, args.dry_run, args.force)


if __name__ == "__main__":
    sys.exit(main())
