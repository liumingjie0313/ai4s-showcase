"""task2_multiagent 的真实集成测试：真实 Zotero MCP + 真实 LLM（Subagents 模式）。

不 mock 任何依赖：
- 真实启动 `zotero-mcp`（stdio）做 tools/list、白名单校验、关键词 / 语义检索；
- 真实调用 LLM（LangChain ChatOpenAI，读取上级 week08/.env 或环境变量），验证：
  ① 子智能体 scout 能调用真实 Zotero MCP 工具，把证据写入工作区；
  ② 主智能体（research_lead）能按 Subagents 模式把 3 个子智能体当工具调用，
     跑完「生成假设 → 检索 → 审稿 → 必要时修订」并给出最终回答。

前置条件（与 `python task2_multiagent.py` 相同）：
- Zotero 桌面端已打开，W3 文献库可用（≥20 篇）
- 第 1 节的 `.env` / `LLM_API_KEY` 或 `DEEPSEEK_API_KEY`

用法（在 hypothesis-gen-multiagent/ 目录下）：
    python test_task2_multiagent.py              # 完整真实测试
    python test_task2_multiagent.py --mcp-only   # 只测真实 MCP 层（不需要 LLM key）
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

CODE_DIR = Path(__file__).resolve().parent
WEEK08 = CODE_DIR.parent
sys.path.insert(0, str(CODE_DIR))
sys.path.insert(0, str(WEEK08 / "coding"))  # zotero_mcp_tools.py 在 week08/coding/

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

load_dotenv(WEEK08 / ".env")

from zotero_mcp_tools import (  # noqa: E402
    SEARCH_MAX_CHARS,
    SEMANTIC_MAX_CHARS,
    TASK_TOOLS,
    call_zotero_tool,
)

import task2_multiagent as m  # noqa: E402


def check_tools() -> tuple[list, "m.Workspace"]:
    """[1/6] 真实 MCP：tools/list + 白名单筛选 → LangChain 工具。"""
    print("[1/6] 真实 MCP tools/list + 白名单筛选 → LangChain StructuredTool")
    ws = m.Workspace(research_goal=m.RESEARCH_GOAL)
    tools = m.build_scout_tools(ws)
    names = [t.name for t in tools]
    expected = TASK_TOOLS["novelty_check"]
    assert names == expected == ["zotero_search_items", "zotero_semantic_search"], (
        f"白名单工具不符：{names}"
    )
    for t in tools:
        assert t.description, f"{t.name} 缺少 description"
        assert t.args_schema, f"{t.name} 缺少参数 schema"
    print(f"  OK：build_scout_tools 生成 {len(tools)} 个 LangChain 只读工具：{names}")
    return tools, ws


def check_whitelist() -> None:
    """[2/6] 真实白名单防线：调用前拒绝写/删工具。"""
    print("[2/6] 真实 call_zotero_tool 二次白名单校验")
    try:
        call_zotero_tool("zotero_delete_item", {"item_key": "XXXX"}, task="novelty_check")
    except PermissionError:
        print("  OK：拒绝白名单外工具 zotero_delete_item（PermissionError）")
    else:
        raise AssertionError("call_zotero_tool 未拒绝 zotero_delete_item")


def check_keyword_search(tools: list, ws: "m.Workspace") -> str:
    """[3/6] 真实关键词检索：通过子智能体工具调用，有命中、裁剪、写入工作区。"""
    print("[3/6] 真实关键词检索（经文献子智能体工具，截断检查）")
    search_tool = next(t for t in tools if t.name == "zotero_search_items")
    query = "silicon samples"
    result = search_tool.invoke({"query": query})
    assert result, "关键词检索零命中：请确认 Zotero 已打开且 W3 文献库可用"
    prefix = f"### zotero_search_items「{query}」\n"
    assert result.startswith(prefix), f"结果前缀不符：{result[:80]!r}"
    assert len(result) <= len(prefix) + SEARCH_MAX_CHARS, (
        f"关键词结果未按 {SEARCH_MAX_CHARS} 字符裁剪：{len(result)} > {len(prefix) + SEARCH_MAX_CHARS}"
    )
    assert ws.tool_ok and ws.evidence, "scout 工具未写入工作区 evidence/tool_ok"
    print(
        f"  OK：query={query!r} → {len(result)} 字符（正文 ≤ {SEARCH_MAX_CHARS}），"
        "已写入工作区 evidence"
    )
    excerpt = next((ln for ln in result.splitlines() if ln.startswith("## ")), result[:100])
    print("  摘录：" + excerpt[:100])
    return result


def check_semantic_search() -> str | None:
    """[4/6] 真实语义检索（依赖 W3 已建语义索引）。"""
    print("[4/6] 真实语义检索（需 W3 已跑 zotero-mcp update-db）")
    query = "silicon samples coefficient distortion"
    try:
        result = call_zotero_tool(
            "zotero_semantic_search", {"query": query}, task="novelty_check"
        )
    except Exception as e:  # 例如语义索引没建：正常主流程里工具会兜底，这里提示跳过
        print(f"  [跳过] 语义检索不可用：{type(e).__name__}: {str(e)[:160]}")
        print("         需要测这一项：先在 W3 运行 zotero-mcp update-db 建语义索引")
        return None
    if not result:
        print(f"  [跳过] 语义检索零命中（query={query!r}）")
        return None
    prefix = f"### zotero_semantic_search「{query}」\n"
    assert result.startswith(prefix), f"结果前缀不符：{result[:80]!r}"
    assert len(result) <= len(prefix) + SEMANTIC_MAX_CHARS, (
        f"语义结果未按 {SEMANTIC_MAX_CHARS} 字符裁剪：{len(result)}"
    )
    print(f"  OK：query={query!r} → {len(result)} 字符（正文 ≤ {SEMANTIC_MAX_CHARS}）")
    return result


def check_scout_subagent_tool_loop() -> None:
    """[5/6] 真实 LLM 驱动文献子智能体：调用真实 MCP → 回填 → 给出检索小结。"""
    print("[5/6] 真实 LLM 驱动子智能体 literature_scout（真实 MCP 工具循环）")
    ws = m.Workspace(research_goal=m.RESEARCH_GOAL)
    tools = m.build_scout_tools(ws)
    assert tools, "真实 MCP 未返回工具：检查 Zotero 是否打开"
    scout = m.create_agent(
        model=m.make_model(0.2),
        tools=tools,
        system_prompt=m.SCOUT_SYSTEM,
        name="literature_scout",
    )
    result = scout.invoke(
        {
            "messages": [
                {
                    "role": "user",
                    "content": (
                        "请调用 zotero_search_items 查询 'silicon samples'，"
                        "拿到结果后用一句话总结检索情况。"
                    ),
                }
            ]
        },
        config={"recursion_limit": 20},
    )
    notes = m._last_text(result)
    assert ws.tool_calls_this_scout >= 1, "真实 LLM 没有调用任何 Zotero MCP 工具"
    assert ws.tool_ok and ws.evidence, "工具调用后工作区没有有效 evidence"
    assert notes, "scout 子智能体没有返回最终检索小结"
    print(f"  OK：工具调用 {ws.tool_calls_this_scout} 次，evidence={len(ws.evidence)} 字符")
    print(f"  检索小结：{notes[:160]}")


def check_full_team() -> None:
    """[6/6] 真实 LLM 跑完整 Subagents 主智能体（research_lead → 3 个子智能体）。"""
    print("[6/6] 真实 LLM 跑完整 Subagents 主智能体（research_lead + 3 个子智能体）")
    ws = m.Workspace(research_goal=m.RESEARCH_GOAL)
    main_agent = m.build_team(ws)
    result = main_agent.invoke(
        {
            "messages": [
                {
                    "role": "user",
                    "content": (
                        f"研究目标：「{ws.research_goal}」\n"
                        "请按 Subagents 工作流组织小队完成：生成假设 → 查找文献证据 → 审稿裁决，"
                        "必要时修订，最后给我一份最终报告。"
                    ),
                }
            ]
        },
        config={"recursion_limit": 80},
    )
    ws.final_answer = m._last_text(result)
    assert 1 <= ws.round <= m.MAX_ROUNDS, f"假设版本数异常：{ws.round}"
    assert isinstance(ws.passed, bool), "passed 应为 bool"
    assert "VERDICT" in ws.critique.upper(), "critique 缺少 VERDICT 行"
    assert len(ws.evidence) <= m.MAX_EVIDENCE_CHARS, "evidence 超过 1800 字上限"
    assert ws.calls["generate"] >= 1, "主智能体未调用 hypothesis_generator"
    assert ws.calls["critic"] >= 1, "主智能体未调用 hypothesis_critic"
    assert ws.delegations <= m.MAX_DELEGATIONS, "子智能体委派超过预算"
    assert ws.final_answer.strip(), "主智能体没有给出最终回答"
    if ws.tool_ok:
        assert ws.evidence.strip(), "tool_ok=True 但 evidence 为空"
    else:
        print("  [注意] 本次 scout 未成功取得证据（检索零命中）；可重跑并查看上面日志")
    print(
        f"  OK：假设版本数={ws.round} 通过={ws.passed} tool_ok={ws.tool_ok} "
        f"evidence={len(ws.evidence)} 字符 calls={ws.calls} 委派={ws.delegations}"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="task2_multiagent 真实集成测试")
    parser.add_argument(
        "--mcp-only",
        action="store_true",
        help="只跑真实 MCP 层检查（不调用 LLM，不需要 LLM key）",
    )
    args = parser.parse_args()

    title = "真实 Zotero MCP" + ("" if args.mcp_only else " + 真实 LLM")
    print(f"=== task2_multiagent 真实集成测试（{title}） ===")
    try:
        tools, ws = check_tools()
        check_whitelist()
        check_keyword_search(tools, ws)
        check_semantic_search()
        if args.mcp_only:
            print("\n[MCP OK] 真实 MCP 层 4 项检查通过（--mcp-only，未调用 LLM）")
            return
        key = os.getenv("LLM_API_KEY") or os.getenv("DEEPSEEK_API_KEY")
        assert key, (
            "未设置 LLM_API_KEY（或 DEEPSEEK_API_KEY）：回第 1 节配置 .env；"
            "只测 MCP 可加 --mcp-only"
        )
        check_scout_subagent_tool_loop()
        check_full_team()
    except AssertionError as e:
        print(f"\n[FAIL] {e}")
        sys.exit(1)
    except Exception as e:
        print(f"\n[FAIL] {type(e).__name__}: {e}")
        sys.exit(1)

    print(
        "\n[OK] 真实 MCP（工具发现/白名单/检索/截断）+ 真实 LLM（子智能体工具循环/"
        "Subagents 主智能体完整协作）均通过"
    )


if __name__ == "__main__":
    main()
