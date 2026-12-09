#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 文件名：my_wos_search.py（技能版）
# 功能：调用 Web of Science Starter API 检索论文；既可被 search_all.py 导入，也可单独运行输出留痕 CSV
# 文档依据：https://developer.clarivate.com/apis/wos-starter

# 导入 argparse 模块，用于单源运行时解析命令行参数
import argparse
# 导入 datetime 模块，用于生成 PY=起始年-当前年 的年份范围
import datetime
# 导入 json 模块，用于解析接口返回的 JSON
import json
# 导入 math 模块，用于计算需要翻多少页
import math
# 导入 os 模块，用于读取 WOS_API_KEY 与检查系统证书
import os
# 导入 ssl 模块，用于创建带根证书的 HTTPS 上下文
import ssl
# 导入 sys 模块，用于把技能脚本目录加入导入路径、输出提示
import sys
# 导入 time 模块，用于翻页限速等待
import time
# 导入 urllib.error 模块，用于捕获 HTTP 错误
import urllib.error
# 导入 urllib.parse 模块，用于查询参数 URL 编码
import urllib.parse
# 导入 urllib.request 模块，用于发送 HTTP GET 请求
import urllib.request

# 把当前脚本所在目录加入 sys.path，保证单独运行和导入两种方式都能找到 _common
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
# 导入技能公共模块（时间戳、CSV 写出、默认文件名、留痕行组装）
from _common import default_out_path, make_rows, now_iso, write_csv

# 定义 WOS Starter API 的 documents 端点（注意路径是 apis 不是 api）
API_URL = "https://api.clarivate.com/apis/wos-starter/v1/documents"
# 定义 macOS 系统根证书路径
SYSTEM_CA_PATH = "/etc/ssl/cert.pem"
# 定义请求超时时间为 30 秒
REQUEST_TIMEOUT = 30
# 定义每页条数为 25（接口分页单位）
PAGE_LIMIT = 25
# 定义翻页间隔为 1.1 秒（免费额度 1 次/秒，留余量）
SLEEP_BETWEEN_PAGES = 1.1
# 定义数据源标识，写入 CSV 的 source 列
SOURCE_NAME = "wos"


def build_ssl_context():
    # 优先使用 certifi 根证书（环境里装了 certifi 时）
    try:
        # 导入 certifi 模块
        import certifi
        # 用 certifi 证书包创建 SSL 上下文
        return ssl.create_default_context(cafile=certifi.where())
    # 没装 certifi 时走兜底
    except ImportError:
        # 系统根证书存在就用系统证书包
        if os.path.exists(SYSTEM_CA_PATH):
            # 用系统证书包创建 SSL 上下文
            return ssl.create_default_context(cafile=SYSTEM_CA_PATH)
        # 最后使用 Python 默认证书配置
        return ssl.create_default_context()


def build_query(query, from_year):
    # 按空白拆分检索词
    words = query.split()
    # 没有有效检索词时报错
    if not words:
        # 抛出带中文提示的异常
        raise ValueError("检索词不能为空")
    # 每个裸词包装成 TS=("词") 主题检索项
    terms = [f'TS=("{word}")' for word in words]
    # 用 AND 连接全部检索项
    expression = " AND ".join(terms)
    # 指定了起始年份时追加 PY 年份范围过滤
    if from_year:
        # 取当前年份作为结束年
        current_year = datetime.date.today().year
        # 用括号包住主体检索式后追加 PY=起始年-当前年
        expression = f"({expression}) AND PY={from_year}-{current_year}"
    # 返回最终检索式
    return expression


def fetch_page(wos_query, page, api_key, ssl_context):
    # 用 urlencode 编码全部查询参数（RS+D 中的加号会编码为 %2B）
    params = urllib.parse.urlencode({
        # 检索式
        "q": wos_query,
        # 数据库固定为 WOS
        "db": "WOS",
        # 每页条数
        "limit": PAGE_LIMIT,
        # 当前页码
        "page": page,
        # 按相关度降序
        "sortField": "RS+D",
    })
    # 拼接完整 URL
    url = f"{API_URL}?{params}"
    # 创建请求对象，设置 X-ApiKey 头与 JSON 响应格式
    request = urllib.request.Request(url, headers={"X-ApiKey": api_key, "Accept": "application/json"})
    # 捕获 HTTP 状态码错误，便于展示接口返回的错误信息
    try:
        # 发送 GET 请求并设置超时
        with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT, context=ssl_context) as response:
            # 读取响应并解析为 JSON 字典
            return json.loads(response.read().decode("utf-8"))
    # 处理 HTTPError（如 401 密钥无效、429 超限）
    except urllib.error.HTTPError as error:
        # 读取错误响应正文
        error_body = error.read().decode("utf-8", errors="replace")
        # 抛出带状态码与正文的异常
        raise RuntimeError(f"WOS API 请求失败（HTTP {error.code}）：{error_body}") from error


def parse_hits(data):
    # 准备论文结果列表
    papers = []
    # 遍历 hits 数组中的每条文献
    for hit in data.get("hits", []):
        # 取标题并规整多余空白
        title = " ".join(str(hit.get("title", "")).split())
        # 取 source 子对象（含期刊名与年份）
        source = hit.get("source") or {}
        # 取发表年份
        year = source.get("publishYear", "")
        # 取期刊名作为 venue
        venue = source.get("sourceTitle", "")
        # 取 DOI 并统一转小写
        doi = ((hit.get("identifiers") or {}).get("doi") or "").lower()
        # 取 citations 数组
        citations = hit.get("citations") or []
        # 找到 db=WOS 的引用记录取其 count，找不到则留空
        wos_count = next((str(item.get("count")) for item in citations if str(item.get("db", "")).upper() == "WOS"), "")
        # 组装论文字典（WOS 不提供 arXiv ID，留空）
        papers.append({"title": title, "year": year, "venue": venue, "doi": doi, "arxiv_id": "", "citations": wos_count})
    # 返回论文列表
    return papers


def search(query, limit=25, from_year=None):
    # 从环境变量读取 API 密钥
    api_key = os.environ.get("WOS_API_KEY")
    # 缺少密钥时给出明确报错
    if not api_key:
        # 抛出带设置提示的异常
        raise RuntimeError("未设置环境变量 WOS_API_KEY（例如 export WOS_API_KEY=你的密钥）")
    # 构造 WOS 检索式（裸词转 TS=("词") 并用 AND 连接，可加 PY 年份过滤）
    wos_query = build_query(query, from_year)
    # 创建 SSL 上下文（整个检索过程只创建一次）
    ssl_context = build_ssl_context()
    # 计算需要翻多少页才能凑够 limit 条
    pages_needed = max(1, math.ceil(limit / PAGE_LIMIT))
    # 准备汇总的论文列表
    papers = []
    # 逐页请求
    for page in range(1, pages_needed + 1):
        # 从第 2 页开始，每次请求前等待 1.1 秒，遵守限速
        if page > 1:
            # 执行限速等待
            time.sleep(SLEEP_BETWEEN_PAGES)
        # 请求当前页 JSON
        data = fetch_page(wos_query, page, api_key, ssl_context)
        # 解析当前页文献
        page_papers = parse_hits(data)
        # 当前页没有结果时提前结束翻页
        if not page_papers:
            # 跳出循环
            break
        # 合并当前页结果
        papers.extend(page_papers)
    # 按 limit 截断后返回
    return papers[:limit]


def main():
    # 创建参数解析器
    parser = argparse.ArgumentParser(description="Web of Science 单源检索，输出留痕 CSV")
    # 声明 --query 必填参数
    parser.add_argument("--query", required=True, help="检索词")
    # 声明 --from-year 可选年份过滤
    parser.add_argument("--from-year", type=int, default=None, help="起始年份")
    # 声明 --limit 每源条数
    parser.add_argument("--limit", type=int, default=25, help="最多返回条数")
    # 声明 --out 输出 CSV 路径
    parser.add_argument("--out", default=None, help="输出 CSV 路径")
    # 解析命令行参数
    args = parser.parse_args()
    # 记录本次检索时间作为 retrieved_at 留痕值
    retrieved_at = now_iso()
    # 执行检索
    papers = search(args.query, limit=args.limit, from_year=args.from_year)
    # 给结果补上留痕列
    rows = make_rows(args.query, SOURCE_NAME, retrieved_at, papers)
    # 决定输出路径：未指定则生成时间戳文件名
    out_path = args.out or default_out_path()
    # 写出 CSV 并拿到绝对路径
    written = write_csv(out_path, rows)
    # 打印结果概要
    print(f"[wos] 获取 {len(rows)} 条，已写入 {written}")


# 只有直接运行本文件时才执行 main()
if __name__ == "__main__":
    # 调用主函数
    main()
