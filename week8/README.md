# W8 成果归档：LangGraph 智能体 · 工具与 MCP · 多智能体 · 社会仿真

> 运行记录、卡点与反思题见 [`EXPERIMENT-LOG.md`](./EXPERIMENT-LOG.md)。

## 目录

```
week8/
├── coding/                       # 第 1、2 节参考实现（13 个 .py，含 warmup/play/task2_mcp）
├── hypothesis-gen-multiagent/    # 第 3 节 Subagents 主案例与集成测试
├── lab-docs/                     # 6 份实验与设计文档副本
├── simu-design/ai-writing-polarization/  # 仿真主作业：DESIGN.md + src/sim.py + app.py + runs/run.json
├── task2.py                      # 第 1 节任务二最终版（供 test_task2.py 冒烟测试）
└── EXPERIMENT-LOG.md             # 实验记录与反思题
```

## 一键复现（项目根 `.venv/bin/python`）

```bash
cd week8
PY=../.venv/bin/python
$PY coding/warmup.py
$PY coding/test_task2.py
$PY coding/play_mcp_client.py
$PY coding/play_tool_graph.py
cd simu-design/ai-writing-polarization
$PY src/sim.py                    # 同 seed A/B 对照，重写 runs/run.json
../.venv/bin/streamlit run app.py # 路线 B 配置台
```

## 依赖与边界

- 离线可跑依赖已装入项目根 `.venv`：`langgraph` / `mcp` / `fastmcp` / `mesa<4` / `networkx` / `plotly` / `streamlit` / `pyyaml` / `openai` / `python-dotenv`。
- 真实 LLM 与 Zotero MCP 环节需另配 `LLM_API_KEY`、Zotero 桌面端与 `zotero-mcp`；多智能体案例另需 `langchain` / `langchain-openai`。本次未执行，详见实验记录。
