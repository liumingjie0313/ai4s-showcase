#!/usr/bin/env python3
"""
版本管理模块
记录每次修改的版本信息，支持历史追溯。

用法：
    python3 save_version.py --case-dir /path/to/case/ --file-type letter --file-path /path/to/letter.docx --reason "初始草稿" --operator AI
    python3 save_version.py --case-dir /path/to/case/ --list
"""

import argparse
import json
import os
import shutil
import sys
from datetime import datetime


def load_version_log(case_dir):
    """加载版本记录"""
    log_path = os.path.join(case_dir, "10_版本记录", "version_log.json")
    if os.path.exists(log_path):
        with open(log_path, "r", encoding="utf-8") as f:
            return json.load(f)
    return {"case_id": "", "versions": []}


def save_version_log(case_dir, log):
    """保存版本记录"""
    log_path = os.path.join(case_dir, "10_版本记录", "version_log.json")
    os.makedirs(os.path.dirname(log_path), exist_ok=True)
    with open(log_path, "w", encoding="utf-8") as f:
        json.dump(log, f, ensure_ascii=False, indent=2)
    return log_path


def get_next_version(versions, file_type):
    """获取下一个版本号"""
    type_versions = [v for v in versions if v.get("file_type") == file_type]
    if not type_versions:
        return "V0.1"
    # 取最高版本号
    last = type_versions[-1]
    parts = last["version"].lstrip("V").split(".")
    major = int(parts[0])
    minor = int(parts[1]) if len(parts) > 1 else 0

    # 草稿版本递增minor，定稿递增major
    if last.get("status") == "定稿":
        major += 1
        minor = 0
    else:
        minor += 1

    return f"V{major}.{minor}"


def save_version(case_dir, file_type, file_path, reason, operator, status="草稿", notes="", change_summary=None):
    """保存版本

    参数：
        change_summary: 变更摘要列表，如 [{"field": "金额", "old": "100万", "new": "120万"}]
    """
    log = load_version_log(case_dir)

    # 获取案件ID
    case_info_path = os.path.join(case_dir, "00_案件基础信息", "case_info.json")
    if os.path.exists(case_info_path):
        with open(case_info_path, "r", encoding="utf-8") as f:
            case_info = json.load(f)
        log["case_id"] = case_info.get("case_id", "")

    version = get_next_version(log["versions"], file_type)

    # 复制文件到版本目录
    version_dir = os.path.join(case_dir, "10_版本记录", file_type)
    os.makedirs(version_dir, exist_ok=True)

    ext = os.path.splitext(file_path)[1]
    version_filename = f"{log['case_id']}_{file_type}_{version}{ext}"
    version_path = os.path.join(version_dir, version_filename)

    if os.path.exists(file_path):
        shutil.copy2(file_path, version_path)
    else:
        print(f"警告：源文件不存在 {file_path}", file=sys.stderr)

    # 记录版本
    version_record = {
        "version": version,
        "file_type": file_type,
        "source_path": file_path,
        "archived_path": version_path,
        "reason": reason,
        "operator": operator,
        "status": status,
        "notes": notes,
        "change_summary": change_summary or [],
        "saved_at": datetime.now().isoformat(),
    }

    log["versions"].append(version_record)
    log["updated_at"] = datetime.now().isoformat()

    save_version_log(case_dir, log)

    return version_record


def list_versions(case_dir):
    """列出所有版本"""
    log = load_version_log(case_dir)
    return log


def diff_versions(case_dir, version1, version2, file_type):
    """对比两个版本的差异"""
    log = load_version_log(case_dir)

    v1_record = None
    v2_record = None
    for v in log["versions"]:
        if v["version"] == version1 and v["file_type"] == file_type:
            v1_record = v
        if v["version"] == version2 and v["file_type"] == file_type:
            v2_record = v

    if not v1_record:
        return {"success": False, "error": f"未找到版本: {version1}"}
    if not v2_record:
        return {"success": False, "error": f"未找到版本: {version2}"}

    return {
        "success": True,
        "version1": {
            "version": v1_record["version"],
            "status": v1_record["status"],
            "reason": v1_record["reason"],
            "saved_at": v1_record["saved_at"],
            "change_summary": v1_record.get("change_summary", []),
        },
        "version2": {
            "version": v2_record["version"],
            "status": v2_record["status"],
            "reason": v2_record["reason"],
            "saved_at": v2_record["saved_at"],
            "change_summary": v2_record.get("change_summary", []),
        },
    }


def restore_version(case_dir, version, file_type, confirm=False):
    """恢复历史版本（需确认）"""
    if not confirm:
        return {
            "success": False,
            "error": "恢复操作需要确认，请添加 --confirm 参数",
            "warning": "恢复将覆盖当前文件，请确保已备份",
        }

    log = load_version_log(case_dir)

    for v in log["versions"]:
        if v["version"] == version and v["file_type"] == file_type:
            archived_path = v["archived_path"]
            if os.path.exists(archived_path):
                # 先备份当前版本
                target_path = v["source_path"]
                if os.path.exists(target_path):
                    backup_dir = os.path.join(case_dir, "10_版本记录", file_type, "_pre_restore")
                    os.makedirs(backup_dir, exist_ok=True)
                    backup_name = f"pre_restore_{datetime.now().strftime('%Y%m%d_%H%M%S')}{os.path.splitext(target_path)[1]}"
                    shutil.copy2(target_path, os.path.join(backup_dir, backup_name))

                # 恢复
                shutil.copy2(archived_path, target_path)
                return {
                    "success": True,
                    "restored_to": target_path,
                    "version": version,
                    "backup_saved": os.path.join(backup_dir, backup_name) if os.path.exists(target_path) else None,
                }
            else:
                return {"success": False, "error": f"归档文件不存在: {archived_path}"}

    return {"success": False, "error": f"未找到版本: {version} ({file_type})"}


def main():
    parser = argparse.ArgumentParser(description="版本管理")
    parser.add_argument("--case-dir", required=True, help="案件目录路径")
    parser.add_argument("--file-type", default="letter", help="文件类型")
    parser.add_argument("--file-path", help="文件路径")
    parser.add_argument("--reason", default="", help="修改原因")
    parser.add_argument("--operator", default="AI", help="操作者")
    parser.add_argument("--status", default="草稿", choices=["草稿", "待审", "定稿"], help="版本状态")
    parser.add_argument("--notes", default="", help="备注")
    parser.add_argument("--change-summary", help="变更摘要JSON（如 '{\"金额\": {\"old\": \"100万\", \"new\": \"120万\"}}'）")
    parser.add_argument("--list", action="store_true", help="列出所有版本")
    parser.add_argument("--restore", help="恢复指定版本")
    parser.add_argument("--confirm", action="store_true", help="确认恢复操作")
    parser.add_argument("--diff", nargs=2, metavar=("V1", "V2"), help="对比两个版本差异")

    args = parser.parse_args()

    if args.list:
        log = list_versions(args.case_dir)
        print(json.dumps(log, ensure_ascii=False, indent=2))
        return

    if args.restore:
        result = restore_version(args.case_dir, args.restore, args.file_type, confirm=args.confirm)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return

    if args.diff:
        result = diff_versions(args.case_dir, args.diff[0], args.diff[1], args.file_type)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return

    if not args.file_path:
        parser.error("保存版本需要 --file-path")

    # 解析变更摘要
    change_summary = None
    if args.change_summary:
        try:
            change_summary = json.loads(args.change_summary)
            # 转为列表格式
            if isinstance(change_summary, dict):
                change_summary = [{"field": k, "old": v.get("old", ""), "new": v.get("new", "")} for k, v in change_summary.items()]
        except json.JSONDecodeError:
            change_summary = [{"field": "manual", "old": "", "new": args.change_summary}]

    version_record = save_version(
        case_dir=args.case_dir,
        file_type=args.file_type,
        file_path=args.file_path,
        reason=args.reason,
        operator=args.operator,
        status=args.status,
        notes=args.notes,
        change_summary=change_summary,
    )

    print(json.dumps(version_record, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
