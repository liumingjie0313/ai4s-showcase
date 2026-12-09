# 数据源参数与接口说明

## arXiv

- 端点：`http://export.arxiv.org/api/query`（服务端 301 跳转 https）
- 检索式：`all:<检索词>`；也支持 `ti:`、`au:`、`abs:` 前缀与 `AND`、`OR`、`ANDNOT` 算子（大写，括号分组）
- 参数：`start=0`（起始下标，从 0 开始）、`max_results=<limit>`
- 返回：Atom XML，`<feed>` 下每个 `<entry>` 为一篇论文，命名空间 `http://www.w3.org/2005/Atom`
- 抽取字段：`title`、`published`（前 4 位为年份）、`id`（末段为 arXiv ID）、`arxiv:doi`（转小写）、`arxiv:journal_ref`
- 年份过滤：`--from-year` 在客户端按 `published` 年份过滤
- 请求策略：超时 30 秒；网络错误重试 3 次（退避 2 秒、4 秒）；429 时优先使用 `Retry-After`，至少等待 5 秒；请求带自定义 User-Agent
- 被引数：接口不提供，`citations` 留空

## OpenAlex

- 端点：`https://api.openalex.org/works`
- 检索参数：`search=<检索词>`，匹配标题、摘要、全文与关键词；支持 `AND`、`OR`、`NOT`（大写）与双引号短语；通配符需用 `search.exact`
- 参数：`per-page`（上限 100，本技能用 25）、`page`（从 1 开始）、`select`（只取需要字段，减小响应体积）、`filter=from_publication_date:<起始年>-01-01`
- 鉴权：无需密钥即可访问；可选环境变量 `OPENALEX_API_KEY`（`Authorization: Bearer`），免费 key 提升配额
- 限速：无 key 为每 IP 10 次/秒且共享每日 $0.10 预算；免费 key 30 次/秒、每日 $1；`search` 请求按 $1/1000 次计费；429 响应带 `Retry-After`
- 返回：JSON，结果在 `results` 数组，`meta.count` 为总命中数，`meta.cost_usd` 为本次调用成本
- 抽取字段：`title`/`display_name`（去除 HTML 标签与实体）、`publication_year`、`primary_location.source.display_name`、`doi`（从 `doi.org/` 链接截取并转小写）、`cited_by_count`、`locations[].landing_page_url`（可提取 arXiv ID）
- 年份过滤：`--from-year` 生成 `filter=from_publication_date:<起始年>-01-01`
- 请求策略：超时 30 秒；网络错误重试 3 次（退避 2 秒、4 秒）；429 优先使用 `Retry-After`，至少等待 2 秒

## Web of Science Starter API

- 端点：`https://api.clarivate.com/apis/wos-starter/v1/documents`（路径为 `apis`）
- 鉴权：请求头 `X-ApiKey`，值从环境变量 `WOS_API_KEY` 读取
- 检索式：裸词转为 `TS=("<词>")` 并用 ` AND ` 连接；`--from-year` 追加 ` PY=<起始年>-<当前年>`
- 参数：`q` 检索式、`db=WOS`、`limit=25`、`page`（从 1 开始）、`sortField=RS+D`（相关度降序）
- 返回：JSON，结果位于 `hits` 数组；`metadata.total` 为总匹配数
- 抽取字段：`title`、`source.publishYear`、`source.sourceTitle`、`identifiers.doi`（转小写）、`citations` 中 `db=WOS` 的 `count`
- 翻页：每页 25 条，页数 = `ceil(limit/25)`；翻页间隔 1.1 秒（免费额度 1 次/秒）
- 套餐差异：免费试用计划不返回被引数，此时 `citations` 可能为空

## Google Scholar（占位）

- 无官方 API；当前 `scripts/my_scholar_search.py` 为占位实现
- 行为：选中 `scholar` 源时向 stderr 打印提示并返回空列表，不影响其他源
- 后续可选方案：`scholarly` 等非官方库（需自行评估反爬与合规风险）

## 统一字段映射

| CSV 字段 | arXiv | OpenAlex | WOS |
|---|---|---|---|
| `year` | `published[:4]` | `publication_year` | `source.publishYear` |
| `venue` | `arxiv:journal_ref`（缺失为 `arXiv`） | `primary_location.source.display_name`（缺失为 `OpenAlex`） | `source.sourceTitle` |
| `doi` | `arxiv:doi` 小写 | `doi` 链接截取后小写 | `identifiers.doi` 小写 |
| `arxiv_id` | `id` 末段 | `locations` 中 `arxiv.org/abs/` 末段 | 空 |
| `citations` | 空 | `cited_by_count` | `citations[db=WOS].count` |
