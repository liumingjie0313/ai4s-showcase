"""Week 08 第 2 节 play 案例（图）：把 play MCP 工具装进一张最小 StateGraph。

图结构：
    START → roll（节点里调 MCP 工具 roll_dice）→ draw（节点里调 draw_lot）→ verdict（纯代码）→ END

教学点：
- LangGraph 的「工具」不需要框架级特殊对象：节点 = 普通函数，函数里可以调任何东西（这里是一次 MCP 调用）；
- MCP 客户端只是节点里的一个普通函数调用（asyncio.run 包一层）；
- 状态（TypedDict）显式记录工具返回值，下一个节点消费它。

运行（在 week08/ 目录下）：
    python coding/play_tool_graph.py
"""
from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

HERE = Path(__file__).resolve().parent


async def _call_play_tool(tool: str, args: dict) -> str:
    """连一次玩具 MCP 服务，调一个工具，返回文本结果。"""
    params = StdioServerParameters(
        command=sys.executable,
        args=[str(HERE / "play_mcp_server.py")],
        env={**os.environ, "PYTHONUTF8": "1"},
    )
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            res = await session.call_tool(tool, args)
            return "\n".join(getattr(c, "text", "") for c in res.content)


def mcp_call(tool: str, args: dict) -> str:
    """同步门面：给 StateGraph 的同步节点用。"""
    return asyncio.run(_call_play_tool(tool, args))


class PlayState(TypedDict, total=False):
    question: str   # 入口：想决定的事
    options: str    # 入口：候选选项（逗号分隔）
    dice: str       # roll 节点产出（MCP roll_dice 文本）
    lot: str        # draw 节点产出（MCP draw_lot 文本）
    verdict: str    # verdict 节点产出（纯代码拼接）


# 工具节点 1：调用玩具 MCP 工具 roll_dice
def roll(state: PlayState) -> dict:
    out = mcp_call("roll_dice", {"sides": 6})
    print(f"[roll]  MCP roll_dice → {out}")
    return {"dice": out}


# 工具节点 2：调用玩具 MCP 工具 draw_lot
def draw(state: PlayState) -> dict:
    out = mcp_call("draw_lot", {"options": state.get("options", "写引言,查文献,跑实验")})
    print(f"[draw]  MCP draw_lot  → {out}")
    return {"lot": out}


# 纯代码节点：把两个工具的产出拼成结论（不调 LLM、不调工具）
def verdict(state: PlayState) -> dict:
    text = (
        f"问题：{state.get('question', '（未提供）')}\n"
        f"骰子说：{state.get('dice', '')}\n"
        f"抽签说：{state.get('lot', '')}"
    )
    return {"verdict": text}


def build_graph():
    g = StateGraph(PlayState)
    g.add_node("roll", roll)
    g.add_node("draw", draw)
    g.add_node("verdict", verdict)
    g.add_edge(START, "roll")
    g.add_edge("roll", "draw")
    g.add_edge("draw", "verdict")
    g.add_edge("verdict", END)
    return g.compile()


if __name__ == "__main__":
    graph = build_graph()
    result = graph.invoke({
        "question": "今晚先写引言还是先查文献？",
        "options": "先写引言,先查文献,先跑实验,先睡一觉",
    })
    print("\n=== 最终状态 ===")
    print(result["verdict"])
    print("\n（对照：把 roll_dice 换成 zotero_search_items，图的形状要改吗？——不用，只改工具名和参数。）")
