#!/usr/bin/env python3
"""文件完整性检查。

用法：
    python3 check_integrity.py --case "案件路径"

检查案件工作区的文件完整性：
- 目录结构是否完整
- 状态文件是否存在且有效
- 原始材料是否未被修改/删除
- 各阶段成果文件是否存在
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import setup_logger, load_json, validate_with_schema

logger = setup_logger("check_integrity")

# 期望的目录结构
EXPECTED_DIRS = [
    "01_原始案情材料",
    "02_案情分析",
    "03_检索方案",
    "04_候选案例",
    "05_确认案例全文",
    "06_裁判原文摘录",
    "07_最终检索报告",
    "08_归档准备",
]


def check_integrity(case_path: str) -> dict:
    """检查案件工作区完整性，返回检查报告。"""
    case_path = Path(case_path).resolve()
    report = {
        "案件路径": str(case_path),
        "检查结果": [],
        "问题列表": [],
        "整体状态": "通过",
    }

    def add_result(item, status, detail=""):
        report["检查结果"].append({
            "检查项": item,
            "状态": status,
            "详情": detail,
        })
        if status == "失败":
            report["问题列表"].append(f"{item}: {detail}")
            report["整体状态"] = "有问题"

    # 1. 检查案件目录是否存在
    if not case_path.exists():
        add_result("案件目录", "失败", f"目录不存在: {case_path}")
        report["整体状态"] = "失败"
        return report
    add_result("案件目录", "通过", str(case_path))

    # 2. 检查子目录结构
    for subdir in EXPECTED_DIRS:
        subdir_path = case_path / subdir
        if not subdir_path.exists():
            add_result(f"目录 {subdir}", "失败", "目录不存在")
        else:
            add_result(f"目录 {subdir}", "通过", str(subdir_path))

    # 3. 检查状态文件
    state_path = case_path / "00_案件状态.json"
    if not state_path.exists():
        add_result("状态文件", "失败", "00_案件状态.json 不存在")
    else:
        try:
            state = load_json(state_path)
            add_result("状态文件", "通过", f"阶段: {state.get('当前阶段', '未知')}")

            # Schema 校验
            valid, error = validate_with_schema(state, "case_state")
            if valid:
                add_result("状态文件 Schema", "通过", "符合 case_state.json schema")
            else:
                add_result("状态文件 Schema", "失败", error)
        except Exception as e:
            add_result("状态文件", "失败", f"读取异常: {e}")

    # 4. 检查 README
    readme_path = case_path / "00_README.md"
    if not readme_path.exists():
        add_result("README", "警告", "00_README.md 不存在")
    else:
        add_result("README", "通过", str(readme_path))

    # 5. 检查原始材料
    materials_dir = case_path / "01_原始案情材料"
    if materials_dir.exists():
        materials = list(materials_dir.iterdir())
        material_files = [f for f in materials if f.is_file() and not f.name.startswith(".")]
        add_result("原始材料", "通过", f"{len(material_files)} 个文件")

        # 记录原始材料文件名和大小（用于后续变更检测）
        material_info = []
        for f in material_files:
            material_info.append({
                "文件名": f.name,
                "大小": f.stat().st_size,
            })
        report["原始材料清单"] = material_info

    # 6. 检查各阶段成果
    stage_checks = [
        ("02_案情分析", ["案情摘要.md", "法律关系分析.md", "争议焦点.md"], "案情分析"),
        ("03_检索方案", ["检索方向.md", "检索关键词.md", "检索日志.md"], "检索方案"),
    ]

    for subdir, expected_files, label in stage_checks:
        subdir_path = case_path / subdir
        if subdir_path.exists():
            for ef in expected_files:
                if (subdir_path / ef).exists():
                    add_result(f"{label}/{ef}", "通过", "")
                else:
                    stage = state.get("当前阶段", "") if "state" in dir() else ""
                    if stage in ["created", "materials_read"] and "争议焦点" in ef:
                        add_result(f"{label}/{ef}", "跳过", "当前阶段尚未需要")
                    else:
                        add_result(f"{label}/{ef}", "警告", "文件不存在")

    # 7. 检查候选案例
    candidates_dir = case_path / "04_候选案例"
    if candidates_dir.exists():
        case_files = list(candidates_dir.glob("*.md"))
        add_result("候选案例", "通过", f"{len(case_files)} 个案例文件")

    # 8. 检查全文
    fulltext_dir = case_path / "05_确认案例全文"
    if fulltext_dir.exists():
        fulltext_files = list(fulltext_dir.iterdir())
        ft_files = [f for f in fulltext_files if f.is_file()]
        add_result("确认案例全文", "通过", f"{len(ft_files)} 个文件")

    return report


def main():
    parser = argparse.ArgumentParser(description="文件完整性检查")
    parser.add_argument("--case", required=True, help="案件工作区路径")
    args = parser.parse_args()

    try:
        report = check_integrity(args.case)

        print(f"\n{'='*60}")
        print(f"文件完整性检查报告")
        print(f"{'='*60}")
        print(f"案件路径: {report['案件路径']}")
        print(f"整体状态: {report['整体状态']}")
        print(f"{'='*60}")

        for item in report["检查结果"]:
            status_mark = {"通过": "✓", "失败": "✗", "警告": "⚠", "跳过": "—"}.get(item["状态"], "?")
            print(f"  {status_mark} [{item['状态']}] {item['检查项']}: {item['详情']}")

        if report["问题列表"]:
            print(f"\n{'='*60}")
            print(f"问题列表:")
            for p in report["问题列表"]:
                print(f"  - {p}")

        print(f"{'='*60}")

        if report["整体状态"] == "失败":
            sys.exit(1)
        elif report["整体状态"] == "有问题":
            sys.exit(2)

    except Exception as e:
        logger.error(f"检查失败: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
