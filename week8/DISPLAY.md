# W8 · LangGraph 科研智能体与社会仿真

> 本周交付围绕「生成 → 批评 → 修订」这条主线逐层升级：StateGraph 基础图 → 按需工具与 MCP → Subagents 多智能体编排 → Streamlit + Mesa 舆论极化仿真。完整运行输出与反思题见 `week8/EXPERIMENT-LOG.md`。

## 一、交付概览

| 模块 | 内容 | 源码位置 | 状态 |
|---|---|---|---|
| 第 1 节 · StateGraph | 最小热身图、生成/批评/修订循环、心智图（感知→反思→决策） | `week8/coding/` | 离线冒烟通过 |
| 第 2 节 · 工具与 MCP | 手写工具循环、玩具 MCP server/client、StateGraph 装工具、Zotero 只读白名单 | `week8/coding/` | 离线 play 通过 |
| 第 3 节 · Subagents | 主智能体 `research_lead` + 3 个子智能体即工具 + 共享工作区 + 预算收口 | `week8/hypothesis-gen-multiagent/` | 已归档 |
| 仿真主作业 · A+B | 设计方案 + Mesa 规则世界 + Streamlit 配置台 + 同 seed A/B 工件 | `week8/simu-design/ai-writing-polarization/` | 完成并验收 |

## 二、架构主线

- **角色层图**：`START → generate → critic → route_after_critic`，`MAX_ROUNDS=3` 兜底；`critic` 内部按需调用 Zotero MCP 的 2 个只读工具（`zotero_search_items` / `zotero_semantic_search`），白名单二次校验挡住写/删工具。
- **认知层图**：`perceive → reflect → decide`，`has_neighbors` 条件边短路到 `hold`，零邻居不调 LLM。
- **Subagents 模式**：上下文隔离 + 工具权限隔离 + 预算约束；只有 `literature_scout` 持有 MCP 工具，`critic` 经共享工作区 `Workspace` 拿到完整证据而非主智能体转述。
- **仿真三层**：Streamlit 配置台与可视化 / Mesa 世界层 / LangGraph 心智层，唯一结合缝是 `Agent.step()` 里一次 `graph.invoke()`。

## 三、离线验证结果

| 命令 | 结果 |
|---|---|
| `coding/warmup.py` | 输出 `hello world`，状态随图流动 |
| `coding/test_task2.py` | PASS / REVISE / 小写裁决 / 路由 4 场景全通过，MAX_ROUNDS 兜底生效 |
| `coding/play_mcp_client.py` | `initialize → tools/list → tools/call`：发现 2 工具，错误参数返回 `is_error=True` 不崩 |
| `coding/play_tool_graph.py` | `roll → draw → verdict → END`，MCP 工具写入状态字段 |

## 四、仿真主作业：破茧干预 A/B（同 seed 42）

研究问题：同阵营邻居占比更高的回音室结构是否提高态度极化？跨群破茧能否缓解？

| 轮次 | 基线 A 极化 | 干预 B 极化 | 基线跨群暴露率 | 干预跨群暴露率 |
|---|---|---|---|---|
| 0 | 0.700 | 0.700 | 0.077 | 0.077 |
| 2（干预轮） | 0.713 | 0.663 | 0.077 | 0.200 |
| 6（末轮） | **0.789 ↑** | **0.643 ↓** | 0.077 | 0.200 |

结构自变量 `cross_cutting_ratio` 先阶跃上升，结果指标 `polarization` 随后由升转降；同 seed 两次运行 `run.json` 的 SHA-256 完全一致；Streamlit 无头 AppTest「改参数 → 运行 → 出图」闭环 0 异常；`llm_calls = 0`，零成本。

## 五、执行边界与后续

本次按最小工作量完成**离线可跑**范围。真实 LLM 与 Zotero MCP 环节需配置 `LLM_API_KEY`、Zotero 桌面端与 `zotero-mcp`；Subagents 案例另需 `langchain` / `langchain-openai`。相关代码已完整归档，配置就绪后可逐一复现（详见 `week8/EXPERIMENT-LOG.md` 与 `week8/README.md`）。
