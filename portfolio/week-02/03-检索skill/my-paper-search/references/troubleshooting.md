# 故障排查

## arXiv

**429 Too Many Requests / Unknown Error**

- 原因：请求过频，CDN 临时限流
- 处理：脚本已自动退避（优先 `Retry-After`，至少 5 秒）；仍失败时等待数分钟后重跑；避免连续多次调用同一检索

**CERTIFICATE_VERIFY_FAILED**

- 原因：python.org 版 Python 未内置根证书
- 处理：脚本已内置回退（certifi → `/etc/ssl/cert.pem`）；仍失败时安装 certifi 或运行 Python 的 Install Certificates 脚本

**The read operation timed out**

- 原因：网络到 export.arxiv.org 抖动
- 处理：脚本重试 3 次；持续超时检查网络/代理后重跑

## OpenAlex

**HTTP 429 Too Many Requests**

- 原因：无 key 时按 IP 共享 10 次/秒与每日 $0.10 预算；含 5 个以上 `AND`/`OR`/`NOT` 的检索限 1 次/秒
- 处理：脚本按 `Retry-After` 自动退避；配置免费 key（`export OPENALEX_API_KEY=<密钥>`）获得独立额度；减少布尔算子

**HTTP 400 Request URL too long**

- 原因：检索式过长（URL 超过约 8 KB）
- 处理：缩短检索词或改用 POST/OQL（见 OpenAlex 文档）

**被引列为空**

- 原因：该文献在 OpenAlex 中没有 `cited_by_count` 或值为空
- 处理：属数据本身缺失，非脚本错误

**每日预算用尽**

- 原因：无 key 时与其他使用者共享同一 IP 的每日 $0.10
- 处理：申请免费 key 并通过 `OPENALEX_API_KEY` 使用

## Web of Science

**HTTP 401**

- 原因：未设置或无效的 `WOS_API_KEY`
- 处理：`export WOS_API_KEY=<WOS密钥>` 后重跑

**HTTP 429**

- 原因：超过套餐频率
- 处理：翻页间隔保持 ≥1.1 秒；降低 `--limit` 或减少重复调用

**nodename nor servname provided（DNS 解析失败）**

- 原因：本机 DNS 或网络瞬时异常
- 处理：检查网络/VPN 后重跑

**被引列为空**

- 原因：免费试用计划不返回被引数
- 处理：属于套餐限制，非脚本错误

## Google Scholar

**提示"当前为占位，已跳过"**

- 原因：占位实现，正常行为
- 处理：无需处理；需要时再接入非官方库并评估合规风险

## 通用

**CSV 打开中文乱码**

- 原因：部分工具不支持 BOM
- 处理：文件已用 `utf-8-sig` 写出；用 Excel 直接打开或按 UTF-8 导入

**覆盖对比重合度低**

- 原因：各库收录范围不同；arXiv 常缺 DOI，只能按标题匹配
- 处理：属正常现象，仅作覆盖参考，不做质量或纳入判断

**CSV 只有表头**

- 原因：所有源均失败或 scholar 占位且未启用其他源
- 处理：查看 stderr 中的各源错误信息，修复后重跑
