#!/usr/bin/env python3
"""
案件增量更新模块
支持向已有案件增量补充新材料，自动去重、增量解析、增量提取事实并触发全量冲突重检。

用法：
    # 增量添加新材料
    python3 incremental_update.py --case-dir /path/to/case/ --add-materials /path/to/new_files/

    # 增量重算金额（参数修订或回款补充）
    python3 incremental_update.py --case-dir /path/to/case/ --recalculate-amount --config new_amount_config.json

    # 检查事实冲突（全量重检）
    python3 incremental_update.py --case-dir /path/to/case/ --check-conflicts
"""

import argparse
import json
import os
import shutil
import sys
from datetime import datetime

# 平台无关路径：优先环境变量，否则从脚本位置推导（本脚本位于 <skill_root>/scripts/case_manager/）
PROJECT_ROOT = os.environ.get("LAWYERLETTER_SKILL_ROOT") or os.path.abspath(
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
)


def load_case_info(case_dir):
    """加载案件信息"""
    info_path = os.path.join(case_dir, "00_案件基础信息", "case_info.json")
    if not os.path.exists(info_path):
        raise FileNotFoundError(f"案件信息不存在: {info_path}")
    with open(info_path, "r", encoding="utf-8") as f:
        return json.load(f)


def load_material_index(case_dir):
    """加载材料索引"""
    index_path = os.path.join(case_dir, "02_材料分类与索引", "material_index.json")
    if os.path.exists(index_path):
        with open(index_path, "r", encoding="utf-8") as f:
            return json.load(f)
    return None


def load_facts(case_dir):
    """加载事实表"""
    facts_path = os.path.join(case_dir, "03_事实时间线", "facts.json")
    if os.path.exists(facts_path):
        with open(facts_path, "r", encoding="utf-8") as f:
            return json.load(f)
    return None


def add_materials(case_dir, new_materials_dir):
    """
    增量添加新材料

    流程：
    1. 扫描新材料目录
    2. 与已有材料索引去重（按文件名+大小）
    3. 复制新文件到 01_原始案件材料/
    4. 重新解析全部材料（增量更新索引）
    5. 触发全量冲突重检
    """
    if not os.path.exists(new_materials_dir):
        raise FileNotFoundError(f"新材料目录不存在: {new_materials_dir}")

    case_info = load_case_info(case_dir)
    existing_index = load_material_index(case_dir)

    # 收集新材料
    new_files = []
    for root, dirs, files in os.walk(new_materials_dir):
        for f in files:
            if not f.startswith(".") and not f.startswith("~"):
                new_files.append(os.path.join(root, f))

    if not new_files:
        return {"success": True, "message": "未发现新材料", "added": 0}

    # 去重：与已有材料按文件名+大小比对
    existing_files = {}
    if existing_index:
        for m in existing_index.get("materials", []):
            existing_files[m["file_name"]] = m.get("file_size", 0)

    added_files = []
    skipped_duplicates = []
    for new_file in new_files:
        fname = os.path.basename(new_file)
        fsize = os.path.getsize(new_file)
        if fname in existing_files and existing_files[fname] == fsize:
            skipped_duplicates.append({"file": fname, "reason": "文件名和大小均相同"})
        else:
            added_files.append({"file": fname, "path": new_file, "size": fsize})

    # 复制新文件到原始材料目录
    materials_dir = os.path.join(case_dir, "01_原始案件材料")
    os.makedirs(materials_dir, exist_ok=True)

    copied = []
    for item in added_files:
        dst = os.path.join(materials_dir, item["file"])
        # 处理同名不同大小的情况
        if os.path.exists(dst):
            # 添加后缀
            stem, ext = os.path.splitext(item["file"])
            dst = os.path.join(materials_dir, f"{stem}_增量{datetime.now().strftime('%H%M%S')}{ext}")
        shutil.copy2(item["path"], dst)
        copied.append({"file": os.path.basename(dst), "source": item["path"], "target": dst})

    # 重新解析全部材料（调用parse_files.py）
    import subprocess
    parse_script = os.path.join(PROJECT_ROOT, "scripts", "document_parser", "parse_files.py")
    result = subprocess.run(
        ["python3", parse_script, "--input-dir", materials_dir, "--case-dir", case_dir],
        capture_output=True, text=True
    )

    parse_output = result.stdout if result.stdout else ""

    # 触发全量冲突重检
    conflict_result = check_all_conflicts(case_dir)

    return {
        "success": True,
        "new_files_found": len(new_files),
        "added": len(copied),
        "skipped_duplicates": skipped_duplicates,
        "copied_files": copied,
        "parse_result": parse_output[:500],
        "conflict_check": conflict_result,
        "updated_at": datetime.now().isoformat(),
    }


def check_all_conflicts(case_dir):
    """
    全量冲突重检
    重新检测所有事实之间的冲突，更新冲突标记
    """
    facts_data = load_facts(case_dir)
    if not facts_data:
        return {"conflicts": 0, "message": "事实表不存在"}

    facts = facts_data.get("facts", [])

    # 清除旧冲突标记
    for f in facts:
        f["conflicting_evidence"] = []

    # 重新检测冲突
    conflicts = []
    for i, fact1 in enumerate(facts):
        for j, fact2 in enumerate(facts):
            if i >= j:
                continue
            # 同一日期、同一主体、不同内容
            if (fact1.get("date") and fact1["date"] == fact2.get("date") and
                set(fact1.get("subjects", [])) & set(fact2.get("subjects", []))):
                if fact1["content"] != fact2["content"]:
                    conflict = {
                        "id": f"CF{len(conflicts)+1:03d}",
                        "fact1_id": fact1["id"],
                        "fact1_content": fact1["content"][:50],
                        "fact1_source": fact1.get("source_file", ""),
                        "fact2_id": fact2["id"],
                        "fact2_content": fact2["content"][:50],
                        "fact2_source": fact2.get("source_file", ""),
                        "description": f"事实{fact1['id']}与{fact2['id']}存在冲突",
                        "disclosed": False,
                        "resolution": "待律师确认",
                        "detected_at": datetime.now().isoformat(),
                    }
                    conflicts.append(conflict)
                    fact1.setdefault("conflicting_evidence", []).append(fact2["id"])
                    fact2.setdefault("conflicting_evidence", []).append(fact1["id"])

    # 更新事实表
    facts_data["facts"] = facts
    facts_data["conflicts"] = conflicts
    facts_data["summary"]["conflicts"] = len(conflicts)

    # 保存
    facts_path = os.path.join(case_dir, "03_事实时间线", "facts.json")
    with open(facts_path, "w", encoding="utf-8") as f:
        json.dump(facts_data, f, ensure_ascii=False, indent=2)

    return {
        "conflicts": len(conflicts),
        "conflict_list": conflicts,
        "needs_confirmation": len(conflicts) > 0,
        "message": f"检测到{len(conflicts)}个冲突" if conflicts else "无冲突",
    }


def recalculate_amount(case_dir, config_path=None):
    """
    增量重算金额
    支持参数修订或回款补充后的金额重算，同步更新计算明细表与版本快照
    """
    import subprocess

    amount_script = os.path.join(PROJECT_ROOT, "scripts", "amount_calculator", "calculate.py")

    output_json = os.path.join(case_dir, "04_合同及债权分析", "amount_detail.json")
    output_excel = os.path.join(case_dir, "04_合同及债权分析", "金额计算明细.xlsx")

    # 备份旧版本
    if os.path.exists(output_json):
        backup_dir = os.path.join(case_dir, "10_版本记录", "amount")
        os.makedirs(backup_dir, exist_ok=True)
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        shutil.copy2(output_json, os.path.join(backup_dir, f"amount_detail_{timestamp}.json"))

    # 执行重算
    cmd = ["python3", amount_script, "--config", config_path, "--output", output_json, "--excel", output_excel]
    result = subprocess.run(cmd, capture_output=True, text=True)

    if result.returncode != 0:
        return {"success": False, "error": result.stderr}

    # 读取新计算结果
    with open(output_json, "r", encoding="utf-8") as f:
        new_amount = json.load(f)

    # 保存版本
    version_script = os.path.join(PROJECT_ROOT, "scripts", "version_manager", "save_version.py")
    subprocess.run([
        "python3", version_script,
        "--case-dir", case_dir,
        "--file-type", "amount",
        "--file-path", output_json,
        "--reason", "金额参数修订或回款补充-增量重算",
        "--operator", "AI-GLM5.2",
        "--status", "草稿",
    ], capture_output=True, text=True)

    return {
        "success": True,
        "new_total": new_amount.get("total_amount", ""),
        "new_total_upper": new_amount.get("total_amount_upper", ""),
        "cutoff_date": new_amount.get("cutoff_date", ""),
        "output_path": output_json,
        "excel_path": output_excel,
        "recalculated_at": datetime.now().isoformat(),
    }


def main():
    parser = argparse.ArgumentParser(description="案件增量更新")
    parser.add_argument("--case-dir", required=True, help="案件目录路径")
    parser.add_argument("--add-materials", help="新材料目录路径")
    parser.add_argument("--recalculate-amount", action="store_true", help="增量重算金额")
    parser.add_argument("--config", help="金额计算配置（重算时需要）")
    parser.add_argument("--check-conflicts", action="store_true", help="全量冲突重检")

    args = parser.parse_args()

    if args.add_materials:
        result = add_materials(args.case_dir, args.add_materials)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        if result.get("conflict_check", {}).get("needs_confirmation"):
            print(f"\n⚠️ 检测到{result['conflict_check']['conflicts']}个事实冲突，需律师确认", file=sys.stderr)

    elif args.recalculate_amount:
        if not args.config:
            parser.error("重算金额需要 --config 参数")
        result = recalculate_amount(args.case_dir, args.config)
        print(json.dumps(result, ensure_ascii=False, indent=2))

    elif args.check_conflicts:
        result = check_all_conflicts(args.case_dir)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        if result.get("needs_confirmation"):
            print(f"\n⚠️ 检测到{result['conflicts']}个事实冲突，需律师确认", file=sys.stderr)

    else:
        parser.error("请指定操作：--add-materials / --recalculate-amount / --check-conflicts")


if __name__ == "__main__":
    main()
