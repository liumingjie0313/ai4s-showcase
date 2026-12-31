# 我的仿真系统设计：课程论文 AI 使用态度极化与跨群破茧

> 参照 `week8/lab-docs/design-polarization-sim.md`（简称「设计文档」）与 `week8/lab-docs/langgraph-sim-app-lab.md` §4 模板；实现路线 **A + B**（Mesa 规则世界 + Streamlit 配置台，零 LLM、零成本）。

## 1 研究问题

- **基座层**：在同伴影响网络里，同阵营邻居占比更高的结构（回音室）是否会提高对「研究生在课程论文写作中应该尽可能多地使用 AI 工具辅助」这一议题的态度极化？
- **干预层**：在第 2 轮注入跨阵营桥边（破茧 / echo_break）能否缓解极化？代价是什么（跨群暴露率上升是否带来立场波动）？
- **理论依据**：群体极化与回音室（Sunstein 2017；Cinelli et al. 2021）、接触假说（Allport 1954）；结构决定信息流，信息流决定态度演化（设计文档 §3.2、§14 两场景演示）。

## 2 agent 定义

- 数量 `N = 12`；persona = 中性人口学壳（姓名、年级、学科，仅用于展示与访谈，**不注入立场与说话风格**，设计文档 §3.1）。
- 认知：路线 A 采用 mock 确定性规则（「回音激化 + 接触软化」，对应设计文档 §2.3 三类经典互动规则与 §14 两场景演示）；不接真实 LLM，因此不存在 `N×T×K` 调用成本。

## 3 网络与初始状态

- 拓扑：`small_world`（Watts–Strogatz `k=4, p=0.3`，跨群接触结构）或 `community`（`groups=2, k_intra=3, bridges=1`，分群回音室结构）；节点位置由 `spring_layout(seed=seed)` **只算一次**，回放时固定。
- camp（阵营）派生：`community` → 社区归属；其余 → 节点索引奇偶（与设计文档 §3.2 同一套公式）。
- 初始立场：`bimodal`，12 人奇偶交替赋 ±`center`（默认 `center=0.7`），即极化指数约 0.70。

## 4 互动规则

每轮按 `model.agents.shuffle_do("step")` 随机顺序激活（Mesa 3.x AgentSet）：

1. 读取当前邻居立场与阵营；计算同阵营邻居占比 `same_ratio`。
2. **回音激化**：若 `same_ratio >= 0.8`（异见占比 ≤ 0.2），朝原有立场方向移动 `ECHO_STEP = 0.03`（wording-radical shift）。
3. **接触软化**：若 `same_ratio < 0.8`（听到足够异见），向邻居均值靠拢 `CONTACT_RATE = 0.15`（接触假说「好条件」下的软版本）。
4. 立场裁剪到 `[-1, +1]`；每轮记录 `agent_id / round / opinion / rule / same_ratio` 供逐轮留痕与访谈。

- 评论流通：**关**（路线 A/B 最小实现，观点影响中介为邻居立场数字，不引入评论文本）。
- 发言权：**关**（所有 agent 均参与态度更新，不做度数加权）。

## 5 干预与 A/B

- 干预：`echo_break`（破茧）——在指定轮次（默认第 2 轮）向网络添加 `n_bridges` 条（默认 2 条）跨阵营桥边，直接改变 `cross_cutting_ratio` 与信息流通道。
- A/B：同配置、同 seed，仅翻转 `echo_break.enabled`，分别跑基线 A 与干预 B，对比逐轮极化曲线与跨群暴露率。
- 预期差异：基线（回音室）极化指数单调上升（0.700→0.789）；干预后跨群暴露率阶跃上升（0.077→0.200），极化转而回落（0.700→0.643）。结构自变量先变，结果指标后变。

## 6 指标

- 结果指标：`polarization`（立场总体标准差 `pstdev`）、`n_clusters`（排序后相邻差 > `GAP=0.5` 的断口数 + 1）、`extremist_fraction`（`|立场| > 0.5` 比例）、`mean_neighbor_diff`（边上立场绝对差均值）。
- **结构自变量**：`cross_cutting_ratio`（连接异阵营端的边占比）——结构决定信息流（设计文档 §3.3）。
- 每轮在 `model.step()` 末尾采集进 DataCollector 与 `run.json`。

## 7 可复现与留痕

- seed 策略：全局单一 `seed`（默认 42）同时驱动 networkx 拓扑、Mesa `super().__init__(rng=seed)`、激活顺序与干预桥边抽样；同配置 + 同 seed 结果完全一致。
- 落盘：`runs/run.json` 含 `config` / `seed` / `rounds[].metrics` / `rounds[].opinions` / `rounds[].edges` / `trace`（逐 agent 规则痕迹）/ `cost`（`llm_calls=0, tokens=0, usd=0.0`）/ `ab`（基线与干预对照）。

## 8 实现路线与计划

- 路线 = **A + B**：`src/sim.py`（网络、指标、Mesa 世界与运行器）+ `app.py`（Streamlit 侧栏配置 → 运行 → 曲线/网络/留痕）。
- 目录：`DESIGN.md`、`src/`、`app.py`、`runs/`、`README.md`。
- 里程碑：① A 跑通同 seed A/B 并落盘 `run.json`；② B 跑通「改参数 → 运行 → 出图」闭环。

## 9 裁决点（HITL）

- 人在「运行 → 看极化曲线 → 决定是否开启破茧干预 → 再运行」的按钮循环处判断，对应设计文档 §4.6 / §10.3 的**研究判断层**（Streamlit 按钮 = LangGraph `interrupt` 的概念对照）；agent 认知层无人裁决，否则干预掉要观察的涌现。

## 10 已知风险

- 规则是引擎：回音激化/对比固守为确定性规则，结论只说明「在该规则下结构的作用」，不等于实证舆论证据（silicon sampling 效度边界，设计文档 §14）。
- `GAP=0.5` 是启发式断口阈值：`center ≤ 0.5` 时两簇尾巴可能相交导致簇数被判 1，「簇数 1」不等于「无极化」，需与 `polarization` 配对读。
- `bridges=0` 时 `community` 网络不连通，跨群暴露率为 0，信息完全隔离。
- Streamlit 重跑模型：结果必须存 `st.session_state`，否则下一次交互即丢失。
