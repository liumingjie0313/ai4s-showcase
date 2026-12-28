#!/usr/bin/env python3
"""更新案例索引 XLSX。

用法：
    python3 update_index.py --base "知识库路径" --record "案例JSON文件"

在对应领域的 XLSX 索引文件中新增或更新案例记录。
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import setup_logger, load_json

logger = setup_logger("update_index")

# XLSX 索引字段
INDEX_FIELDS = [
    "案例编号", "案名", "法院", "案号", "日期", "领域",
    "争议焦点", "关键词", "裁判规则", "参考价值",
    "原文位置", "来源链接", "文件路径", "核验状态", "关联案件",
]


def update_index(base: str, record_path: str) -> str:
    """更新 XLSX 索引，返回案例编号。"""
    import openpyxl
    from openpyxl.styles import Font, Alignment

    base_path = Path(base).resolve()
    record = load_json(Path(record_path).resolve())

    domain = record.get("领域", "其他")
    case_id = record.get("案例编号", "")
    if not case_id:
        logger.error("案例记录缺少案例编号")
        raise ValueError("缺少案例编号")

    domain_dir = base_path / domain
    domain_dir.mkdir(parents=True, exist_ok=True)

    index_file = domain_dir / f"{domain}_案例索引.xlsx"

    if index_file.exists():
        wb = openpyxl.load_workbook(index_file)
        ws = wb.active
        logger.info(f"打开已有索引: {index_file}")
    else:
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = f"{domain}案例索引"
        # 写入表头
        headers_font = Font(bold=True)
        for col, field in enumerate(INDEX_FIELDS, 1):
            cell = ws.cell(row=1, column=col, value=field)
            cell.font = headers_font
            cell.alignment = Alignment(horizontal="center")
        ws.freeze_panes = "A2"
        logger.info(f"创建新索引: {index_file}")

    # 检查是否已有此编号
    existing_row = None
    for row in range(2, ws.max_row + 1):
        if ws.cell(row=row, column=1).value == case_id:
            existing_row = row
            break

    # 准备数据行
    row_data = []
    for field in INDEX_FIELDS:
        value = record.get(field, "")
        if isinstance(value, list):
            value = "；".join(str(v) for v in value)
        row_data.append(value)

    if existing_row:
        # 更新已有行
        for col, value in enumerate(row_data, 1):
            ws.cell(row=existing_row, column=col, value=value)
        logger.info(f"更新已有记录 (行 {existing_row}): {case_id}")
    else:
        # 新增行
        new_row = ws.max_row + 1
        for col, value in enumerate(row_data, 1):
            ws.cell(row=new_row, column=col, value=value)
        logger.info(f"新增记录 (行 {new_row}): {case_id}")

    # 自动列宽
    for col in range(1, len(INDEX_FIELDS) + 1):
        max_len = len(str(INDEX_FIELDS[col - 1]))
        for row in range(1, min(ws.max_row + 1, 100)):
            cell_value = ws.cell(row=row, column=col).value
            if cell_value:
                max_len = max(max_len, min(len(str(cell_value)), 50))
        ws.column_dimensions[openpyxl.utils.get_column_letter(col)].width = max_len + 2

    wb.save(index_file)
    logger.info(f"索引已保存: {index_file}")
    return case_id


def main():
    parser = argparse.ArgumentParser(description="更新案例索引 XLSX")
    parser.add_argument("--base", required=True, help="知识库根路径")
    parser.add_argument("--record", required=True, help="案例 JSON 文件路径")
    args = parser.parse_args()

    try:
        case_id = update_index(args.base, args.record)
        print(f"\n索引更新完成:")
        print(f"  案例编号: {case_id}")
        print(f"  索引文件: {Path(args.base).resolve()}/{load_json(Path(args.record).resolve()).get('领域', '其他')}/{load_json(Path(args.record).resolve()).get('领域', '其他')}_案例索引.xlsx")
    except Exception as e:
        logger.error(f"更新索引失败: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
