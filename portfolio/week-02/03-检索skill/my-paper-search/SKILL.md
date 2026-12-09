---
name: my-paper-search
description: 本技能应在用户检索文献、查论文、做多源检索（arXiv、OpenAlex、Google Scholar 占位、Web of Science）、生成带 query/source/retrieved_at 留痕列的文献清单 CSV 或比较多源覆盖时使用；触发词：检索文献、查论文、多源检索、my-paper-search、跨库检索、覆盖率对比、OpenAlex。不用于知网/CNKI、Zotero 导入或替用户决定纳入排除标准。
version: 1.2.0
---

# my-paper-search

## 范围

执行多源文献检索并生成可追溯的留痕 CSV：

- 检索 arXiv、OpenAlex、Google Scholar（占位）、Web of Science
- 输出含 `query`、`source`、`retrieved_at` 三列留痕信息的 CSV
- 生成多源覆盖对比统计

不要做：

- 检索知网/CNKI
- 导入或管理 Zotero 文献
- 替用户决定纳入/排除标准：覆盖对比只报告事实，纳入排除由人决定

## 快速开始

```bash
# 仅使用 WOS 源前需要设置密钥
export WOS_API_KEY=<WOS密钥>

# 多源检索，输出留痕 CSV
python scripts/search_all.py --query "large language model" \
  --sources arxiv,openalex,wos --from-year 2023 --limit 25 --out results.csv
```

| 参数 | 说明 | 默认 |
|---|---|---|
| `--query` | 检索词（必填） | 无 |
| `--sources` | 逗号分隔：`arxiv,openalex,scholar,wos` | `arxiv,openalex,scholar,wos` |
| `--from-year` | 起始年份；arXiv 客户端过滤，WOS 生成 `PY=起始年-当前年`，OpenAlex 生成 `from_publication_date` | 不过滤 |
| `--limit` | 每个数据源最多取多少条 | 25 |
| `--out` | CSV 输出路径 | `papers_<时间戳>.csv` |

单独运行某个源：`python scripts/my_arxiv_search.py`、`python scripts/my_openalex_search.py`、`python scripts/my_wos_search.py`、`python scripts/my_scholar_search.py`（占位，参数同上）。

## 输出与留痕

保证每行带 `query`、`source`、`retrieved_at`；结果列含 `title`、`year`、`venue`、`doi`、`arxiv_id`、`citations`。同一论文被多个源命中时保留多行，每源一行，不去重；新一轮检索写入新文件，不覆盖旧文件。

修改 CSV 结构或解释覆盖结果前，先读 `references/output-schema.md`。

## 多源覆盖对比

按 DOI（缺失时回退规范化标题）统计各源独有与重叠论文，只报告统计事实，不判断论文质量。匹配算法见 `references/output-schema.md`。

## 工作流程

1. 确认检索词、年份范围、数据源与每源条数，缺省时使用快速开始中的默认值
2. 选定输出文件名并运行 `scripts/search_all.py`，记录 CSV 路径
3. 校验 CSV：行数、三列留痕是否完整、DOI 是否小写
4. 汇报各源条数与覆盖对比结果，把纳入/排除决定留给用户
5. 需要扩大检索时调整检索词、年份或数据源重跑，新一轮写入新 CSV

## 参考资料

- `references/source-parameters.md` — 各源端点、参数映射、限速与重试；调试请求参数时读
- `references/output-schema.md` — CSV 字段规范与覆盖匹配算法；改输出或解释对比时读
- `references/troubleshooting.md` — 429/401/DNS/SSL/占位源排障；遇到失败时读
- `examples/sample-output.csv` — 留痕 CSV 样例

## 依赖与环境

使用 Python 3.8+；arXiv、OpenAlex 与 WOS 部分仅用标准库。WOS 源要求环境变量 `WOS_API_KEY`；OpenAlex 无需密钥即可访问（可选 `OPENALEX_API_KEY` 获得独立每日额度）；scholar 源为占位，选中时打印提示并跳过，不影响其他源。各源细节见 `references/source-parameters.md`。
