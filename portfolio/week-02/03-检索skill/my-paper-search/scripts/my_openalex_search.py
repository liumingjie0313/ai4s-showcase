#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 文件名：my_openalex_search.py
# 功能：调用 OpenAlex API 检索论文；既可被 search_all.py 导入，也可单独运行输出留痕 CSV
# 文档依据：https://docs.openalex.org/api-entities/works/search-works

# 导入 argparse 模块，用于单源运行时解析命令行参数
import argparse
# 导入 html 模块，用于还原标题中的 HTML 实体（如 &amp;）
import html
# 导入 json 模块，用于解析接口返回的 JSON
import json
# 导入 math 模块，用于计算需要翻多少页
import math
# 导入 os 模块，用于读取可选 API Key 与检查系统证书
import os
# 导入 re 模块，用于清理标题中的 HTML 标签
import re
# 导入 ssl 模块，用于创建带根证书的 HTTPS 上下文
import ssl
# 导入 sys 模块，用于把技能脚本目录加入导入路径、输出提示
import sys
# 导入 time 模块，用于网络失败后的退避等待
import time
# 导入 urllib.error 模块，用于捕获网络与 HTTP 错误
import urllib.error
# 导入 urllib.parse 模块，用于查询参数 URL 编码
import urllib.parse
# 导入 urllib.request 模块，用于发送 HTTP GET 请求
import urllib.request

# 把当前脚本所在目录加入 sys.path，保证单独运行和导入两种方式都能找到 _common
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
# 导入技能公共模块（时间戳、CSV 写出、默认文件名、留痕行组装）
from _common import default_out_path, make_rows, now_iso, write_csv

# 定义 OpenAlex works 检索端点（search 参数覆盖标题/摘要/全文/关键词）
API_URL = "https://api.openalex.org/works"
# 定义 macOS 系统根证书路径（证书缺失时的兜底）
SYSTEM_CA_PATH = "/etc/ssl/cert.pem"
# 定义请求超时时间为 30 秒
REQUEST_TIMEOUT = 30
# 定义网络错误最大重试次数为 3 次
MAX_RETRIES = 3
# 定义每页条数为 25（接口每页上限 100，这里与技能其他源保持一致）
PAGE_LIMIT = 25
# 定义请求的 User-Agent（标识工具身份）
USER_AGENT = "my-paper-search/1.2 (academic literature search skill)"
# 定义需要的字段列表，用 select 精简响应体积
SELECT_FIELDS = "id,doi,title,display_name,publication_year,primary_location,cited_by_count,locations"
# 定义数据源标识，写入 CSV 的 source 列
SOURCE_NAME = "openalex"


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


def fetch_with_retry(url, api_key=None):
    # 创建带根证书的 SSL 上下文（整个检索过程只创建一次）
    ssl_context = build_ssl_context()
    # 构造请求头：始终带 User-Agent
    headers = {"User-Agent": USER_AGENT}
    # 配置了 API Key 时使用 Bearer 认证（可选，不配置也能用）
    if api_key:
        # 写入 Authorization 头
        headers["Authorization"] = f"Bearer {api_key}"
    # 循环尝试最多 MAX_RETRIES 次
    for attempt in range(1, MAX_RETRIES + 1):
        # 捕获网络类异常
        try:
            # 创建请求对象
            request = urllib.request.Request(url, headers=headers)
            # 发送 GET 请求并设置超时
            with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT, context=ssl_context) as response:
                # 读取响应体字节并返回
                return response.read()
        # 捕获 URLError/HTTPError/超时/连接错误等
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, ConnectionError, OSError) as error:
            # 最后一次尝试仍失败则抛出带中文说明的异常
            if attempt == MAX_RETRIES:
                # 抛出运行时异常并保留原始错误
                raise RuntimeError(f"请求 OpenAlex API 失败（已重试 {MAX_RETRIES} 次）：{error}") from error
            # 默认指数退避（2 秒、4 秒）
            wait_seconds = 2 ** attempt
            # 对 429 限流单独处理：优先使用服务端 Retry-After 头，至少等待 2 秒
            if isinstance(error, urllib.error.HTTPError) and error.code == 429:
                # 读取 Retry-After 响应头（存在且为数字时使用）
                retry_after = error.headers.get("Retry-After") if error.headers else None
                # 取 Retry-After 与 2 秒中的较大值
                wait_seconds = max(int(retry_after) if retry_after and retry_after.isdigit() else 2, 2)
            # 打印重试提示
            print(f"[openalex] 第 {attempt} 次请求失败（{error}），{wait_seconds} 秒后重试……", file=sys.stderr)
            # 执行退避等待
            time.sleep(wait_seconds)


def extract_doi(raw_doi):
    # 空值直接返回空字符串
    if not raw_doi:
        # 返回空字符串
        return ""
    # OpenAlex 的 DOI 是完整链接（如 https://doi.org/10.xxxx），截取 doi.org/ 之后的部分
    doi = raw_doi.split("doi.org/", 1)[-1]
    # 统一转小写并去掉首尾空白
    return doi.strip().lower()


def extract_arxiv_id(locations):
    # 遍历全部 location，寻找 arXiv 落地页
    for location in locations or []:
        # 取落地页 URL
        landing = location.get("landing_page_url") or ""
        # 命中 arXiv 摘要页时截取 ID
        if "arxiv.org/abs/" in landing:
            # 截取 abs/ 之后的部分并去掉查询串
            return landing.split("arxiv.org/abs/", 1)[1].split("?", 1)[0]
    # 没有找到则返回空字符串
    return ""


def clean_title(raw_title):
    # 还原 HTML 实体（如 &amp; 转成 &）
    text = html.unescape(raw_title or "")
    # 去掉标题里可能存在的 HTML 标签（如 <i>）
    text = re.sub(r"<[^>]+>", "", text)
    # 规整多余空白为单个空格
    return " ".join(text.split())


def parse_works(data):
    # 准备论文结果列表
    papers = []
    # 遍历 results 数组中的每条文献
    for work in data.get("results", []):
        # 取标题（title 缺失时回退 display_name）并清理格式
        title = clean_title(work.get("title") or work.get("display_name") or "")
        # 取发表年份
        year = work.get("publication_year") or ""
        # 取 primary_location 子对象（可能为空）
        location = work.get("primary_location") or {}
        # 取 source 子对象（可能为空）
        source = location.get("source") or {}
        # 取期刊/来源名，缺失时标记为 OpenAlex
        venue = source.get("display_name") or "OpenAlex"
        # 提取并小写 DOI
        doi = extract_doi(work.get("doi"))
        # 尝试从 locations 中提取 arXiv ID
        arxiv_id = extract_arxiv_id(work.get("locations"))
        # 取被引次数并转成字符串，缺失则留空
        cited = work.get("cited_by_count")
        # 组装论文字典
        papers.append({"title": title, "year": year, "venue": venue, "doi": doi, "arxiv_id": arxiv_id, "citations": "" if cited is None else str(cited)})
    # 返回论文列表
    return papers


def search(query, limit=25, from_year=None):
    # 从环境变量读取可选 API Key（不配置也能访问，配置后可获得独立每日额度）
    api_key = os.environ.get("OPENALEX_API_KEY")
    # 计算需要翻多少页才能凑够 limit 条
    pages_needed = max(1, math.ceil(limit / PAGE_LIMIT))
    # 准备汇总的论文列表
    papers = []
    # 逐页请求
    for page in range(1, pages_needed + 1):
        # 组装查询参数
        params = {
            # search 参数：在标题/摘要/全文/关键词中检索
            "search": query,
            # 每页条数
            "per-page": PAGE_LIMIT,
            # 当前页码
            "page": page,
            # 只返回需要的字段，减小响应体积
            "select": SELECT_FIELDS,
        }
        # 指定起始年份时追加 from_publication_date 过滤
        if from_year:
            # 过滤条件：发表时间不早于指定年份的 1 月 1 日
            params["filter"] = f"from_publication_date:{from_year}-01-01"
        # 用 urlencode 编码全部查询参数
        url = f"{API_URL}?{urllib.parse.urlencode(params)}"
        # 发起带重试的请求，拿到 JSON 字节流
        json_bytes = fetch_with_retry(url, api_key=api_key)
        # 解析 JSON 数据
        data = json.loads(json_bytes.decode("utf-8"))
        # 解析当前页文献
        page_papers = parse_works(data)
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
    parser = argparse.ArgumentParser(description="OpenAlex 单源检索，输出留痕 CSV")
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
    rows = make_rows(args.query, SOURCE_NAME, retrieved_at, papers)
    # 决定输出路径：未指定则生成时间戳文件名
    out_path = args.out or default_out_path()
    # 写出 CSV 并拿到绝对路径
    written = write_csv(out_path, rows)
    # 打印结果概要
    print(f"[openalex] 获取 {len(rows)} 条，已写入 {written}")


# 只有直接运行本文件时才执行 main()
if __name__ == "__main__":
    # 调用主函数
    main()
