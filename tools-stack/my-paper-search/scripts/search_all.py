#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 文件名：search_all.py
# 功能：my-paper-search 技能的统一入口，按 --sources 选择一个或多个数据源检索并输出留痕 CSV，随后给出多源覆盖对比

# 导入 argparse 模块，用于解析命令行参数
import argparse
# 导入 os 模块，用于拼接脚本目录路径
import os
# 导入 re 模块，用于规范化标题（覆盖对比的匹配键）
import re
# 导入 sys 模块，用于把技能脚本目录加入导入路径、输出错误提示
import sys

# 把当前脚本所在目录加入 sys.path，保证同目录下的数据源模块可被导入
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
# 导入技能公共模块（默认文件名、留痕行组装、CSV 写出、时间戳）
from _common import default_out_path, make_rows, now_iso, write_csv

# 导入三个数据源模块（scholar 当前为占位实现）
import my_arxiv_search
# 导入 OpenAlex 数据源模块
import my_openalex_search
import my_scholar_search
import my_wos_search

# 定义数据源名称到模块的映射，--sources 取值即这里的键
SOURCE_MODULES = {
    # arXiv 数据源
    "arxiv": my_arxiv_search,
    # OpenAlex 数据源
    "openalex": my_openalex_search,
    # Google Scholar 数据源（占位）
    "scholar": my_scholar_search,
    # Web of Science 数据源
    "wos": my_wos_search,
}
# 定义默认检索的数据源列表（全部启用的源）
DEFAULT_SOURCES = "arxiv,openalex,scholar,wos"


def parse_sources(text):
    # 按逗号拆分用户输入并去掉空白
    names = [name.strip().lower() for name in text.split(",") if name.strip()]
    # 去重并保持输入顺序
    ordered = list(dict.fromkeys(names))
    # 没有有效数据源时报错
    if not ordered:
        # 抛出带可用取值的异常
        raise SystemExit(f"错误：--sources 为空，可用取值：{', '.join(SOURCE_MODULES)}")
    # 检查是否存在未知数据源名
    unknown = [name for name in ordered if name not in SOURCE_MODULES]
    # 有未知名字时报错
    if unknown:
        # 抛出带可用取值的异常
        raise SystemExit(f"错误：未知数据源 {','.join(unknown)}，可用取值：{', '.join(SOURCE_MODULES)}")
    # 返回校验后的数据源列表
    return ordered


def normalize_title(title):
    # 标题规范化：转小写并只保留字母、数字与中文，作为无 DOI 时的匹配键
    return re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", (title or "").lower())


def paper_key(row):
    # 优先用 DOI 作为匹配键（DOI 已在各数据源内统一转小写）
    doi = (row.get("doi") or "").strip().lower()
    # DOI 存在就直接返回 DOI 键
    if doi:
        # 返回带前缀的 DOI 键
        return "doi:" + doi
    # 没有 DOI 时退回规范化标题键
    return "title:" + normalize_title(row.get("title"))


def coverage_report(rows):
    # 记录每个匹配键被哪些数据源命中
    key_sources = {}
    # 记录每个匹配键对应的代表标题
    key_titles = {}
    # 统计每个数据源的行数
    source_rows = {}
    # 逐行累计
    for row in rows:
        # 计算该行的匹配键
        key = paper_key(row)
        # 把该行来源加入键对应的来源集合
        key_sources.setdefault(key, set()).add(row["source"])
        # 记录标题（同一键保留首次出现的标题）
        key_titles.setdefault(key, row.get("title", ""))
        # 累计该数据源的行数
        source_rows[row["source"]] = source_rows.get(row["source"], 0) + 1
    # 去重后的论文总数
    unique_total = len(key_sources)
    # 统计至少两源共有的论文数
    shared_keys = [key for key, sources in key_sources.items() if len(sources) >= 2]
    # 打印对比标题
    print("\n== 多源覆盖对比 ==")
    # 打印总记录数与去重论文数
    print(f"总记录：{len(rows)} 行（未去重）；去重论文：{unique_total} 篇")
    # 逐源打印命中行数与独有论文数
    for source, row_count in source_rows.items():
        # 统计该源独有的论文数（只被该源命中的键）
        unique_count = sum(1 for sources in key_sources.values() if sources == {source})
        # 打印该源的统计行
        print(f"  {source}: 命中 {row_count} 行，独有 {unique_count} 篇")
    # 打印至少两源共有的论文数
    print(f"至少两源共有：{len(shared_keys)} 篇")
    # 列出共有论文明细（最多 10 条，避免刷屏）
    for key in shared_keys[:10]:
        # 取出该键被哪些源命中并排序以便稳定输出
        sources = sorted(key_sources[key])
        # 打印标题与命中的来源
        print(f"  - [{', '.join(sources)}] {key_titles.get(key, '')}")
    # 如果共有论文超过 10 条，提示总数
    if len(shared_keys) > 10:
        # 打印省略提示
        print(f"  ……其余 {len(shared_keys) - 10} 篇略")


def main():
    # 创建参数解析器
    parser = argparse.ArgumentParser(description="多源文献检索统一入口：arXiv / OpenAlex / Google Scholar（占位）/ Web of Science")
    # 声明 --query 必填参数
    parser.add_argument("--query", required=True, help="检索词，例如 \"large language model\"")
    # 声明 --sources 逗号分隔的数据源列表
    parser.add_argument("--sources", default=DEFAULT_SOURCES, help="逗号分隔的数据源：arxiv,openalex,scholar,wos")
    # 声明 --from-year 可选年份过滤
    parser.add_argument("--from-year", type=int, default=None, help="起始年份（arXiv 客户端过滤；WOS 生成 PY 范围；OpenAlex 生成 from_publication_date）")
    # 声明 --limit 每源最多条数
    parser.add_argument("--limit", type=int, default=25, help="每个数据源最多取多少条")
    # 声明 --out 输出 CSV 路径
    parser.add_argument("--out", default=None, help="输出 CSV 路径（默认 papers_<时间戳>.csv）")
    # 解析命令行参数
    args = parser.parse_args()
    # 校验并解析数据源列表
    sources = parse_sources(args.sources)
    # 汇总所有数据源的结果行
    all_rows = []
    # 记录各数据源失败信息
    errors = []
    # 逐个数据源检索
    for source in sources:
        # 取出该源对应的模块
        module = SOURCE_MODULES[source]
        # 记录该源的检索时间作为 retrieved_at 留痕值
        retrieved_at = now_iso()
        # 打印进度提示
        print(f"[{source}] 开始检索……")
        # 捕获单源异常，避免一个源失败影响其他源
        try:
            # 调用该源的 search 函数
            papers = module.search(args.query, limit=args.limit, from_year=args.from_year)
        # 捕获该源抛出的异常
        except Exception as error:
            # 记录错误信息
            errors.append((source, str(error)))
            # 打印错误提示并继续下一个源
            print(f"[{source}] 失败：{error}", file=sys.stderr)
            # 跳过本源的后续处理
            continue
        # 给本次结果补上留痕列
        rows = make_rows(args.query, source, retrieved_at, papers)
        # 合并到总结果
        all_rows.extend(rows)
        # 打印本源完成情况
        print(f"[{source}] 获取 {len(rows)} 条")
    # 所有源都失败时直接报错退出
    if sources and not all_rows and errors and len(errors) == len(sources):
        # 抛出系统退出异常
        raise SystemExit("错误：所有数据源均检索失败，请检查网络与密钥配置。")
    # 决定输出路径：未指定则生成时间戳文件名
    out_path = args.out or default_out_path()
    # 写出合并后的留痕 CSV 并拿到绝对路径
    written = write_csv(out_path, all_rows)
    # 打印输出文件位置与行数
    print(f"\n已写入 {written}（共 {len(all_rows)} 行）")
    # 有结果时输出多源覆盖对比
    if all_rows:
        # 生成覆盖对比报告
        coverage_report(all_rows)
    # 存在失败源时以非零码退出，提醒调用方
    if errors:
        # 汇总失败的源名
        failed = ", ".join(source for source, _ in errors)
        # 以退出码 1 结束并提示失败的源
        raise SystemExit(f"注意：以下数据源失败：{failed}")


# 只有直接运行本文件时才执行 main()
if __name__ == "__main__":
    # 调用主函数
    main()
