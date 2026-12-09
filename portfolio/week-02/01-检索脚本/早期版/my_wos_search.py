#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 文件名：my_wos_search.py
# 功能：调用 Web of Science Starter API 检索论文，打印标题、年份、期刊、DOI、被引次数
# 文档依据：https://developer.clarivate.com/apis/wos-starter
#          （/documents 端点参数 q/db/limit/page/sortField；结果位于 hits 数组）

# 导入 argparse 模块，用于解析命令行参数（--query / --from-year / --pages）
import argparse
# 导入 datetime 模块，用于取当前年份，生成 PY=起始年-当前年 的年份过滤
import datetime
# 导入 json 模块，用于解析接口返回的 JSON 数据
import json
# 导入 os 模块，用于从环境变量读取 API Key，以及检查系统证书文件
import os
# 导入 ssl 模块，用于创建带根证书的 HTTPS 上下文（解决 macOS 证书验签失败问题）
import ssl
# 导入 time 模块，用于翻页之间的限速等待（免费额度 1 次/秒）
import time
# 导入 urllib.error 模块，用于捕获网络与 HTTP 状态码异常
import urllib.error
# 导入 urllib.parse 模块，用于对查询参数做 URL 编码
import urllib.parse
# 导入 urllib.request 模块，用于发送 HTTP GET 请求
import urllib.request

# 定义 Web of Science Starter API 的 documents 端点地址（注意路径是 apis 不是 api）
API_URL = "https://api.clarivate.com/apis/wos-starter/v1/documents"
# 定义 macOS 系统根证书文件路径（python.org 版 Python 未内置根证书时用它兜底）
SYSTEM_CA_PATH = "/etc/ssl/cert.pem"
# 定义请求超时时间为 30 秒
REQUEST_TIMEOUT = 30
# 定义每页返回条数为 25（题目要求 limit=25）
PAGE_LIMIT = 25
# 定义翻页间隔为 1.1 秒（免费额度是 1 次/秒，留出余量）
SLEEP_BETWEEN_PAGES = 1.1


def build_ssl_context():
    # 说明：接口是 HTTPS，必须能验证服务器证书
    # 步骤 1：优先尝试使用 certifi 提供的根证书（环境里装了 certifi 时）
    try:
        # 步骤 2：导入 certifi 模块
        import certifi
        # 步骤 3：用 certifi 的证书包创建并返回 SSL 上下文
        return ssl.create_default_context(cafile=certifi.where())
    # 步骤 4：没装 certifi 时走兜底方案
    except ImportError:
        # 步骤 5：如果 macOS 系统根证书文件存在，就用它创建 SSL 上下文
        if os.path.exists(SYSTEM_CA_PATH):
            # 步骤 6：用系统证书包创建并返回 SSL 上下文
            return ssl.create_default_context(cafile=SYSTEM_CA_PATH)
        # 步骤 7：最后兜底，使用 Python 默认证书配置
        return ssl.create_default_context()


def build_query(query, from_year):
    # 说明：题目要求裸词变成 TS=("词") 并用 AND 连接，例如 large language model 生成 TS=("large") AND TS=("language") AND TS=("model")
    # 步骤 1：按空白把检索词切分成单词列表
    words = query.split()
    # 步骤 2：如果没有有效检索词，直接报错退出
    if not words:
        # 步骤 3：抛出系统退出异常并给出中文提示
        raise SystemExit("错误：--query 不能为空。")
    # 步骤 4：把每个单词包装成 TS=("单词") 形式的主题检索项
    terms = [f'TS=("{word}")' for word in words]
    # 步骤 5：用 AND 把所有检索项连接成完整检索式
    expression = " AND ".join(terms)
    # 步骤 6：如果传了 --from-year，就追加 PY=起始年-当前年 形式的年份过滤
    if from_year:
        # 步骤 7：取当前年份作为过滤区间的结束年
        current_year = datetime.date.today().year
        # 步骤 8：用括号包住主体检索式后追加 PY 年份范围过滤
        expression = f"({expression}) AND PY={from_year}-{current_year}"
    # 步骤 9：返回最终检索式
    return expression


def fetch_page(wos_query, page, api_key, ssl_context):
    # 说明：按 /documents 端点参数构造请求：q 检索式、db=WOS、limit=25、page 页码、sortField=RS+D
    # 步骤 1：用 urlencode 编码全部查询参数（RS+D 中的加号会被正确编码为 %2B）
    params = urllib.parse.urlencode({
        # 步骤 2：q 参数为构造好的检索式
        "q": wos_query,
        # 步骤 3：db 参数固定为 WOS 数据库
        "db": "WOS",
        # 步骤 4：limit 参数为每页条数
        "limit": PAGE_LIMIT,
        # 步骤 5：page 参数为当前页码
        "page": page,
        # 步骤 6：sortField 参数为 RS+D（按相关度降序）
        "sortField": "RS+D",
    })
    # 步骤 7：拼接完整的请求 URL
    url = f"{API_URL}?{params}"
    # 步骤 8：创建 Request 对象，设置 X-ApiKey 请求头（密钥从环境变量读取）和 JSON 响应格式
    request = urllib.request.Request(url, headers={"X-ApiKey": api_key, "Accept": "application/json"})
    # 步骤 9：用 try 捕获 HTTP 状态码错误，便于展示接口返回的错误信息
    try:
        # 步骤 10：发送 GET 请求并设置超时，with 语句保证响应用完自动关闭
        with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT, context=ssl_context) as response:
            # 步骤 11：读取响应字节并解码为 JSON 字典后返回
            return json.loads(response.read().decode("utf-8"))
    # 步骤 12：捕获 HTTPError（如 401 密钥无效、429 超限），转成带响应正文的可读异常
    except urllib.error.HTTPError as error:
        # 步骤 13：读取错误响应正文（接口错误信息为 JSON 格式）
        error_body = error.read().decode("utf-8", errors="replace")
        # 步骤 14：抛出带状态码和正文的运行时异常
        raise RuntimeError(f"WOS API 请求失败（HTTP {error.code}）：{error_body}") from error


def extract_papers(data):
    # 说明：结果在 hits 数组中，逐条抽取标题、年份、期刊、DOI、WOS 被引数
    # 步骤 1：准备空列表存放解析结果
    papers = []
    # 步骤 2：遍历 hits 数组中的每条文献记录
    for hit in data.get("hits", []):
        # 步骤 3：取出标题并规整空白（多个空格或换行压成单个空格）
        title = " ".join(str(hit.get("title", "")).split())
        # 步骤 4：取出 source 子对象（包含期刊名与发表年份），缺失时给空字典
        source = hit.get("source") or {}
        # 步骤 5：从 source.publishYear 取出发表年份
        year = source.get("publishYear", "")
        # 步骤 6：从 source.sourceTitle 取出期刊名
        journal = source.get("sourceTitle", "")
        # 步骤 7：从 identifiers.doi 取出 DOI，缺失时给空字符串
        doi = (hit.get("identifiers") or {}).get("doi") or ""
        # 步骤 8：把 DOI 统一转成小写
        doi = doi.lower()
        # 步骤 9：取出 citations 数组（每条含 db 与 count 字段），缺失时给空列表
        citations = hit.get("citations") or []
        # 步骤 10：找到 db 为 WOS 的那条引用记录并取 count 作为被引数，找不到则记 "-"
        wos_count = next((str(item.get("count")) for item in citations if str(item.get("db", "")).upper() == "WOS"), "-")
        # 步骤 11：把（标题, 年份, 期刊, DOI, 被引数）元组加入结果列表
        papers.append((title, year, journal, doi or "-", wos_count))
    # 步骤 12：返回解析出的文献列表
    return papers


def main():
    # 说明：检索词由 --query 传入，可选 --from-year 年份过滤和 --pages 翻页数量
    # 步骤 1：创建参数解析器并写明脚本用途
    parser = argparse.ArgumentParser(description="用 WOS Starter API 检索论文，打印标题、年份、期刊、DOI、被引次数")
    # 步骤 2：声明 --query 必填参数（检索词含空格时用引号包起来）
    parser.add_argument("--query", required=True, help='检索词，会自动拆词并生成 TS=("词") AND ... 形式，例如 "large language model"')
    # 步骤 3：声明 --from-year 可选参数，用于生成 PY=起始年-当前年 的年份过滤
    parser.add_argument("--from-year", type=int, default=None, help="起始年份，例如 2023 表示只检索 PY=2023-当前年 的文献")
    # 步骤 4：声明 --pages 可选参数，表示要取多少页（每页 25 条），默认 1 页
    parser.add_argument("--pages", type=int, default=1, help="翻页数量，每页 25 条，翻页间隔 1.1 秒")
    # 步骤 5：真正解析命令行参数
    args = parser.parse_args()
    # 步骤 6：从环境变量 WOS_API_KEY 读取 API 密钥（密钥不写死在代码里）
    api_key = os.environ.get("WOS_API_KEY")
    # 步骤 7：如果没有设置密钥，给出中文提示并退出
    if not api_key:
        # 步骤 8：抛出系统退出异常，提示设置方法
        raise SystemExit("错误：请先设置环境变量 WOS_API_KEY，例如 export WOS_API_KEY=你的密钥")
    # 步骤 9：把命令行检索词和年份参数构造成 WOS 检索式
    wos_query = build_query(args.query, args.from_year)
    # 步骤 10：打印实际发送的检索式，方便核对
    print(f"检索式：{wos_query}\n")
    # 步骤 11：创建带根证书的 SSL 上下文（整次运行只需创建一次）
    ssl_context = build_ssl_context()
    # 步骤 12：初始化序号计数器
    counter = 0
    # 步骤 13：初始化总匹配数（从接口 metadata.total 读取）
    total = 0
    # 步骤 14：按页码循环翻页，从第 1 页开始
    for page in range(1, args.pages + 1):
        # 步骤 15：从第 2 页开始，每次请求前先等待 1.1 秒，遵守 1 次/秒的限速
        if page > 1:
            # 步骤 16：执行限速等待
            time.sleep(SLEEP_BETWEEN_PAGES)
        # 步骤 17：请求当前页数据
        data = fetch_page(wos_query, page, api_key, ssl_context)
        # 步骤 18：从 metadata.total 读取本次检索的总匹配数
        total = (data.get("metadata") or {}).get("total", 0)
        # 步骤 19：解析当前页的文献列表
        papers = extract_papers(data)
        # 步骤 20：如果当前页没有结果，提前结束翻页
        if not papers:
            # 步骤 21：跳出循环
            break
        # 步骤 22：逐条打印当前页的文献信息
        for title, year, journal, doi, wos_count in papers:
            # 步骤 23：序号加 1
            counter += 1
            # 步骤 24：按"标题 | 年份 | 期刊 | DOI | 被引"的格式打印每一行
            print(f"{counter}. {title} | {year} | {journal} | DOI: {doi} | 被引: {wos_count}")
    # 步骤 25：最后打印汇总信息（总匹配数与本脚本实际显示的条数）
    print(f"\n共匹配 {total} 条，本次显示 {counter} 条（每页 {PAGE_LIMIT} 条）。")


# Python 入口惯例：只有直接运行本文件时才执行 main()
if __name__ == "__main__":
    # 调用主函数
    main()
