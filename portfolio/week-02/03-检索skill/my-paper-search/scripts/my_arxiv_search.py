#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 文件名：my_arxiv_search.py（技能版）
# 功能：调用 arXiv API 检索论文；既可被 search_all.py 导入，也可单独运行输出留痕 CSV
# 文档依据：https://info.arxiv.org/help/api/user-manual.html

# 导入 argparse 模块，用于单源运行时解析命令行参数
import argparse
# 导入 os 模块，用于检查系统根证书文件是否存在
import os
# 导入 ssl 模块，用于创建带根证书的 HTTPS 上下文（解决 macOS 证书验签失败问题）
import ssl
# 导入 sys 模块，用于把技能脚本目录加入导入路径
import sys
# 导入 time 模块，用于网络失败后的退避等待
import time
# 导入 urllib.parse 模块，用于检索式 URL 编码
import urllib.parse
# 导入 urllib.request 模块，用于发送 HTTP GET 请求
import urllib.request
# 导入 urllib.error 模块，用于捕获网络请求异常
import urllib.error
# 导入 xml.etree.ElementTree 模块，用于解析 Atom XML
import xml.etree.ElementTree as ET

# 把当前脚本所在目录加入 sys.path，保证单独运行和导入两种方式都能找到 _common
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
# 导入技能公共模块（时间戳、CSV 写出、默认文件名、留痕行组装）
from _common import default_out_path, make_rows, now_iso, write_csv

# 定义 arXiv API 的 Query 接口地址（文档 3.1 节）
API_URL = "http://export.arxiv.org/api/query"
# 定义 Atom 命名空间
ATOM_NS = "http://www.w3.org/2005/Atom"
# 定义 arXiv 扩展命名空间（用于读取 arxiv:doi 与 arxiv:journal_ref）
ARXIV_NS = "http://arxiv.org/schemas/atom"
# 定义 macOS 系统根证书路径（证书缺失时的兜底）
SYSTEM_CA_PATH = "/etc/ssl/cert.pem"
# 定义请求超时时间为 30 秒
REQUEST_TIMEOUT = 30
# 定义网络错误最大重试次数为 3 次
MAX_RETRIES = 3
# 定义请求的 User-Agent（标识工具身份，避免被 CDN 当作匿名爬虫限流）
USER_AGENT = "my-paper-search/1.0 (academic literature search skill)"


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


def fetch_with_retry(url):
    # 创建带根证书的 SSL 上下文（整次请求只需创建一次）
    ssl_context = build_ssl_context()
    # 循环尝试最多 MAX_RETRIES 次
    for attempt in range(1, MAX_RETRIES + 1):
        # 捕获网络类异常
        try:
            # 创建请求对象并带上自定义 User-Agent
            request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            # 发送 GET 请求并设置超时，with 保证响应用完自动关闭
            with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT, context=ssl_context) as response:
                # 读取响应体字节（Atom XML）并返回
                return response.read()
        # 捕获 URLError/HTTPError/超时/连接错误等
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, ConnectionError, OSError) as error:
            # 最后一次尝试仍失败则抛出带中文说明的异常
            if attempt == MAX_RETRIES:
                # 抛出运行时异常并保留原始错误
                raise RuntimeError(f"请求 arXiv API 失败（已重试 {MAX_RETRIES} 次）：{error}") from error
            # 计算退避秒数：默认指数退避（2 秒、4 秒），429 限流时改用更长的等待
            wait_seconds = 2 ** attempt
            # 对 429 限流单独处理：优先使用服务端 Retry-After 头，且至少等待 5 秒
            if isinstance(error, urllib.error.HTTPError) and error.code == 429:
                # 读取 Retry-After 响应头（存在且为数字时使用）
                retry_after = error.headers.get("Retry-After") if error.headers else None
                # 取 Retry-After 与 5 秒中的较大值
                wait_seconds = max(int(retry_after) if retry_after and retry_after.isdigit() else 5, 5)
            # 打印重试提示
            print(f"[arxiv] 第 {attempt} 次请求失败（{error}），{wait_seconds} 秒后重试……", file=sys.stderr)
            # 执行退避等待
            time.sleep(wait_seconds)


def parse_feed(xml_bytes, from_year=None):
    # 解析 XML 根节点（feed）
    root = ET.fromstring(xml_bytes)
    # 构造带 Atom 与 arXiv 扩展命名空间的查找前缀
    ns = {"atom": ATOM_NS, "arxiv": ARXIV_NS}
    # 找出所有 entry 节点
    entries = root.findall("atom:entry", ns)
    # 准备论文结果列表
    papers = []
    # 逐条解析 entry
    for entry in entries:
        # 取标题并规整多余空白
        title = " ".join(entry.findtext("atom:title", default="", namespaces=ns).split())
        # 取发表时间（如 2023-06-12T17:59:59Z），前 4 位为年份
        published = entry.findtext("atom:published", default="", namespaces=ns)
        # 截取年份
        year = published[:4]
        # 如果指定了起始年份且当前论文年份更早，则跳过（客户端过滤）
        if from_year and year.isdigit() and int(year) < from_year:
            # 跳过不符合年份的论文
            continue
        # 取论文 URI 并截取最后一段作为 arXiv ID
        entry_id = entry.findtext("atom:id", default="", namespaces=ns)
        # arXiv ID 形如 2402.11651v2
        arxiv_id = entry_id.rsplit("/", 1)[-1]
        # 取 DOI（arXiv 扩展字段，可能为空）
        doi = (entry.findtext("arxiv:doi", default="", namespaces=ns) or "").lower()
        # 取期刊引用信息作为 venue（可能为空）
        journal_ref = entry.findtext("arxiv:journal_ref", default="", namespaces=ns)
        # 有期刊引用就用它，否则标记为 arXiv
        venue = journal_ref.strip() if journal_ref else "arXiv"
        # 组装论文字典（arXiv API 不提供被引数，citations 留空）
        papers.append({"title": title, "year": year, "venue": venue, "doi": doi, "arxiv_id": arxiv_id, "citations": ""})
    # 返回论文列表
    return papers


def search(query, limit=25, from_year=None):
    # 根据检索词构造 all: 检索式
    search_query = "all:" + query
    # 对检索式做 URL 编码（空格编码为 +）
    encoded_query = urllib.parse.quote_plus(search_query)
    # 按接口参数拼接 URL：start=0、max_results=limit
    url = f"{API_URL}?search_query={encoded_query}&start=0&max_results={limit}"
    # 发起带重试的请求，拿到 Atom XML 字节流
    xml_bytes = fetch_with_retry(url)
    # 解析 XML 并按年份过滤后返回论文列表
    return parse_feed(xml_bytes, from_year=from_year)


def main():
    # 创建参数解析器
    parser = argparse.ArgumentParser(description="arXiv 单源检索，输出留痕 CSV")
    # 声明 --query 必填参数
    parser.add_argument("--query", required=True, help="检索词")
    # 声明 --from-year 可选年份过滤
    parser.add_argument("--from-year", type=int, default=None, help="起始年份")
    # 声明 --limit 每源条数
    parser.add_argument("--limit", type=int, default=25, help="最多返回条数")
    # 声明 --out 输出 CSV 路径（默认自动生成时间戳文件名）
    parser.add_argument("--out", default=None, help="输出 CSV 路径")
    # 解析命令行参数
    args = parser.parse_args()
    # 记录本次检索时间作为 retrieved_at 留痕值
    retrieved_at = now_iso()
    # 执行检索
    papers = search(args.query, limit=args.limit, from_year=args.from_year)
    # 给结果补上留痕列
    rows = make_rows(args.query, "arxiv", retrieved_at, papers)
    # 决定输出路径：未指定则生成时间戳文件名
    out_path = args.out or default_out_path()
    # 写出 CSV 并拿到绝对路径
    written = write_csv(out_path, rows)
    # 打印结果概要
    print(f"[arxiv] 获取 {len(rows)} 条，已写入 {written}")


# 只有直接运行本文件时才执行 main()
if __name__ == "__main__":
    # 调用主函数
    main()
