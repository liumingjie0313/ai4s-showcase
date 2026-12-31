"""Week 08 第 2 节 play 案例（客户端）：用裸 mcp SDK 连接玩具 MCP 服务。

MCP 客户端三步曲（本文件就是最小示例）：
  1) StdioServerParameters 启动服务子进程（stdio 管道通信）
  2) initialize() 握手 → list_tools() 发现工具（名字 + 描述 + JSON Schema）
  3) call_tool(name, args) 调用 → 读取 CallToolResult.content 文本

运行（在 week08/ 目录下）：
    python coding/play_mcp_client.py
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

HERE = Path(__file__).resolve().parent


async def main() -> None:
    params = StdioServerParameters(
        command=sys.executable,
        args=[str(HERE / "play_mcp_server.py")],
        env={**os.environ, "PYTHONUTF8": "1"},
    )
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()

            # ① 发现工具：tools/list
            tools = (await session.list_tools()).tools
            print(f"发现 {len(tools)} 个工具：")
            for t in tools:
                desc = (t.description or "").strip().splitlines()[0] if t.description else ""
                print(f"- {t.name}: {desc}")
                print("  inputSchema:", json.dumps(t.input_schema, ensure_ascii=False))

            # ② 调用工具：tools/call
            res = await session.call_tool("roll_dice", {"sides": 6})
            print("\ncall roll_dice → is_error:", res.is_error)
            print("  result:", "\n".join(getattr(c, "text", "") for c in res.content))

            res = await session.call_tool("draw_lot", {"options": "写引言,查文献,跑实验"})
            print("\ncall draw_lot → is_error:", res.is_error)
            print("  result:", "\n".join(getattr(c, "text", "") for c in res.content))

            # ③ 传错参数：看错误怎样以 CallToolResult 返回，而不是把客户端弄崩
            res = await session.call_tool("roll_dice", {"sides": "不是数字"})
            print("\ncall roll_dice 传错参数 → is_error:", res.is_error)
            print("  result:", "\n".join(getattr(c, "text", "") for c in res.content))


if __name__ == "__main__":
    asyncio.run(main())
