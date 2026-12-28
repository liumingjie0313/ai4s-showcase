#!/usr/bin/env python3
"""案例去重检查。

用法：
    python3 deduplicate.py --case "案例JSON文件" --base "知识库路径"

检查案例是否已在知识库中存在（按案号、案名、法院、日期去重）。
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import setup_logger, load_json

logger = setup_logger("deduplicate")


def check_duplicate(case_record: dict, base: str) -> dict:
    """检查案例是否重复，返回检查结果。"""
    base_path = Path(base).resolve()

    case_number = case_record.get("案号", "").strip()
    case_name = case_record.get("案名", "").strip()
    court = case_record.get("法院", "").strip()
    date = case_record.get("日期", "").strip()

    if not case_number:
        logger.warning("案例缺少案号，无法精确去重。")

    # 搜索所有领域的索引文件
    duplicates = []

    for domain_dir in base_path.iterdir():
        if not domain_dir.is_dir():
            continue

        index_file = domain_dir / f"{domain_dir.name}_案例索引.xlsx"
        if not index_file.exists():
            continue

        try:
            import openpyxl
            wb = openpyxl.load_workbook(index_file, read_only=True)
            ws = wb.active

            # 表头映射
            headers = {}
            for cell in ws[1]:
                headers[cell.value] = cell.column

            for row in ws.iter_rows(min_row=2, values_only=True):
                existing_number = str(row[headers.get("案号", 2) - 1] or "").strip()
                existing_name = str(row[headers.get("案名", 1) - 1] or "").strip()
                existing_court = str(row[headers.get("法院", 3) - 1] or "").strip()
                existing_date = str(row[headers.get("日期", 4) - 1] or "").strip()
                existing_id = str(row[0] or "").strip()

                # 案号匹配（最可靠）
                if case_number and existing_number and case_number == existing_number:
                    duplicates.append({
                        "已有编号": existing_id,
                        "匹配字段": "案号",
                        "案名": existing_name,
                        "法院": existing_court,
                        "案号": existing_number,
                    })
                    continue

                # 案名+法院匹配
                if (case_name and existing_name and court and existing_court
                        and case_name == existing_name and court == existing_court):
                    duplicates.append({
                        "已有编号": existing_id,
                        "匹配字段": "案名+法院",
                        "案名": existing_name,
                        "法院": existing_court,
                        "案号": existing_number,
                    })

            wb.close()
        except Exception as e:
            logger.warning(f"读取索引异常 ({domain_dir.name}): {e}")

    return {
        "是否重复": len(duplicates) > 0,
        "重复记录": duplicates,
        "检查要素": {
            "案号": case_number,
            "案名": case_name,
            "法院": court,
            "日期": date,
        },
    }


def main():
    parser = argparse.ArgumentParser(description="案例去重检查")
    parser.add_argument("--case", required=True, help="案例 JSON 文件路径")
    parser.add_argument("--base", required=True, help="知识库根路径")
    args = parser.parse_args()

    case_path = Path(args.case).resolve()
    if not case_path.exists():
        logger.error(f"案例文件不存在: {case_path}")
        sys.exit(1)

    try:
        case_record = load_json(case_path)
        result = check_duplicate(case_record, args.base)

        print(f"\n去重检查结果:")
        print(f"  是否重复: {'是' if result['是否重复'] else '否'}")
        if result["是否重复"]:
            print(f"  重复记录:")
            for dup in result["重复记录"]:
                print(f"    - 编号: {dup['已有编号']}, 匹配字段: {dup['匹配字段']}, 案名: {dup['案名']}")
            print(f"\n  建议: 不重复编号，复用已有案例记录。")
        else:
            print(f"\n  建议: 可以分配新编号并入库。")

    except Exception as e:
        logger.error(f"去重检查失败: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
