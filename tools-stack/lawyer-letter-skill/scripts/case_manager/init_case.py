#!/usr/bin/env python3
"""
案件初始化脚本
创建独立案件目录，分配唯一编号，记录基本信息。

用法：
    python3 init_case.py --name "案件简称" --client "委托人" --recipient "收函对象" --purpose "发函目的" --case-type "合同款项催收"

输出：
    案件编号
    案件目录路径
    case_info.json
"""

import argparse
import json
import os
import sys
from datetime import datetime

# 平台无关路径解析：优先环境变量，否则从脚本位置推导，最后回退默认路径
# 本脚本位于 <skill_root>/scripts/case_manager/init_case.py
PROJECT_ROOT = os.environ.get("LAWYERLETTER_SKILL_ROOT") or os.path.abspath(
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
)
CASE_ARCHIVE_ROOT = os.environ.get("LAWYERLETTER_CASE_ROOT") or os.path.join(
    os.path.expanduser("~"), "Documents", "LegalAI", "案件档案"
)
DESKTOP_RESULT_ROOT = os.environ.get("LAWYERLETTER_DESKTOP_ROOT") or os.path.join(
    os.path.expanduser("~"), "Desktop", "法律文书"
)

# 案件目录结构
CASE_DIRS = [
    "00_案件基础信息",
    "01_原始案件材料",
    "02_材料分类与索引",
    "03_事实时间线",
    "04_合同及债权分析",
    "05_法律检索与类案分析",
    "06_风险分析",
    "07_发函策略",
    "08_律师函文书",
    "09_审查报告",
    "10_版本记录",
]


def get_next_case_number():
    """获取下一个案件编号"""
    if not os.path.exists(CASE_ARCHIVE_ROOT):
        return 1
    existing = [d for d in os.listdir(CASE_ARCHIVE_ROOT) if d.startswith("CASE-")]
    if not existing:
        return 1
    numbers = []
    for d in existing:
        try:
            num = int(d.split("-")[1].split("_")[0])
            numbers.append(num)
        except (IndexError, ValueError):
            continue
    return max(numbers) + 1 if numbers else 1


def init_case(name, client, recipient, purpose, case_type, strategy=None):
    """初始化案件"""
    # 检查案件类型
    config_path = os.path.join(PROJECT_ROOT, "config", "case-type-rules.json")
    if os.path.exists(config_path):
        with open(config_path, "r", encoding="utf-8") as f:
            config = json.load(f)
        if case_type not in config.get("case_types", {}):
            print(f"警告：案件类型 '{case_type}' 不在预设类型中", file=sys.stderr)
            print(f"可用类型：{list(config.get('case_types', {}).keys())}", file=sys.stderr)
    else:
        print(f"警告：配置文件不存在 {config_path}", file=sys.stderr)

    # 生成案件编号
    case_num = get_next_case_number()
    case_id = f"CASE-{case_num:03d}"
    case_dir_name = f"{case_id}_{name}"

    # 创建案件目录
    case_path = os.path.join(CASE_ARCHIVE_ROOT, case_dir_name)
    if os.path.exists(case_path):
        print(f"错误：案件目录已存在 {case_path}", file=sys.stderr)
        sys.exit(1)

    for d in CASE_DIRS:
        os.makedirs(os.path.join(case_path, d), exist_ok=True)

    # 创建桌面成果目录
    desktop_path = os.path.join(DESKTOP_RESULT_ROOT, case_dir_name)
    os.makedirs(desktop_path, exist_ok=True)

    # 案件信息
    case_info = {
        "case_id": case_id,
        "case_name": name,
        "case_dir_name": case_dir_name,
        "case_path": case_path,
        "desktop_path": desktop_path,
        "client": client,
        "recipient": recipient,
        "purpose": purpose,
        "case_type": case_type,
        "strategy": strategy,
        "status": "待分析",
        "material_completeness": "未知",
        "created_at": datetime.now().isoformat(),
        "updated_at": datetime.now().isoformat(),
        "versions": [],
        "confirmations": [],
    }

    # 写入案件信息
    info_path = os.path.join(case_path, "00_案件基础信息", "case_info.json")
    with open(info_path, "w", encoding="utf-8") as f:
        json.dump(case_info, f, ensure_ascii=False, indent=2)

    # 初始化版本记录
    version_log = {
        "case_id": case_id,
        "versions": [],
        "created_at": datetime.now().isoformat(),
    }
    version_path = os.path.join(case_path, "10_版本记录", "version_log.json")
    with open(version_path, "w", encoding="utf-8") as f:
        json.dump(version_log, f, ensure_ascii=False, indent=2)

    # 初始化确认记录
    conf_log = {
        "case_id": case_id,
        "confirmations": [],
    }
    conf_path = os.path.join(case_path, "10_版本记录", "confirmation_log.json")
    with open(conf_path, "w", encoding="utf-8") as f:
        json.dump(conf_log, f, ensure_ascii=False, indent=2)

    return case_info


def main():
    parser = argparse.ArgumentParser(description="初始化案件")
    parser.add_argument("--name", required=True, help="案件简称")
    parser.add_argument("--client", required=True, help="委托人")
    parser.add_argument("--recipient", required=True, help="收函对象")
    parser.add_argument("--purpose", required=True, help="发函目的")
    parser.add_argument("--case-type", required=True, help="案件类型")
    parser.add_argument("--strategy", required=False, default=None, help="发函策略类型")

    args = parser.parse_args()

    case_info = init_case(
        name=args.name,
        client=args.client,
        recipient=args.recipient,
        purpose=args.purpose,
        case_type=args.case_type,
        strategy=args.strategy,
    )

    # 输出结果
    result = {
        "success": True,
        "case_id": case_info["case_id"],
        "case_path": case_info["case_path"],
        "desktop_path": case_info["desktop_path"],
        "status": case_info["status"],
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
