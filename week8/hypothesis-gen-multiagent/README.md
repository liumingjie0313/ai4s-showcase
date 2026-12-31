# hypothesis-gen-multiagent

Week 08 多智能体进阶实验的代码目录，对应文档：`../langgraph-multiagent-lab.md`。

## 文件

- `task2_multiagent.py`：主线案例——Subagents 模式：主智能体 `research_lead` 通过 3 个子智能体工具（`hypothesis_generator` / `literature_scout` / `hypothesis_critic`）协调完成假设生成、文献检索与审稿裁决，全程无人工干预
- `test_task2_multiagent.py`：可选真实集成测试（真实 Zotero MCP + 真实 LLM）

## 输出怎么读

`task2_multiagent.py` 的日志把散落的工作流收拢成一条**委派时间线**：

- 运行中：每次委派打印 `▶ 步骤 NN｜research_lead → …` 横幅（步骤号即工作顺序），横幅下是该子智能体的提示词与产出全文；`└─` 是步骤内部的子动作（如 scout 调用 Zotero MCP）
- 运行结束：`_print_final` 先打印「委派时间线」总表——一张表看懂整支小队的工作顺序，再打印工作区最终状态

## 运行

在仓库根激活 `.venv` 后，进入本目录：

```powershell
cd ai4s/weeks/week08/hypothesis-gen-multiagent
python task2_multiagent.py
```

可选验收：

```powershell
python test_task2_multiagent.py              # 真实 MCP + 真实 LLM
python test_task2_multiagent.py --mcp-only   # 只测真实 MCP（不需要 LLM key）
```

依赖上一级的 `../coding/zotero_mcp_tools.py` 与 `../.env`。Zotero 桌面端必须打开：MCP 不可用时程序直接报错退出，不会伪造空证据继续跑。
