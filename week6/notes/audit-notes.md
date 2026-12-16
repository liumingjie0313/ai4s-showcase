# §4 审计链路记录（reviewer-grade audit）

对应 md §4：IV 拟合后，结果不是终点，而是链式审计的起点。

## 版本差异说明（重要）

- md 基于 StatsPAI **1.48.0**，用 `as_handle=true` 拿 `result_id`，再调 `tools.statspai.audit_result({result_id})`（MCP 路径 B）。
- 本机安装的是 **1.53.0**。Python 路径 A 下：
  - 函数名由 `audit_result` 变为 `sp.audit(result=...)`；
  - 数据加载由 `load_data` 变为 `sp.load_dataset("card_1995")`；
  - 描述由 `describe_data` 变为 `sp.describe` / `sp.sumstats`。
- 审计引擎语义一致，输出同构。本笔记按路径 A 记录，与 md 的路径 B 一一对应。

## 第一次审计（补跑 AR 之前）

调用：`sp.audit(m)`，其中 `m = sp.ivreg(FORMULA, df)`

```
Reviewer audit: IV-2SLS [iv]
1 of 2 applicable checks satisfied (passed 1, failed 0, missing 1; 1 n/a)

  passed  weak_instrument         value 16.72 vs threshold 10
  n/a     overid_test             just-identified; no restriction to test
  missing anderson_rubin_ci       run sp.anderson_rubin_ci
```

结构化 summary（存于 `output/card1995-results.json` → `audit.summary`）：

| 字段 | 值 | 含义 |
|---|---|---|
| passed | 1 | weak_instrument（F=16.72 > 10） |
| missing | 1 | anderson_rubin_ci（该跑还没跑） |
| not_applicable | 1 | overid_test（恰好识别，带 reason，不计入分母） |
| n_total | 2 | 2 项适用检查（not_applicable 被排除） |

**这正是 md §6 验收点**：`not_applicable`（overid_test，带 reason、不计入分母）与 `not_run`/`missing`（anderson_rubin_ci，该跑还没跑）的区别在此实证可见。

## 补跑 Anderson-Rubin 弱工具稳健推断

调用：

```python
sp.anderson_rubin_ci("lwage", "educ", ["nearc4"],
                     exog=["exper","expersq","black","south","smsa"], data=df)
```

结果：AR 95% 置信集 = **[0.0384, 0.2612]**（单连通区间）。它与 2SLS 的常规 CI [0.0358, 0.2288] 同号且不相交于 0——即便存在弱工具，educ 的正效应依然稳健。

> md 里 signature 用 `controls=`；1.53.0 实际参数名是 `exog=`。这体现"以官方文档/实际签名为准"的工程习惯。

## 第二次审计（补跑 AR 之后）

调用：`sp.audit(m, evidence={"anderson_rubin": {"has_run": True}})`

```
Reviewer audit: IV-2SLS [iv]
2 of 2 applicable checks satisfied (passed 2, failed 0, missing 0; 1 n/a)

  passed  weak_instrument         value 16.72 vs threshold 10
  n/a     overid_test             just-identified; no restriction to test
  passed  anderson_rubin_ci       value {'has_run': True} vs threshold -
```

missing 项被补齐 → 2/2 适用检查全部满足，overid_test 依旧 not_applicable。

##方法论提醒（不可委托给 AI）

- weak_instrument **passed** 表示"未能拒绝弱工具原假设"，不等于"工具一定强"（diagnostics 原文措辞：a passed diagnostic is a failure to reject, not a proof）。
- overid_test **not_applicable**：一个工具对一个内生变量，恰好识别，没有多余矩条件可检验——排除性约束**完全无法统计检验**，只能靠 Card 的设计论证（nearc4 的地理外生性 + 控制变量缓解旁路）。
- Anderson-Rubin 对弱识别稳健，补跑它把"弱工具稳健推断"这块证据补上，是审稿人预期清单的一部分。
