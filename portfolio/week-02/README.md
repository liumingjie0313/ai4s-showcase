# W2 交付整理包：检索脚本 + 个人检索 skill

> 本文件夹按两份实验讲义整理：`opencode-search-lab.md`（第2节·检索脚本）和 `skill-lab.md`（第3节·把脚本做成 skill）。
> 本机已有完整的 W2 资产（在 `week11/`），本包把它们归拢成一份可直接查阅/提交的交付包。
> 两份讲义原文见 `00-实验讲义/`；逐项交付状态见「四、交付清单核对」。

---

## 一、两份文档梳理

### 文档 A：`opencode-search-lab.md`（第2节 · 用 opencode 开发文献检索脚本）

**核心目标**：学会「用 opencode + 官方 API 文档」写出能跑的检索脚本——**脚本是载体，方法可迁移到任何 API**。

**贯穿全文的工作循环**（AI 执行、人定标准）：
```
① 查官方文档（endpoint、参数、认证、限流）
② 把需求 + 文档要点写成 prompt 交给 opencode
③ 运行脚本，看结果是否符合预期
④ 不对 → 把报错原样贴回给 opencode → 改 → 再跑
```
关键习惯：**把官方文档 URL 写进提示词**，让 opencode 读了文档再写代码，不凭训练记忆。

**三源总览**（讲义原定）：

| 源 | 认证 | 每页上限 | 免费限流 | 返回 | 特点 |
|---|---|---|---|---|---|
| arXiv | 无需 | ≤100 | 1 次/3 秒 | Atom XML | 预印本（CS/物理/量化） |
| Google Scholar（经 SerpAPI） | `api_key` | ≤20 | ~100 次/月 | JSON | 综合最广、有被引、含灰色文献、**无摘要** |
| Web of Science（Starter） | `X-ApiKey` 请求头 | ≤50 | 1 次/秒、50 次/天 | JSON | SSCI/SCI 正式刊、有被引 |

读文档永远先找四样：**接口地址、必填参数、认证方式、限流规则**。

**两个微实验**：① arXiv 最小调用（打印前 5 条标题，含超时 30s、重试 3 次退避）；② 换源到 GS 与 WoS，结果写带 `query/source/retrieved_at` 留痕列的 CSV，对比三源覆盖差异。

**讲义交付物（对接 W2）**：① 三个可运行脚本；② 三份带留痕列 CSV（合计 ≥20 篇不重复）；③ 一张三源对比表。

### 文档 B：`skill-lab.md`（第3节 · 把检索脚本做成 skill）

**核心目标**：把一次性脚本升级成**可复用 skill**——学会「为什么需要 skill、skill 怎么构成、怎么从头构建、怎么质检改进」。

**形态演进**：一次性脚本（沉底遗忘）→ 参数化脚本（只有你会用）→ **skill**（说一句「帮我检索文献」自动触发，跨项目复用）。skill 把方法论固化成资产。

**skill 结构**：`SKILL.md`（必填：frontmatter 元信息 + 正文） + `scripts/`（可执行脚本）。
- **`description` 是触发的唯一杠杆**：写清使用场景、触发关键词、明确不做什么；正文不影响触发。
- 边界写进 skill 本身：「人定纳入排除标准，本 skill 只检索与去重」。

**四步构建**：定边界 → 起草 SKILL.md（人改触发词）→ 收编脚本 → 实测。工具用 `skill-creator`。
**质检闭环**（像论文送审）：`skill-quality-reviewer` 体检 → `skill-improver` 按报告改进 → 同座互测 3 组说法（至少触发 2 次）。
**用 skill 干活**：人先定纳入排除标准，AI 按标准对 CSV 逐条标注「拟纳入/拟排除/待定」，人抽查 10 条——不同意率高就改标准而不是手改结果。

**讲义交付物**：① 个人检索 skill `.opencode/skills/my-paper-search/`（SKILL.md + scripts/，含一轮质检改进记录）；② 三源对比表；③ 标注了拟纳入/拟排除/待定的文献库 CSV。

---

## 二、本机相关内容检查结果（都有）

| 讲义要求 | 本机资产 | 原始位置 | 完整度 |
|---|---|---|---|
| 三个可运行脚本 | my_arxiv / my_wos（两版）+ my_scholar（占位）+ my_openalex + search_all + _common | `week11/` 及 `week11/.opencode/skills/my-paper-search/scripts/` | ✅ 有（详见下方差异说明） |
| 带留痕列 CSV | 2 份：`acceleration_capital_contribution_results.csv`（30 条）、`company_law_papers.csv`（10 条），列含 query/source/retrieved_at | `week11/` | ✅ 有（合计 40 行） |
| 个人检索 skill | `my-paper-search/`（SKILL.md v1.2.0 + scripts/ + references/ + examples/） | `week11/.opencode/skills/my-paper-search/` | ✅ 完整 |
| 一轮质检改进记录 | 初评 74(C) → 改进计划 → 更新报告 → 复评 94.5(A) 共 4 份 | `week11/` | ✅ 完整（改进全落实） |
| 三源对比表 | 无独立成文的文件；本机数据可整理出「两源对比」（arXiv/Scholar 无真实命中数据） | — | ⚠️ 见 `05-对比表与初筛/` |
| 标注了拟纳入/排除的文献库 CSV | 无现成标注版（讲义第5节的初筛步骤产物） | — | ⚠️ 见 `05-对比表与初筛/` |

**环境参考**：`venv-setup.md`（W2 虚拟环境）、`W1-setup.md`（W1 Python/Cursor/opencode 安装）已放入 `06-环境参考/`。

---

## 三、文件夹结构

```
week2/
├── README.md                       ← 本文件：文档梳理 + 交付核对
├── 00-实验讲义/
│   ├── opencode-search-lab.md      ← 文档 A 原文
│   └── skill-lab.md                ← 文档 B 原文
├── 01-检索脚本/                    ← 脚本最终版（skill 收编后）
│   ├── my_arxiv_search.py / my_scholar_search.py / my_wos_search.py
│   ├── my_openalex_search.py / search_all.py / _common.py
│   └── 早期版/                     ← 微实验第2节的原始脚本（未收编版）
├── 02-留痕CSV/                     ← 2 份带留痕列 CSV + skill 样例
├── 03-检索skill/my-paper-search/   ← 个人检索 skill 完整目录
│   ├── SKILL.md / scripts/ / references/ / examples/
├── 04-质检改进记录/                ← 初评 + 改进计划 + 更新报告 + 复评
├── 05-对比表与初筛/                ← 三源对比表 + 初筛标注说明
└── 06-环境参考/                    ← venv-setup + W1 setup
```

---

## 四、交付清单核对（两份讲义的「实验交付」节）

| # | 讲义要求 | 本包位置 | 状态 |
|---|---|---|---|
| A1 | 三个可运行脚本（arxiv/scholar/wos） | `01-检索脚本/` | ✅ 有（scholar 为占位实现；实际用 openalex 替代，见下） |
| A2 | 三份带留痕列 CSV（≥20 篇不重复） | `02-留痕CSV/` | ✅ 有 2 份共 40 行（openalex+wos；无 arxiv/scholar 独立 CSV） |
| A3 | 一张三源对比表 | `05-对比表与初筛/三源对比表.md` | ⚠️ 讲义三源框架 + 本机两源真实数据；缺 arxiv/scholar 实测 |
| B1 | 个人检索 skill（含一轮质检改进记录） | `03-检索skill/` + `04-质检改进记录/` | ✅ 完整（74→94.5，改进全落实） |
| B2 | 三源对比表（第3节实测数据） | 同 A3 | ⚠️ 同上 |
| B3 | 标注拟纳入/拟排除/待定的文献库 CSV | `05-对比表与初筛/初筛标注说明.md` | ⚠️ 无现成标注版，已给出标注方案与待办 |

---

## 五、必须知道的两点差异（诚实说明）

1. **源不同**：讲义原定 arXiv / Google Scholar(SerpAPI) / Web of Science **三源**；本机实际做的是 **OpenAlex / Web of Science 两源**——`my_scholar_search.py` 是占位实现（选中时打印提示并跳过），没有真实 SerpAPI key，`my_arxiv_search.py` 有脚本但 CSV 里没有 arxiv 命中数据。这是本机相对讲义的偏差，提交/答辩时应如实说明；三源对比表按讲义框架给出，真实数据只填了两源。
2. **CSV 数量**：讲义要求三份 CSV；本机只有两份（`acceleration_capital_contribution_results.csv` 30 条、`company_law_papers.csv` 10 条），合计 40 行、去重后约 38 条，满足「≥20 篇不重复」但源覆盖不全。

> 本包为**整理副本**，未改动 `week11/` 等原始目录；原始资产仍在原位置，可回溯。
