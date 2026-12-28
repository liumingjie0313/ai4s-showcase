#!/usr/bin/env python3
"""生成案例全局唯一编号。

用法：
    python3 generate_case_id.py --domain "公司法" --base "知识库路径"

编号格式：领域-C序号（如 公司法-C001）
"""

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import setup_logger, DOMAINS

logger = setup_logger("generate_case_id")


def get_next_id(domain: str, base: str) -> str:
    """获取某领域的下一个案例编号。"""
    if domain not in DOMAINS:
        logger.error(f"无效领域: {domain}，可选: {DOMAINS}")
        raise ValueError(f"无效领域: {domain}")

    base_path = Path(base).resolve()
    domain_dir = base_path / domain

    if not domain_dir.exists():
        logger.info(f"领域目录不存在，创建: {domain_dir}")
        domain_dir.mkdir(parents=True, exist_ok=True)
        return f"{domain}-C001"

    # 查找已有案例编号（匹配 精确编号 或 编号_后缀 格式的文件名）
    pattern = re.compile(rf"^{re.escape(domain)}-C(\d+)")
    max_num = 0

    # 检查 XLSX 索引文件中的编号
    index_file = domain_dir / f"{domain}_案例索引.xlsx"
    if index_file.exists():
        try:
            import openpyxl
            wb = openpyxl.load_workbook(index_file, read_only=True)
            ws = wb.active
            for row in ws.iter_rows(min_row=2, max_col=1, values_only=True):
                cell_value = str(row[0]) if row[0] else ""
                match = pattern.match(cell_value)
                if match:
                    num = int(match.group(1))
                    if num > max_num:
                        max_num = num
            wb.close()
        except Exception as e:
            logger.warning(f"读取索引文件异常: {e}")

    # 检查目录下的案例文件名
    for item in domain_dir.iterdir():
        match = pattern.match(item.stem)
        if match:
            num = int(match.group(1))
            if num > max_num:
                max_num = num

    next_num = max_num + 1
    case_id = f"{domain}-C{next_num:03d}"
    logger.info(f"生成编号: {case_id} (领域: {domain}, 已有最大序号: {max_num})")
    return case_id


def main():
    parser = argparse.ArgumentParser(description="生成案例全局唯一编号")
    parser.add_argument("--domain", required=True, help="法律领域", choices=DOMAINS)
    parser.add_argument("--base", required=True, help="知识库根路径（如 01_类案学习资料库/）")
    args = parser.parse_args()

    try:
        case_id = get_next_id(args.domain, args.base)
        print(f"\n案例编号: {case_id}")
    except Exception as e:
        logger.error(f"生成失败: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
