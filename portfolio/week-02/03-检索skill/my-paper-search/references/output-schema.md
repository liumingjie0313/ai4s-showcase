# CSV 输出与留痕规范

## 列定义

| 列名 | 来源 | 说明 |
|---|---|---|
| `query` | 命令行 `--query` 原文 | 留痕列，用于追溯本次检索使用的检索词 |
| `source` | 数据源标识 | 留痕列，取值 `arxiv` / `openalex` / `scholar` / `wos` |
| `retrieved_at` | 检索时刻 | 留痕列，ISO 8601 本地时间，含时区，如 `2026-11-18T14:38:04+08:00` |
| `title` | 各源标题字段 | 规整为单行，多余空白压成一个空格；OpenAlex 标题会去除 HTML 标签 |
| `year` | arXiv `published` / OpenAlex `publication_year` / WOS `source.publishYear` | 4 位年份字符串 |
| `venue` | arXiv `journal_ref`（缺失记 `arXiv`）/ OpenAlex `primary_location.source.display_name`（缺失记 `OpenAlex`）/ WOS `source.sourceTitle` | 期刊或来源名 |
| `doi` | arXiv `arxiv:doi` / OpenAlex `doi` 链接截取 / WOS `identifiers.doi` | 统一转小写；缺失为空字符串 |
| `arxiv_id` | arXiv `id` 末段；OpenAlex 从 `locations` 的 arXiv 落地页提取 | 形如 `2402.11651v2`；WOS 行为空 |
| `citations` | WOS `citations` 中 `db=WOS` 的 `count` / OpenAlex `cited_by_count` | arXiv 行为空（接口不提供） |

## 写出规则

- 编码使用 `utf-8-sig`（带 BOM），保证 Excel 打开中文不乱码
- 一行 = 一篇论文在一个数据源中的命中；跨源命中保留多行，不去重
- 新一轮检索生成新文件（默认 `papers_<时间戳>.csv`），不覆盖旧文件
- 列顺序固定，由 `scripts/_common.py` 的 `CSV_COLUMNS` 统一控制

## 样例

```csv
query,source,retrieved_at,title,year,venue,doi,arxiv_id,citations
large language model,arxiv,2026-11-18T14:20:00+08:00,Learning From Failure: Integrating Negative Examples when Fine-tuning Large Language Models as Agents,2024,arXiv,10.48550/arxiv.2402.11651,2402.11651v2,
large language model,wos,2026-11-18T14:38:04+08:00,Uncover This Tech Term: Large Vision-Language Models in Radiology,2026,KOREAN JOURNAL OF RADIOLOGY,10.3348/kjr.2025.1813,,1
```

`examples/sample-output.csv` 提供可直接打开的文件版本。

## 多源覆盖匹配算法

匹配键按以下顺序生成：

1. DOI 非空：键为 `doi:<小写DOI>`
2. DOI 为空：键为 `title:<规范化标题>`，规范化 = 转小写后仅保留字母、数字与中文（正则 `[^0-9a-z\u4e00-\u9fff]+` 替换为空）

统计口径：

- 总记录：CSV 行数（未去重）
- 去重论文：不同匹配键的数量
- 各源独有：只被单一数据源命中的匹配键数量
- 至少两源共有：被 2 个及以上数据源命中的匹配键数量，最多列出 10 条明细

注意：arXiv 记录常缺 DOI，跨源匹配可能退化为标题匹配，标题差异（副标题、标点、大小写）会造成漏配；覆盖率统计仅供参考，不构成质量评价或纳入排除建议。
