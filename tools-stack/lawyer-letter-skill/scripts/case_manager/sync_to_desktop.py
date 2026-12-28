#!/usr/bin/env python3
"""
案件成果同步到桌面目录
将案件工作成果同步到桌面成果目录。

用法：
    python3 sync_to_desktop.py --case-dir /path/to/case/
"""

import argparse
import json
import os
import shutil
import sys
from datetime import datetime


DESKTOP_ROOT = os.environ.get("LAWYERLETTER_DESKTOP_ROOT") or os.path.join(
    os.path.expanduser("~"), "Desktop", "法律文书"
)


def sync_case(case_dir, only_final=False):
    """
    同步案件成果到桌面

    参数：
        only_final: 是否只同步定稿文书（True时不同步草稿）
    """
    # 读取案件信息
    info_path = os.path.join(case_dir, "00_案件基础信息", "case_info.json")
    if not os.path.exists(info_path):
        print(f"错误：案件信息不存在 {info_path}", file=sys.stderr)
        sys.exit(1)

    with open(info_path, "r", encoding="utf-8") as f:
        case_info = json.load(f)

    case_id = case_info["case_id"]
    case_dir_name = case_info["case_dir_name"]
    desktop_path = os.path.join(DESKTOP_ROOT, case_dir_name)

    os.makedirs(desktop_path, exist_ok=True)

    # 检查律师函是否有定稿版本
    letter_dir = os.path.join(case_dir, "08_律师函文书")
    has_final_letter = False
    letter_files = []
    if os.path.exists(letter_dir):
        for f in os.listdir(letter_dir):
            if f.endswith(".docx") and not f.startswith("~"):
                letter_files.append(f)
                # 检查是否为定稿（文件名含v1.0或不含草稿标识）
                if "v1.0" in f or ("草稿" not in f and "draft" not in f.lower()):
                    has_final_letter = True

    # 同步记录
    sync_log = {
        "case_id": case_id,
        "sync_time": datetime.now().isoformat(),
        "only_final": only_final,
        "has_final_letter": has_final_letter,
        "files_synced": [],
        "errors": [],
        "skipped_drafts": [],
    }

    # 需要同步的文件（源路径, 目标文件名, 是否跳过草稿）
    sync_items = [
        # 案件材料清单
        (os.path.join(case_dir, "02_材料分类与索引", "material_index.json"), "案件材料清单.json", False),
        # 事实与证据对应表
        (os.path.join(case_dir, "03_事实时间线", "facts.json"), "事实与证据对应表.json", False),
        # 金额计算明细
        (os.path.join(case_dir, "04_合同及债权分析", "amount_detail.json"), "金额计算明细.json", False),
        (os.path.join(case_dir, "04_合同及债权分析", "金额计算明细.xlsx"), "金额计算明细.xlsx", False),
        # 发函策略报告
        (os.path.join(case_dir, "07_发函策略", "strategy_report.md"), "发函策略报告.md", False),
        # 律师函DOCX（根据模式决定是否同步草稿）
        (os.path.join(case_dir, "08_律师函文书"), "律师函文书", only_final),
        # 质量审查报告
        (os.path.join(case_dir, "09_审查报告", "quality_report.json"), "文书审查报告.json", False),
    ]

    for src, dst, skip_if_draft in sync_items:
        dst_path = os.path.join(desktop_path, dst)
        try:
            if os.path.isfile(src):
                # 检查是否需要跳过草稿
                if skip_if_draft and only_final and not has_final_letter:
                    sync_log["skipped_drafts"].append({"file": dst, "reason": "仅同步定稿模式，但无定稿文书"})
                    continue
                shutil.copy2(src, dst_path)
                sync_log["files_synced"].append({"source": src, "target": dst_path, "status": "success"})
            elif os.path.isdir(src):
                if skip_if_draft and only_final and not has_final_letter:
                    sync_log["skipped_drafts"].append({"file": dst, "reason": "仅同步定稿模式，但无定稿文书"})
                    continue
                if os.path.exists(dst_path):
                    shutil.rmtree(dst_path)
                shutil.copytree(src, dst_path)
                sync_log["files_synced"].append({"source": src, "target": dst_path, "status": "success"})
            else:
                sync_log["files_synced"].append({"source": src, "target": dst_path, "status": "skipped_not_found"})
        except Exception as e:
            sync_log["errors"].append({"source": src, "error": str(e)})

    # 验证文件存在
    verified = []
    for item in sync_log["files_synced"]:
        if item["status"] == "success":
            if os.path.exists(item["target"]):
                verified.append({"file": item["target"], "exists": True})
            else:
                verified.append({"file": item["target"], "exists": False})
                sync_log["errors"].append({"source": item["source"], "error": "同步后文件不存在"})

    sync_log["verification"] = verified

    # 写入同步记录
    log_path = os.path.join(desktop_path, "sync_log.json")
    with open(log_path, "w", encoding="utf-8") as f:
        json.dump(sync_log, f, ensure_ascii=False, indent=2)

    return sync_log


def main():
    parser = argparse.ArgumentParser(description="同步案件成果到桌面")
    parser.add_argument("--case-dir", required=True, help="案件目录路径")
    parser.add_argument("--only-final", action="store_true", help="仅同步定稿文书（跳过草稿）")
    args = parser.parse_args()

    result = sync_case(args.case_dir, only_final=args.only_final)
    print(json.dumps(result, ensure_ascii=False, indent=2))

    if result["errors"]:
        print(f"\n警告：{len(result['errors'])} 个同步错误", file=sys.stderr)

    if result["skipped_drafts"]:
        print(f"\n提示：{len(result['skipped_drafts'])} 个草稿文件被跳过（仅同步定稿模式）", file=sys.stderr)


if __name__ == "__main__":
    main()
