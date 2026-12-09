#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 文件名：_common.py
# 功能：my-paper-search 技能的公共辅助函数（时间戳、留痕 CSV 写出、默认文件名）

# 导入 csv 模块，用于写出标准 CSV 文件
import csv
# 导入 datetime 模块，用于生成时间戳与默认文件名
import datetime
# 导入 os 模块，用于返回输出文件的绝对路径
import os

# 定义 CSV 列顺序：前三列是留痕列（手工要求），后面是结果列
CSV_COLUMNS = ["query", "source", "retrieved_at", "title", "year", "venue", "doi", "arxiv_id", "citations"]


def now_iso():
    # 返回带时区的 ISO 8601 本地时间（如 2026-11-18T14:30:00+08:00），作为 retrieved_at 留痕值
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def default_out_path(prefix="papers"):
    # 生成带时间戳的默认输出文件名，保证新一轮检索不覆盖旧文件
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    # 返回形如 papers_20261118_143000.csv 的文件名
    return f"{prefix}_{stamp}.csv"


def write_csv(path, rows):
    # 以 utf-8-sig 编码写 CSV（带 BOM，用 Excel 打开中文不乱码）
    with open(path, "w", newline="", encoding="utf-8-sig") as file:
        # 创建按固定列顺序写出的 DictWriter，多余字段直接忽略
        writer = csv.DictWriter(file, fieldnames=CSV_COLUMNS, extrasaction="ignore")
        # 先写表头行
        writer.writeheader()
        # 逐行写出结果字典
        for row in rows:
            # 写出当前行
            writer.writerow(row)
    # 返回绝对路径，方便调用方打印展示
    return os.path.abspath(path)


def make_rows(query, source, retrieved_at, papers):
    # 把某个数据源返回的论文列表统一补上三列留痕信息
    rows = []
    # 逐条处理论文记录
    for paper in papers:
        # 先放入留痕列：query/source/retrieved_at
        row = {"query": query, "source": source, "retrieved_at": retrieved_at}
        # 再合并该论文的结果列（title/year/venue/doi/arxiv_id/citations）
        row.update(paper)
        # 加入结果行列表
        rows.append(row)
    # 返回补全留痕信息后的行列表
    return rows
