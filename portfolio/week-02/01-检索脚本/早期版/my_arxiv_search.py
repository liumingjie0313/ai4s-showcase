#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 文件名：my_arxiv_search.py
# 功能：调用 arXiv 官方 API 检索论文，打印前 5 条结果的标题、年份、arXiv ID
# 文档依据：https://info.arxiv.org/help/api/user-manual.html
#          （第 3.1 节 Query Interface 参数表；附录 5.1 Query Construction 字段前缀与布尔算子）

# 导入 argparse 模块，用于解析命令行参数 --query
import argparse
# 导入 os 模块，用于检查系统根证书文件是否存在
import os
# 导入 ssl 模块，用于创建带根证书的 HTTPS 上下文（解决 macOS 证书验签失败问题）
import ssl
# 导入 time 模块，用于网络失败后的退避等待（sleep）
import time
# 导入 urllib.parse 模块，用于检索式的 URL 编码（文档 5.1 节：空格编码为 +）
import urllib.parse
# 导入 urllib.request 模块，用于发送 HTTP GET 请求（文档 3.1 节：Query 接口为 HTTP GET）
import urllib.request
# 导入 urllib.error 模块，用于捕获网络请求相关的异常
import urllib.error
# 导入 xml.etree.ElementTree 模块，用于解析返回的 Atom XML（文档 3.2 节：返回体为 Atom 格式）
import xml.etree.ElementTree as ET

# 定义 arXiv API 的 Query 接口地址（文档 3.1 节：http://export.arxiv.org/api/query）
API_URL = "http://export.arxiv.org/api/query"
# 定义 Atom 格式的命名空间（每篇论文位于 <entry> 节点，命名空间为 http://www.w3.org/2005/Atom）
ATOM_NS = "http://www.w3.org/2005/Atom"
# 定义 macOS 系统根证书文件路径（python.org 版 Python 未内置根证书时用它兜底）
SYSTEM_CA_PATH = "/etc/ssl/cert.pem"
# 定义请求超时时间为 30 秒（题目要求：请求超时 30 秒）
REQUEST_TIMEOUT = 30
# 定义网络出错时的最大重试次数为 3 次（题目要求：网络错误重试 3 次）
MAX_RETRIES = 3
# 定义取回的论文条数为前 5 条（题目要求：只取前 5 条）
MAX_RESULTS = 5


def build_ssl_context():
    # 说明：arXiv 接口会把 http 重定向到 https，必须能验证服务器证书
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


def build_request_url(query):
    # 说明：文档 5.1 节规定 all: 前缀表示在所有字段（标题/作者/摘要等）中检索
    # 步骤 1：把用户检索词拼成 "all:检索词" 形式的检索式
    search_query = "all:" + query
    # 步骤 2：对检索式做 URL 编码（quote_plus 会把空格编码为 +，与文档 5.1 节示例写法一致）
    encoded_query = urllib.parse.quote_plus(search_query)
    # 步骤 3：按文档 3.1 节参数表拼接完整 URL：search_query 为检索式、start 为起始条数（从 0 开始）、max_results 为返回条数
    url = f"{API_URL}?search_query={encoded_query}&start=0&max_results={MAX_RESULTS}"
    # 步骤 4：返回拼好的完整 URL
    return url


def fetch_with_retry(url):
    # 说明：文档 3.1 节要求用 HTTP GET 请求；题目要求超时 30 秒、网络错误重试 3 次并带退避等待
    # 步骤 0：先创建带根证书的 SSL 上下文（整次请求只需创建一次）
    ssl_context = build_ssl_context()
    # 步骤 1：循环尝试最多 MAX_RETRIES 次（共 3 次）
    for attempt in range(1, MAX_RETRIES + 1):
        # 步骤 2：用 try 捕获网络请求中可能出现的各种异常
        try:
            # 步骤 3：发送 HTTP GET 请求并设置 30 秒超时，with 语句保证响应用完自动关闭
            with urllib.request.urlopen(url, timeout=REQUEST_TIMEOUT, context=ssl_context) as response:
                # 步骤 4：读取响应体的全部字节（内容为 Atom XML，文档 3.2 节），成功则直接返回
                return response.read()
        # 步骤 5：捕获网络类异常（URLError 含连接失败与 HTTPError；TimeoutError 含超时）
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, ConnectionError, OSError) as error:
            # 步骤 6：如果这已经是最后一次尝试，就把异常向上抛出，交给调用方处理
            if attempt == MAX_RETRIES:
                # 步骤 7：抛出带中文说明的运行时异常，并保留原始错误信息
                raise RuntimeError(f"请求 arXiv API 失败（已重试 {MAX_RETRIES} 次）：{error}") from error
            # 步骤 8：计算退避等待秒数（第 1 次失败等 2 秒、第 2 次等 4 秒，指数退避）
            wait_seconds = 2 ** attempt
            # 步骤 9：打印重试提示，方便观察退避过程
            print(f"[重试] 第 {attempt} 次请求失败（{error}），{wait_seconds} 秒后重试……")
            # 步骤 10：真正执行退避等待
            time.sleep(wait_seconds)


def parse_entries(xml_bytes):
    # 说明：文档 3.2 节：响应体是 Atom XML，<feed> 根节点下每篇论文对应一个 <entry> 节点
    # 步骤 1：把字节流解析成 XML 元素树（根节点即 <feed>）
    root = ET.fromstring(xml_bytes)
    # 步骤 2：构造带命名空间的查找前缀字典，只匹配 Atom 命名空间下的节点
    ns = {"atom": ATOM_NS}
    # 步骤 3：找出 feed 下所有的 <entry> 节点（每条对应一篇论文）
    entries = root.findall("atom:entry", ns)
    # 步骤 4：准备一个空列表存放解析结果
    papers = []
    # 步骤 5：逐个处理每个 <entry> 节点
    for entry in entries:
        # 步骤 6：取出标题文本（atom:title），取不到则给空字符串
        raw_title = entry.findtext("atom:title", default="", namespaces=ns)
        # 步骤 7：规整标题：arXiv 返回的标题常含换行和多余空格，用 split+join 压成一行
        title = " ".join(raw_title.split())
        # 步骤 8：取出发表时间（atom:published），形如 2023-06-12T17:59:59Z
        published = entry.findtext("atom:published", default="", namespaces=ns)
        # 步骤 9：截取前 4 位字符作为年份
        year = published[:4]
        # 步骤 10：取出论文 URI（atom:id），形如 http://arxiv.org/abs/2312.00752v2
        entry_id = entry.findtext("atom:id", default="", namespaces=ns)
        # 步骤 11：取 URI 最后一段作为 arXiv ID（如 2312.00752v2）
        arxiv_id = entry_id.rsplit("/", 1)[-1]
        # 步骤 12：把（标题, 年份, arXiv ID）三元组加入结果列表
        papers.append((title, year, arxiv_id))
    # 步骤 13：返回全部解析出的论文列表
    return papers


def main():
    # 说明：检索词从命令行参数 --query 传入，检索时自动套上 all: 字段前缀（题目要求）
    # 步骤 1：创建参数解析器并写明脚本用途
    parser = argparse.ArgumentParser(description="用 arXiv API 检索论文，打印前 5 条的标题、年份、arXiv ID")
    # 步骤 2：声明 --query 参数：必填，检索词含空格时用引号包起来
    parser.add_argument("--query", required=True, help="检索词（自动套上 all: 前缀，例如 --query \"large language model\"）")
    # 步骤 3：真正解析命令行参数
    args = parser.parse_args()
    # 步骤 4：根据检索词构造请求 URL
    url = build_request_url(args.query)
    # 步骤 5：带上重试与退避逻辑发起请求，拿到 Atom XML 字节流
    xml_bytes = fetch_with_retry(url)
    # 步骤 6：解析 XML，得到论文（标题, 年份, arXiv ID）列表
    papers = parse_entries(xml_bytes)
    # 步骤 7：处理"一条结果都没有"的情况
    if not papers:
        # 步骤 8：打印提示
        print("没有检索到任何论文。")
        # 步骤 9：直接结束
        return
    # 步骤 10：逐条打印结果，序号从 1 开始
    for index, (title, year, arxiv_id) in enumerate(papers, start=1):
        # 步骤 11：按"标题 | 年份 | arXiv ID"的格式打印每一行
        print(f"{index}. {title} | {year} | {arxiv_id}")


# Python 入口惯例：只有直接运行本文件时才执行 main()
if __name__ == "__main__":
    # 调用主函数
    main()
