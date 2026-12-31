# Week 08 实验记录与反思

> 执行边界（已确认）：**离线可跑 + 仿真路线 A+B + 展示页 W8 增量更新**。
> 环境：项目根 `.venv` 补装 `langgraph 1.3.6`、`mcp 2.4.1`、`fastmcp 4.2.12`、`mesa 3.5.5`、`networkx 3.7`、`plotly 7.3.0`、`streamlit 1.69.0`、`pyyaml 6.0.5`、`openai 3.77.0`、`python-dotenv 1.2.5`。未安装 `langchain` / `langchain-openai` / `zotero-mcp-server`；无 `LLM_API_KEY`、无 Zotero 桌面端与 `zotero-mcp` 可执行文件。

## 1 第 1 节：StateGraph 入门

**离线验证（通过）**

- `coding/warmup.py` → `hello world`
- `coding/test_task2.py`（先以参考实现 `coding/task2.py` 作为 `week8/task2.py`）：
  ```
  [PASS]    round=1  passed=True  调用次数=2
  [REVISE]  round=3  passed=False  调用次数=6
  [小写]    round=3  passed=False  调用次数=6   ← 匹配失败，退化为跑满上限
  [OK] 图接线 / 条件边路由 / MAX_ROUNDS 兜底 / 裁决解析 均符合预期
  ```

**卡点**：`task1.py` / `task2.py` / `mind_graph_simple.py --demo` 需真实 LLM 与 `LLM_API_KEY`，本轮未执行；代码已归档于 `coding/`。

## 2 第 2 节：工具与 MCP

**离线验证（通过）**

- `coding/play_mcp_client.py`：`initialize()` → `tools/list` 发现 2 个工具（`roll_dice`、`draw_lot`，含 `inputSchema`）→ `tools/call` 返回 `🎲 掷出 6 点（6 面骰）`、`🎯 抽中：跑实验`；传错参数返回 `is_error: True` + pydantic 校验错误，客户端不崩。
- `coding/play_tool_graph.py`：`START → roll → draw → verdict → END`，最终状态 `骰子说：🎲 掷出 1 点（6 面骰）／抽签说：🎯 抽中：先查文献`；换 `zotero_search_items` 无需改图形状。

**卡点**：`coding/zotero_mcp_tools.py --tools` 报 `FileNotFoundError: 找不到 zotero-mcp`，因此 `task2_mcp.py`、`test_task2_mcp.py`、白名单 2 个只读工具自检与兜底验证未执行；`play_run_agent.py` / `play_toolnode.py` 需 LLM key。代码均已归档。

## 3 第 3 节：Subagents 多智能体

**卡点**：`hypothesis-gen-multiagent/task2_multiagent.py` 需要 `langchain 1.7.1` + `langchain-openai 1.8.11` + `LLM_API_KEY` + Zotero MCP（不可用即 `sys.exit(1)`，不伪造空证据）。按最小工作量未装大模型链、未运行；`task2_multiagent.py` 与 `test_task2_multiagent.py`、`README.md` 已归档。

## 4 仿真应用主作业（路线 A+B）

- 设计文档：`simu-design/ai-writing-polarization/DESIGN.md`（八要素 + 10 节模板齐全）
- 实现：`src/sim.py`（Mesa 3.x `rng=seed` / `super().__init__(model)` / `AgentSet.shuffle_do("step")` / `NetworkGrid` / `DataCollector`）、`app.py`（Streamlit 侧栏配置 → 运行 → 极化曲线 / 跨群暴露率 / 网络回放 / 逐轮留痕 / A-B 对比）
- 运行工件：`runs/run.json`（config / seed / 逐轮 opinions+edges+metrics / trace / cost）
- A/B 实测（同 seed 42，12 agent × 6 轮，community 拓扑）：
  ```
  基线极化    : [0.700, 0.703, 0.713, 0.727, 0.745, 0.766, 0.789]   ↑
  破茧极化    : [0.700, 0.703, 0.663, 0.642, 0.633, 0.635, 0.643]   ↓
  基线跨群暴露: [0.077 × 7]
  破茧跨群暴露: [0.077, 0.077, 0.200 × 5]
  ```
  结构自变量（跨群暴露率）在第 2 轮阶跃上升，结果指标（极化指数）随后由上升转为回落。
- 验收：≥10 agent × ≥3 轮 ✓；改参数出可见差异 ✓；干预 A/B 跑出差异 ✓；同 seed 两次 `run.json` SHA-256 完全一致 ✓；config/轨迹/指标/成本完整落盘 ✓；Streamlit 无头 AppTest「改参数 → 运行 → 出图」闭环 0 异常 ✓；设计文档八要素 ✓；成本 `llm_calls=0` ✓。

## 5 反思题答案

### 第 1 节（StateGraph）
1. **人判断的位置**：`critic` 给出 `VERDICT` 与 `route_after_critic` 选择回修/收工处；若设断点，应放在「CRITIC 裁决回修后、是否信任并继续下一轮」的流程边界，而不是每个 LLM 节点内部——判断发生在流程交接处。
2. **去掉 `MAX_ROUNDS`**：`critic` 恒为 `REVISE` 时 `generate → critic` 无限循环，token 与调用数无上限（ReAct 式失控），只能靠 `MAX_ROUNDS` 兜底收口。
3. **同构科研环节**：W5 假设精炼「生成假设 → 方法学评审 → 修订」循环，与 W6 数据清洗的「清洗 → 复核」同样同构。
4. **认知层不该设 `interrupt`**：任务三的 `reflect` / `decide` 是一个 agent 的涌现对象；逐点人裁决会干预掉要观察的态度演化（设计文档 §10.3），且 20 agent×每轮一次会产生过多 pending 断点。

### 第 2 节（工具与 MCP）
1. **工具本质**：普通 Python 函数 + 给 LLM 看的 JSON Schema；`ToolNode` 省掉「按 name 查表执行 + 回填 ToolMessage」的样板代码，不省「调不调、最多几轮、白名单与人审批」的图设计决策。
2. **host/client/server**：play 案例中 host = `play_mcp_client.py` / `play_tool_graph.py`，client = 其中的 `ClientSession`，server = `play_mcp_server.py`；真实案例中 host 由 OpenCode 换成 Python 图、server 仍是 `zotero-mcp`——MCP 把工具实现与宿主解耦，换 host 不改 server。
3. **压住与残留的幻觉**：真实文献标题核查压住了「编造文献/断言无人研究」；证据被裁剪（600/1200/1800 字）、个人库不全、critic 只看片段，仍可能遗漏相反结论或误判新颖性。
4. **无 try/except 的后果**：`tools/list` 或 `tools/call` 异常会直接抛出并终止图；`tool_ok` 与无工具版提示词把「工具故障」降级为一种可运行的图状态，因此属于图设计的一部分。
5. **不该进自主循环的工具**：所有写/删类工具（`zotero_add_item` / `zotero_delete_item` 等）；两道防线 = `get_tools_for_task` 的白名单只暴露 2 个只读工具 schema + `call_zotero_tool` 调用前二次校验（`PermissionError`）。
6. **三种放法适配**：固定预检索节点（代码确定、可控便宜、适合每轮必查的规范流程）；critic 按需自主调用（适配临场换词、零命中换工具，适合新颖性核查）；`ToolNode`（标准 ReAct 快速搭建）；只暴露 2 个只读工具既降 schema token，也把写/删风险挡在自主循环外。
7. **错误回填而非抛异常**：把错误当 observation 回填，LLM 可换词/换工具或走方法学兜底，图不崩；代价是多一次 LLM 调用、延迟与 token 上升，且需轮数上限防死循环。

### 第 3 节（Subagents）
1. **`research_lead` 是协调者**：只持有 3 个「子智能体工具」并做委派决策，不自己写假设或检索；直接给它检索工具会丧失职责提示词隔离、子智能体上下文隔离与按角色的预算控制。
2. **critic 怎么看到证据**：scout 调 MCP → 包装层写 `Workspace.evidence` → critic 工具组装 prompt 时从工作区注入全文；主智能体只看摘要，解决「省 token、防跑偏」，包装层注入全文解决「不被主智能体转述失真」。
3. **LLM 路由的得失**：换来按 `REQUEST_SCOUT` 动态补检再复审等条件流程；付出每次委派的额外 LLM 调用、路由不确定性与预算兜底需求。适合流程开放、条件分支多的任务；流程固定时用 StateGraph 更划算。
4. **预算拒绝作为返回值**：主智能体能读懂「不能做了」并自行收敛输出最终报告；若 `raise`，主智能体与用户看到的都是异常中断，丢失已有工作区结果。
5. **三种失败位置**：零命中/工具报错在 `_call_scout_mcp` 回填文本继续；MCP 启动不可用在 `build_scout_tools` 直接 `sys.exit(1)`（前置条件不满足，不伪造空证据）；「无证据不引用文献」是提示词约束 + 代码层 `evidence=""` 时注入无证据分支共同保证。
6. **委派时间线实现**：`_ledger` 在每次委派、拒绝、子动作时按全局 `ws.step` 追加行，运行结束统一打印；并行 `tool_calls` 若在单线程内顺序执行则不乱，真正并行时需在 `_ledger` 加锁并原子分配步骤号。
7. **个人科研小队设计**：主智能体 `gap_lead`（工作流：generator → scout → critic → 汇总）；子智能体 `gap_generator`（无工具，抽研究缺口）、`literature_scout`（唯一持有 Zotero 只读 2 工具）、`gap_critic`（无工具，按证据审稿）；预算 `MAX_ROUNDS=3`、`MAX_SCOUT_CALLS=2`、`MAX_CRITIC_CALLS=5`、`MAX_DELEGATIONS=12`；写/删留给 W9 人工审批断点。

### 仿真应用（路线 A+B）
1. **三层分工**：Streamlit 管配置与可视化、Mesa 管世界推进、LangGraph 管 agent 心智；把 UI 混进 `step()` 会破坏无头可测性，把心智硬编码成规则会失去可替换性与显式认知轨迹。
2. **唯一结合缝**：`Agent.step()` 里一次 `graph.invoke()`；变成多个缝会让状态来源分散、run.json 难以审计全过程。
3. **mock 与真实 LLM 可能相反**：mock 的极化来自规则（回音激化），真实 LLM 的 RLHF 中庸倾向可能收敛；仿真结论依赖认知后端，须标注后端与规则，不能当作实证证据（silicon sampling 效度边界）。
4. **结构自变量**：`cross_cutting_ratio` 先于结果指标变化、由拓扑与干预决定，不是立场演化的结果；本系统里它同样扮演该角色（0.077→0.200 后极化由 ↑ 转 ↓）。
5. **裁决点**：研究判断层「看曲线 → 决定是否开破茧 → 再跑」，对应 Streamlit 按钮 = `interrupt` 概念对照；agent 认知层无人裁决，否则干预掉涌现。
6. **成本模型**：本路线 `N×T×K` 中 `K=0`（纯 mock），实际 `llm_calls=0, usd=0`；用 mock 先行 + 压规模换取可控成本，真实后端若要保真则不愿牺牲逐轮理由留痕。

## 6 提交清单

| 项目 | 位置 | 状态 |
|---|---|---|
| 第 1 节参考实现与冒烟测试 | `coding/task1.py`、`task2.py`、`test_task2.py`、`warmup.py`、`mind_graph_simple.py` | 离线验证通过；真实 LLM 待 key |
| 第 2 节 play 案例与 MCP 工具 | `coding/play_*.py`、`zotero_mcp_tools.py`、`task2_mcp.py`、`test_task2_mcp.py` | 离线 play 通过；Zotero 待环境 |
| 第 3 节 Subagents | `hypothesis-gen-multiagent/` | 归档；待 langchain + key + Zotero |
| 实验文档与设计文档 | `lab-docs/`（6 份） | 已归档 |
| 仿真设计 + 实现 + 工件 | `simu-design/ai-writing-polarization/` | A+B 完成并验收 |
| 本记录与导航 | `EXPERIMENT-LOG.md`、`README.md` | 已完成 |
