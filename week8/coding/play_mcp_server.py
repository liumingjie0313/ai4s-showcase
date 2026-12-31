"""Week 08 第 2 节 play 案例（服务端）：一个玩具 MCP 服务器。

不依赖 Zotero、不调 LLM——只暴露两个玩具工具，把 MCP 的「发现工具 → 调用工具」跑通。
它不是拿来直接 python 运行的（直接跑会停在 stdio 等 JSON-RPC），而是由 MCP 客户端经 stdio 启动：
    play_mcp_client.py     —— 裸 mcp SDK 客户端（看协议）
    play_tool_graph.py     —— 装进 LangGraph 的一个节点
"""
from __future__ import annotations

import random

from fastmcp import FastMCP

mcp = FastMCP("play")


@mcp.tool
def roll_dice(sides: int = 6) -> str:
    """掷一次骰子，返回点数。

    Args:
        sides: 骰子面数，默认 6。
    """
    n = max(2, int(sides))
    return f"🎲 掷出 {random.randint(1, n)} 点（{n} 面骰）"


@mcp.tool
def draw_lot(options: str) -> str:
    """从一组选项里随机抽一支签。

    Args:
        options: 逗号分隔的选项字符串，例如 "写引言,查文献,跑实验"。
    """
    items = [x.strip() for x in options.replace("，", ",").split(",") if x.strip()]
    if not items:
        return "没有可抽的选项：请给逗号分隔的选项列表。"
    return f"🎯 抽中：{random.choice(items)}"


if __name__ == "__main__":
    mcp.run()  # 默认 stdio 传输
