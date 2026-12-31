"""Week 08 第 2 节 play 案例（前置）：手写工具调用循环 run_agent（约 40 行）。

为什么要先看这个：
    工具调用不是框架魔法。最小完整循环只有三段——
        Reasoning（LLM 决策：返回 tool_calls）
        → Acting（普通代码按名字找到函数并执行）
        → Observing（结果作为 role="tool" 的消息回填，再问 LLM）
    直到 LLM 不再调工具（最终回答），或到达 max_steps 兜底。

一个工具 = ① 普通 Python 函数 + ② 给 LLM 看的 JSON Schema（OpenAI function-calling 约定）。
本文件的 schema 是手写的；后面你会看到它还能由 @tool 自动生成（coding/play_toolnode.py）
或由 MCP server 的 tools/list 动态给出（coding/play_mcp_client.py）。

运行（在 week08/ 目录下；需要第 1 节的 .env / LLM_API_KEY）：
    python coding/play_run_agent.py
"""
from __future__ import annotations

import json
import os
import random
import sys

from dotenv import load_dotenv
from openai import OpenAI

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

load_dotenv()

MAX_STEPS = 4     # 失控循环兜底：LLM 最多来回决策 4 步


# ① 工具函数：普通 Python 函数
def roll_dice(sides: int = 6) -> str:
    """掷一次骰子，返回点数。"""
    n = max(2, int(sides))
    return f"🎲 掷出 {random.randint(1, n)} 点（{n} 面骰）"


# ② 工具 schema：给 LLM 看的说明书（OpenAI function-calling 约定）
DICE_TOOL = {
    "schema": {
        "type": "function",
        "function": {
            "name": "roll_dice",
            "description": "掷一次骰子并返回点数。用户要求掷骰子、生成随机点数时调用。",
            "parameters": {
                "type": "object",
                "properties": {
                    "sides": {"type": "integer", "description": "骰子面数，默认 6"},
                },
            },
        },
    },
    "func": roll_dice,    # schema 给 LLM 看；func 由代码真正执行
}


def get_model():
    """返回 (client, model)——裸 openai SDK，配置全从环境变量读。"""
    client = OpenAI(
        base_url=os.getenv("LLM_BASE_URL", "https://api.deepseek.com"),
        api_key=os.getenv("LLM_API_KEY") or os.getenv("DEEPSEEK_API_KEY") or "not-needed",
    )
    return client, os.getenv("LLM_MODEL", "deepseek-flash")


def run_agent(user_input: str, tools: list[dict], max_steps: int = MAX_STEPS) -> str:
    """手写 ReAct 循环：LLM 决策 → 执行工具 → 结果回填 → 直到最终回答。

    tools: [{"schema": {...OpenAI function-calling schema...}, "func": 可调用对象}, ...]
    """
    client, model = get_model()
    messages = [
        {"role": "system", "content": "你是一个会用工具的助手。需要时调用工具，别凭空编造结果。"},
        {"role": "user", "content": user_input},
    ]
    schemas = [t["schema"] for t in tools]
    by_name = {t["schema"]["function"]["name"]: t["func"] for t in tools}

    for step in range(1, max_steps + 1):
        # Reasoning：LLM 决策（返回 tool_calls 或最终回答）
        resp = client.chat.completions.create(
            model=model, messages=messages, tools=schemas, temperature=0.1
        )
        msg = resp.choices[0].message
        if not msg.tool_calls:                       # 不再调工具 → 最终回答
            print(f"[第 {step} 步] 最终回答：{msg.content}")
            return msg.content or ""

        # 把带 tool_calls 的 assistant 消息记入历史
        messages.append({
            "role": "assistant",
            "content": msg.content or "",
            "tool_calls": [
                {"id": tc.id, "type": "function",
                 "function": {"name": tc.function.name, "arguments": tc.function.arguments}}
                for tc in msg.tool_calls
            ],
        })

        # Acting + Observing：逐个执行工具，结果作为 tool 消息回填
        for tc in msg.tool_calls:
            name = tc.function.name
            args = json.loads(tc.function.arguments or "{}")
            print(f"[第 {step} 步] 决策调用：{name}({args})")
            try:
                result = str(by_name[name](**args))
            except Exception as e:                   # 工具报错也回给 LLM，让它决定下一步
                result = f"工具执行失败: {e}"
            print(f"[第 {step} 步] 观察结果：{result}")
            messages.append({"role": "tool", "tool_call_id": tc.id, "content": result})

    return f"已达最大步数 {max_steps}，停止（失控循环兜底）。"


if __name__ == "__main__":
    print(run_agent("请掷 3 次 6 面骰子，告诉我三次点数之和。", [DICE_TOOL]))
