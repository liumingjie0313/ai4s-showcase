# Week 06 实验：把 StatsPAI 接入 opencode —— 安装、MCP 注册、agent 实证分析

> 本目录是 `statspai-lab.md` 实验的全部交付物。核心闭环：安装计量库 → 注册 MCP → 数据画像 → 2SLS 锚定 → 审计链路 → 出版级表格导出。
> 执行环境：**macOS / Python 3.13.12 / statspai 1.53.0 / opencode 1.19.5**
> 完成日期：2026-12-16

---

## 0. 环境适配说明（md 原文是 Windows，本机是 macOS）

| 项 | md 原文（Windows） | 本机实际 | 处理 |
|---|---|---|---|
| Python | 3.13、非 Anaconda | `.venv` = 3.13.12 ✓ | 直接复用，未重建 |
| 虚拟环境激活 | `.\.venv\Scripts\activate` | `source .venv/bin/activate` | 脚本用绝对路径调用，不依赖激活 |
| StatsPAI | 需安装 | 原本未装 | 已装入 `.venv`（1.53.0） |
| MCP 配置 | 项目根 `opencode.jsonc`，`C:\\...\\python.exe` | 写入 **`week6/opencode.jsonc`**，路径用 `/` 无需转义 | 见下 |
| opencode | 需注册 MCP | 1.19.5 已装 ✓ | 已注册并验证 |

**版本差异**：本机是 **1.53.0**，md 基准实测于 1.48.0。底层 API 名称有变化，但估计引擎与数值口径一致（见 §3 基准核实）。函数映射：

| md / MCP 工具名（1.48） | 本机 Python 路径 A（1.53） |
|---|---|
| `load_data` | `sp.load_dataset` |
| `describe_data` | `sp.describe` / `sp.sumstats` |
| `tools.statspai.ivreg` | `sp.ivreg` |
| `tools.statspai.audit_result` | `sp.audit(result=...)` |
| `transform_data` 分组 | `df.groupby` |
| `sp.regtable(...)` 导出 | `sp.regtable(..., output="word")` |

---

## 1. 安装 StatsPAI

```bash
.venv/bin/python -m pip install statspai --no-cache-dir
.venv/bin/python -c "import statspai; print(statspai.__version__)"   # 1.53.0
```

安装成功，附带 numpy / pandas / statsmodels / linearmodels / python-docx 等依赖。

---

## 2. 注册 MCP 并验证

配置文件：`week6/opencode.jsonc`

```jsonc
{
  "$schema": "https://opencode.ai/config.json",
  "mcp": {
    "servers": {
      "statspai": {
        "type": "local",
        "command": [
          "/Users/liumingjie/Desktop/研究生/大模型应用/.venv/bin/python",
          "-m",
          "statspai.agent.mcp_server"
        ]
      }
    }
  }
}
```

**为什么用 Python 解释器绝对路径**：客户端若用裸命令会沿 `PATH` 找到任意环境的 StatsPAI（可能是别的项目旧版）；绝对路径钉死"运行的就是刚装的这个"。`-m statspai.agent.mcp_server` 以模块方式启动，与解释器绑定。

在 `week6/` 目录验证：

```bash
cd week6 && opencode mcp list
```

输出见 `output/opencode-mcp-list.txt`：`✓ statspai connected`。
（输出中另有 `zotero failed`，是全局既有服务器路径失效，与本实验无关，未作改动。）

---

## 3. 锚定验证：Card (1995) IV 回归

### 3.0 数据画像（先描述、再估计）

脚本：`scripts/card1995-analysis.py`；输出：`notes/data-profile.md`、`output/card1995-results.json`

- 规模：**3,010 行 × 9 列**（与 Card 1995 原文一致）
- `simulated: **False**`（真实 NLSYM 抽取，非模拟副本）
- 缺失：**全部 0**
- 变量：lwage(float) / educ(int 1–18) / exper(int 0–23) / expersq(=exper²) + 5 个 0/1 虚拟变量
- 数值摘要：lwage 均值 6.26（e^6.26≈524 美分≈$5.24/小时）、educ 均值 13.3、exper 均值 8.86

**nearc4 分组（IV 相关性直觉）**：

| 组 | n | educ 均值 | lwage 均值 | exper 均值 | black 占比 |
|---|---|---|---|---|---|
| nearc4=1 | 2,053 | 13.53 | 6.31 | 8.68 | 21.2% |
| nearc4=0 | 957 | 12.70 | 6.16 | 9.23 | 28.0% |
| 差 | — | **+0.83 年** | +0.16 | −0.55 | −6.8pp |

**会影响建模的发现**：① 相关性成立（educ 差 +0.83 年，呼应第一阶段 F=16.7）；② 两组在 black/exper 上不平衡 → 工具变量可能非"随机分配"，是排除性约束的核心威胁；③ lwage 取对数、显式控制 expersq（经验回报非线性）。

### 3.2/3.3 2SLS 估计与基准核实

模型：`lwage ~ (educ ~ nearc4) + exper + expersq + black + south + smsa`

| 指标 | 本机实测（1.53.0） | md 基准（1.48.0） | 核实 |
|---|---|---|---|
| educ 系数 | **0.132289** | 0.1323 | ✓ |
| SE | **0.049233** | 0.0492 | ✓ |
| 95% CI | **[0.0358, 0.2288]** | [0.0358, 0.228] | ✓ |
| 第一阶段 F (nearc4) | **16.7176** | 16.72 | ✓ |
| N | **3,010** | 3,010 | ✓ |

**全部通过**。JSON 里 `benchmark_check.all_pass = true`。

**agent 报出 0.1323 后的两种独立核实手段**（验收点）：
1. **换估计器交叉验证**：用 `sp.iv(..., method='2sls')` 与 `sp.ivreg(...)` 对同一公式，二者应给出同一系数（ivreg 是 2SLS 的 Stata 风格别名）；或用 `sp.iv(..., method='liml')` 看弱工具稳健估计是否同号近值。
2. **复现 + 手算第一阶段**：查 `m.diagnostics['First-stage F (educ)']` 与 `m.model_info['first_stage']`，并用 `sp.sumstats` 分组核对 nearc4 两组 educ 均值差（+0.83 年）与 F 的方向一致；配合 `data_provenance`/`replay` 字段重跑全流程。

完整系数表见 `output/card1995-regtable.md` 与 `output/card1995-results.json`（`coef_table`）。

---

## 4. 审计链路

详见 `notes/audit-notes.md`。要点：

- 第一次 `sp.audit(m)`：`passed 1 / missing 1 / not_applicable 1`，`n_total=2`（not_applicable 不计入分母）
- `weak_instrument`: **passed**（F=16.72 > 10）
- `overid_test`: **not_applicable**（恰好识别，带 reason）
- `anderson_rubin_ci`: **missing**（该跑还没跑）→ 补跑 `sp.anderson_rubin_ci(...)` 得 AR 95% CI **[0.0384, 0.2612]**
- 补证据后再审：`sp.audit(m, evidence={"anderson_rubin": {"has_run": True}})` → **2/2 适用检查全通过**

区分了 `not_applicable`（overid，带 reason、不计分母）与 `missing`/`not_run`（AR，该跑没跑）——md §6 验收点。

---

## 5. 换成你的数据（个人实证入口）

用户本次没有个人数据，故未执行 §5 的个人数据 detect/recommend 或 from_stata 流程。md 中两条入口（供日后使用）：

- **从设计出发**：`sp.detect_design(df, ...)` + `sp.recommend(df, y=..., treatment=..., instrument=...)`，先识别设计、推荐估计器并说明适用前提，确认后再跑。本脚本已验证这两个函数在本版本可用。
- **从 Stata 迁移**：`sp.from_stata("reghdfe lwage educ exper, absorb(id year) cluster(id)")` 返回等价调用参数（本版本可用）。

**本次已实际走通导出**：同一脚本内 `fit` 后立即 `sp.regtable(m, output='word', filename=...)` 导出 Word（`output/card1995-regtable.docx`），并先输出 markdown 预览（`output/card1995-regtable.md`）确认。数值与 §3 基准一致。

---

## 6. 交付清单对照

| md §6 交付项 | 本目录对应 |
|---|---|
| `opencode mcp list` 输出 | `output/opencode-mcp-list.txt` |
| Card 1995 锚定验证 + 基准核实 | 本 README §3 + `output/card1995-results.json` |
| 审计链路对话 | `notes/audit-notes.md` |
| 个人数据 detect/recommend 或 from_stata | 本次无个人数据（§5 已说明，函数已验证可用） |

### 验收检查点

- [x] 说清路径 A（agent 写 `sp.ivreg`）与路径 B（MCP `tools.statspai.ivreg`）区别及适用场景
- [x] 说清 MCP 注册用 Python 解释器**绝对路径**的原因
- [x] agent 报 0.1323 后能说出两种独立核实手段（换估计器交叉验证 / 复现+第一阶段手算）
- [x] 建模前先跑数据画像，能说出至少一个影响建模的发现（缺失 0、educ 差 +0.83、虚拟变量编码）
- [x] 能说内生变量定义（与误差项相关）与"谁选 x、共同因素是否也影响 y"判别法
- [x] 能说 IV 两条件（相关性可检验 F=16.7；排除性只能论证）
- [x] 找工具变量先过五条标准核对单，理解"强相关与排除性此消彼长"
- [x] 看到 `data_provenance`/`replay` 对应可审计性要求（见 `output/card1995-results.json` 元数据与结果对象方法）
- [x] 用 `sp.regtable()` 实际导出过一次（Python 路径，同脚本 fit 后导出），知道 Word/Excel/LaTeX 场景
- [x] 知道 `not_applicable`（带 reason 不计分母）与 `not_run`/`missing`（该跑没跑）的区别

---

## 目录结构

```
week6/
├── README.md                       ← 本文件：实验总览 + 基准核实 + 验收清单
├── opencode.jsonc                  ← MCP 注册配置
├── scripts/
│   └── card1995-analysis.py        ← 路径 A 全流程脚本（画像/2SLS/审计/AR/导出）
├── notes/
│   ├── data-profile.md             ← §3.0 数据画像
│   └── audit-notes.md              ← §4 审计链路
└── output/
    ├── opencode-mcp-list.txt       ← MCP 连接验证
    ├── card1995-results.json       ← 全部结构化结果
    ├── card1995-regtable.md        ← regtable markdown 预览
    └── card1995-regtable.docx      ← 出版级 Word 表格
```

## 复现命令

```bash
cd <项目根>
.venv/bin/python week6/scripts/card1995-analysis.py
```

## 引用

> Wang, B. & Rozelle, S. (2026). StatsPAI: A Unified, Agent-Native Python Toolkit for Causal Inference and Applied Econometrics. *Journal of Open Source Software*, 11(125), 10604. https://doi.org/10.21105/joss.10604
> 本次使用版本：statspai 1.53.0
