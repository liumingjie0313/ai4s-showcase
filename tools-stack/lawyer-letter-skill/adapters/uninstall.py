#!/usr/bin/env python3
"""
律师函 Skill 卸载器（独立入口）

等价于 install.py --uninstall，单独提供便于用户记忆和使用。

用法：
    python3 uninstall.py --platform all
    python3 uninstall.py --platform codex --scope project --project-root /path/to/repo
    python3 uninstall.py --show-paths
"""

import argparse
import importlib.util
import os
import sys


def load_installer():
    """加载同目录的 install.py 模块"""
    here = os.path.dirname(os.path.abspath(__file__))
    path = os.path.join(here, "install.py")
    if not os.path.exists(path):
        # 尝试分发包根目录
        path = os.path.join(os.path.dirname(here), "install.py")
    spec = importlib.util.spec_from_file_location("_installer", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main():
    parser = argparse.ArgumentParser(description="律师函 Skill 卸载器")
    parser.add_argument("--platform", default="all",
                        choices=["all", "codex", "antigravity", "workbuddy", "opencode"])
    parser.add_argument("--scope", default="user", choices=["user", "project"])
    parser.add_argument("--project-root", default=None)
    parser.add_argument("--show-paths", action="store_true")
    args = parser.parse_args()

    inst = load_installer()
    if args.show_paths:
        return inst.show_paths(args.scope, args.project_root)
    return inst.do_uninstall(args.platform, args.scope, args.project_root)


if __name__ == "__main__":
    sys.exit(main())
