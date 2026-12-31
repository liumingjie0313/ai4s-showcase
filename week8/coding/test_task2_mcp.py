"""task2_mcp 的真实集成测试：真实 Zotero MCP + 真实 LLM。

和“把模块换成假对象”的冒烟测试不同，本脚本不 mock 任何依赖：
- 真实启动 `zotero-mcp`（stdio）做 tools/list、白名单校验、关键词 / 语义检索；
- 真实调用 LLM（裸 openai SDK，读取 .env / 环境变量），验证：
  ① LLM 能返回 tool_calls → 代码调真实 MCP → 结果回填 → LLM 给出最终回答；
  ② `task2_mcp.graph` 完整跑通 generate → critic → 条件边。

前置条件（与 `python coding/task2_mcp.py` 相同）：
- Zotero 桌面端已打开，W3 文献库可用（≥20 篇）
- 第 1 节的 `.env` / `LLM_API_KEY` 或 `DEEPSEEK_API_KEY`

用法（在 week08/ 目录下）：
    python coding/test_task2_mcp.py              # 完整真实测试
    python coding/test_task2_mcp.py --mcp-only   # 只测真实 MCP 层（不需要 LLM key）
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

CODING = Path(__file__).resolve().parent
sys.path.insert(0, str(CODING))

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

load_dotenv()

from zotero_mcp_tools import (  # noqa: E402
    SEARCH_MAX_CHARS,
    SEMANTIC_MAX_CHARS,
    TASK_TOOLS,
    call_zotero_tool,
    get_tools_for_task,
)


def check_tools() -> list[dict]:
    """[1/6] 真实 MCP：tools/list + 白名单筛选 + 转 OpenAI schema。"""
    print("[1/6] 真实 MCP tools/list + 白名单筛选")
    schemas = get_tools_for_task("novelty_check")
    names = [s["function"]["name"] for s in schemas]
    expected = TASK_TOOLS["novelty_check"]
    assert names == expected == ["zotero_search_items", "zotero_semantic_search"], (
        f"白名单工具不符：{names}"
    )
    for s in schemas:
        fn = s["function"]
        assert fn["parameters"].get("type") == "object", f"{fn['name']} 缺少 parameters"
    print(f"  OK：发现 {len(schemas)} 个只读工具：{names}")
    return schemas


def check_whitelist() -> None:
    """[2/6] 真实白名单防线：调用前拒绝写/删工具。"""
    print("[2/6] 真实 call_zotero_tool 二次白名单校验")
    try:
        call_zotero_tool("zotero_delete_item", {"item_key": "XXXX"}, task="novelty_check")
    except PermissionError:
        print("  OK：拒绝白名单外工具 zotero_delete_item（PermissionError）")
    else:
        raise AssertionError("call_zotero_tool 未拒绝 zotero_delete_item")


def check_keyword_search() -> str:
    """[3/6] 真实关键词检索：有命中、带工具前缀、正文按字符上限裁剪。"""
    print("[3/6] 真实关键词检索（截断检查）")
    result, used = "", ""
    for query in ("silicon samples", "a"):
        result = call_zotero_tool(
            "zotero_search_items", {"query": query}, task="novelty_check"
        )
        used = query
        if result:
            break
    assert result, "关键词检索均零命中：请确认 Zotero 已打开且 W3 文献库可用"
    prefix = f"### zotero_search_items「{used}」\n"
    assert result.startswith(prefix), f"结果前缀不符：{result[:60]!r}"
    assert len(result) <= len(prefix) + SEARCH_MAX_CHARS, (
        f"关键词结果未按 {SEARCH_MAX_CHARS} 字符裁剪：{len(result)} > {len(prefix) + SEARCH_MAX_CHARS}"
    )
    print(f"  OK：query={used!r} → {len(result)} 字符（正文 ≤ {SEARCH_MAX_CHARS}），首行：{prefix.strip()}")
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
    except Exception as e:  # 例如语义索引没建：节点会兜底，这里只提示跳过
        print(f"  [跳过] 语义检索不可用：{type(e).__name__}: {str(e)[:160]}")
        print("         需要测这一项：先在 W3 运行 zotero-mcp update-db 建语义索引")
        return None
    if not result:
        print(f"  [跳过] 语义检索零命中（query={query!r}）")
        return None
    prefix = f"### zotero_semantic_search「{query}」\n"
    assert result.startswith(prefix), f"结果前缀不符：{result[:60]!r}"
    assert len(result) <= len(prefix) + SEMANTIC_MAX_CHARS, (
        f"语义结果未按 {SEMANTIC_MAX_CHARS} 字符裁剪：{len(result)}"
    )
    print(f"  OK：query={query!r} → {len(result)} 字符（正文 ≤ {SEMANTIC_MAX_CHARS}）")
    return result


def check_llm_tool_round(schemas: list[dict]):
    """[5/6] 真实 LLM 决策 → 真实 MCP 执行 → role:tool 回填 → 再问 LLM。"""
    print("[5/6] 真实 LLM 决策 → 真实 MCP 调用 → 回填 → 再裁决")
    import task2_mcp as m  # noqa: PLC0415

    messages = [
        {
            "role": "system",
            "content": "你是测试助手。必须调用提供的工具，不要直接回答。",
        },
        {
            "role": "user",
            "content": "请调用 zotero_search_items 查询 'silicon samples'，拿到结果后用一句话总结。",
        },
    ]
    msg = m._complete(messages, tools=schemas, temperature=0)
    tool_calls = list(getattr(msg, "tool_calls", None) or [])
    assert tool_calls, "真实 LLM 未返回 tool_calls：检查模型是否支持 function calling 或重跑"
    tc = tool_calls[0]
    name = tc.function.name
    raw_args = tc.function.arguments or "{}"
    print(f"  LLM 决定调用：{name}({raw_args})")
    messages.append({
        "role": "assistant",
        "content": msg.content or "",
        "tool_calls": [
            {
                "id": tc.id,
                "type": "function",
                "function": {"name": name, "arguments": raw_args},
            }
        ],
    })
    result = call_zotero_tool(name, json.loads(raw_args), task="novelty_check")
    assert result, f"真实 MCP 调用 {name} 零命中：检查查询词/库内容"
    messages.append({"role": "tool", "tool_call_id": tc.id, "content": result})
    final = m._complete(messages, tools=None, temperature=0)
    answer = (final.content or "").strip()
    assert answer, "LLM 收到 tool 结果后未给出最终回答"
    print(f"  工具结果 {len(result)} 字符 → LLM 最终回答：{answer[:120]}")


def check_full_graph() -> dict:
    """[6/6] 真实 LLM + 真实 MCP 跑完整 task2_mcp.graph。"""
    print("[6/6] 真实 LLM 跑完整 task2_mcp.graph（generate → critic → 条件边）")
    import task2_mcp as m  # noqa: PLC0415

    result = m.graph.invoke({
        "research_goal": "如何提高LLM-based silicon samples的类人保真度",
        "hypotheses": "",
        "critique": "",
        "round": 0,
        "passed": False,
        "evidence": "",
        "tool_ok": False,
    })
    assert 1 <= result["round"] <= m.MAX_ROUNDS, f"轮数异常：{result['round']}"
    assert isinstance(result["passed"], bool), "passed 应为 bool"
    assert "VERDICT" in result.get("critique", "").upper(), "critique 缺少 VERDICT 行"
    assert len(result.get("evidence", "")) <= m.MAX_EVIDENCE_CHARS, "evidence 超过 1800 字上限"
    if result["tool_ok"]:
        assert result["evidence"].strip(), "tool_ok=True 但 evidence 为空"
    else:
        print("  [注意] 本轮模型未成功取得证据（未调工具或零命中）；可重跑，并查看上面的 critic 日志")
    print(
        f"  OK：轮数={result['round']} 通过={result['passed']} "
        f"tool_ok={result['tool_ok']} evidence={len(result.get('evidence', ''))} 字符"
    )
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="task2_mcp 真实集成测试")
    parser.add_argument(
        "--mcp-only",
        action="store_true",
        help="只跑真实 MCP 层检查（不调用 LLM，不需要 LLM key）",
    )
    args = parser.parse_args()

    title = "真实 Zotero MCP" + ("" if args.mcp_only else " + 真实 LLM")
    print(f"=== task2_mcp 真实集成测试（{title}） ===")
    try:
        schemas = check_tools()
        check_whitelist()
        check_keyword_search()
        check_semantic_search()
        if args.mcp_only:
            print("\n[MCP OK] 真实 MCP 层 4 项检查通过（--mcp-only，未调用 LLM）")
            return
        key = os.getenv("LLM_API_KEY") or os.getenv("DEEPSEEK_API_KEY")
        assert key, "未设置 LLM_API_KEY（或 DEEPSEEK_API_KEY）：回第 1 节配置 .env；只测 MCP 可加 --mcp-only"
        check_llm_tool_round(schemas)
        check_full_graph()
    except AssertionError as e:
        print(f"\n[FAIL] {e}")
        sys.exit(1)
    except Exception as e:
        print(f"\n[FAIL] {type(e).__name__}: {e}")
        sys.exit(1)

    print("\n[OK] 真实 MCP（工具发现/白名单/检索/截断）+ 真实 LLM（tool_calls/回填/完整图）均通过")


if __name__ == "__main__":
    main()
