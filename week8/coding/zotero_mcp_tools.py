"""Week 08 第 2 节：把 zotero-mcp 的只读工具包成 critic 可按需调用的同步函数。

MCP 客户端标准四步（与 play_mcp_client.py 相同，只是 server 换成 zotero-mcp）：
    StdioServerParameters 启动子进程 → ClientSession.initialize()
    → tools/list 筛选白名单工具 → tools/call 调工具

本文件给 critic 工具循环提供两个能力：
- get_tools_for_task("novelty_check")：tools/list → 只保留任务白名单里的只读工具
  （zotero_search_items + zotero_semantic_search）→ 转成 OpenAI tools schema；
- call_zotero_tool(name, args)：调用前再次校验白名单 → tools/call → 裁剪结果文本。

为什么可用 `zotero-mcp` 这个可执行文件而不是写死 Python 路径？
    W3 的 opencode.jsonc 里也是 `"command": ["zotero-mcp"]`——同一份 server，
    分别由 OpenCode（W3 的 MCP host）和本脚本（另一个 MCP host）启动。

给学生用的注意点：
- 只把只读白名单工具交出去；写/删类工具（zotero_add_item / zotero_delete_item 等）
  既不会出现在 schema 里，调用前也会被代码拒绝；
- Zotero 桌面端必须开着（ZOTERO_LOCAL=true 走本地 API）；
- 检索结果是 markdown 文本，必须裁剪后再进消息 / state / prompt；
- 出错不吞：异常向上抛，由调用方（critic 节点）决定兜底。
"""
from __future__ import annotations

import asyncio
import json
import os
import shutil
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

# 仓库根目录的 .venv（本文件在 ai4s/weeks/week08/coding/ 下）
_VENV_EXE = Path(__file__).resolve().parents[4] / ".venv" / "Scripts" / "zotero-mcp.exe"

# 按任务限定可暴露给 LLM 的只读工具（41 个里只挑这两个）
TASK_TOOLS: dict[str, list[str]] = {
    "novelty_check": ["zotero_search_items", "zotero_semantic_search"],
}
SEARCH_MAX_CHARS = 600        # 关键词检索结果每词裁剪长度
SEMANTIC_MAX_CHARS = 1200     # 语义检索返回很长，多裁一些
EVIDENCE_MAX_CHARS = 1800     # task2_mcp 里用于保存的证据总长度上限


def _zotero_cmd() -> str:
    """找 zotero-mcp 可执行文件：环境变量 > PATH > 仓库根 .venv。"""
    cmd = os.getenv("ZOTERO_MCP_CMD") or shutil.which("zotero-mcp")
    if not cmd and _VENV_EXE.exists():
        cmd = str(_VENV_EXE)
    if not cmd:
        raise FileNotFoundError(
            "找不到 zotero-mcp：请先激活仓库根 .venv，或设置环境变量 ZOTERO_MCP_CMD"
        )
    return cmd


def _stdio_params() -> StdioServerParameters:
    return StdioServerParameters(
        command=_zotero_cmd(),
        args=[],
        env={**os.environ, "PYTHONUTF8": "1", "ZOTERO_LOCAL": "true"},
    )


def _allowed_names(task: str) -> list[str]:
    names = TASK_TOOLS.get(task)
    if not names:
        raise ValueError(f"未知任务 {task!r}：没有对应的工具白名单（可选：{sorted(TASK_TOOLS)}）")
    return list(names)


async def _list_schemas(names: list[str]) -> list[dict]:
    """tools/list → 按白名单保留工具 → 转成 OpenAI tools 格式。"""
    async with stdio_client(_stdio_params()) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            all_tools = (await session.list_tools()).tools
            by_name = {t.name: t for t in all_tools}
            selected = [by_name[n] for n in names if n in by_name]
            if not selected:
                raise RuntimeError(f"zotero-mcp 未提供任务允许的工具：{names}")
            return [
                {
                    "type": "function",
                    "function": {
                        "name": t.name,
                        "description": (t.description or "").strip(),
                        "parameters": t.input_schema,
                    },
                }
                for t in selected
            ]


def get_tools_for_task(task: str = "novelty_check") -> list[dict]:
    """同步门面：发现并筛选任务可用的只读工具，返回 OpenAI tools schema 列表。

    MCP 不可用 / 找不到白名单工具时向上抛异常，由 critic 节点决定兜底。
    """
    names = _allowed_names(task)
    return asyncio.run(_list_schemas(names))


async def _call_tool_async(name: str, arguments: dict) -> str:
    async with stdio_client(_stdio_params()) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            res = await session.call_tool(name, arguments)
            text = "\n".join(getattr(c, "text", "") for c in res.content).strip()
            if res.is_error:
                raise RuntimeError(text or f"MCP 工具 {name} 返回 is_error=True")
            return text


def call_zotero_tool(name: str, arguments: dict | None = None, task: str = "novelty_check") -> str:
    """同步门面：二次白名单校验 → tools/call → 裁剪结果文本。

    返回空串表示零命中；MCP 错误/工具错误向上抛异常，由调用方转换兜底提示。
    """
    allowed = _allowed_names(task)
    if name not in allowed:
        raise PermissionError(f"工具 {name!r} 不在任务 {task!r} 的来源白名单内：{allowed}")
    args = arguments or {}
    if not isinstance(args, dict):
        raise ValueError("工具参数必须是 dict")
    text = asyncio.run(_call_tool_async(name, args))
    if not text:
        return ""
    limit = SEMANTIC_MAX_CHARS if name == "zotero_semantic_search" else SEARCH_MAX_CHARS
    text = text[:limit]
    query = args.get("query", "")
    return f"### {name}「{query}」\n{text}"


# —— 以下保留给旧固定检索节点 / CLI 自检（主案例 critic 直接用上面两个函数） ——

async def _search_many(terms: list[str], per_term_chars: int = SEARCH_MAX_CHARS) -> str:
    """一个 MCP 会话里连续查多个词（避免每个词都重启一次服务进程）。"""
    chunks: list[str] = []
    async with stdio_client(_stdio_params()) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            # 先确认工具在（tools/list）——server 版本不同，工具名可能变化
            tools = {t.name for t in (await session.list_tools()).tools}
            if "zotero_search_items" not in tools:
                raise RuntimeError("zotero-mcp 未提供 zotero_search_items 工具")

            for term in terms[:3]:  # 最多 3 个词，控制调用次数
                res = await session.call_tool("zotero_search_items", {"query": term})
                if res.is_error:
                    continue
                text = "\n".join(getattr(c, "text", "") for c in res.content).strip()
                if text:
                    chunks.append(f"### 检索词「{term}」\n{text[:per_term_chars]}")
    return "\n\n".join(chunks)


def search_evidence(terms: list[str]) -> str:
    """同步门面：固定检索词时的关键词检索（旧版节点 / CLI 自检用）。

    返回裁剪后的证据文本（最多 1800 字符）；MCP/连接错误向上抛。
    """
    terms = [t.strip() for t in (terms or []) if t and t.strip()]
    if not terms:
        return ""
    return asyncio.run(_search_many(terms))[:EVIDENCE_MAX_CHARS]


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    argv = sys.argv[1:]
    if argv and argv[0] == "--tools":
        schemas = get_tools_for_task("novelty_check")
        print("任务 novelty_check 允许的只读工具：", [s["function"]["name"] for s in schemas])
        print(json.dumps(schemas, ensure_ascii=False, indent=2)[:1500])
    else:
        query_terms = argv or ["silicon samples"]
        print(f"检索词：{query_terms}")
        print(search_evidence(query_terms) or "（零命中）")
