"""Week 08 第 2 节 play 案例（框架对照）：真实 LLM 决策 + ToolNode 执行工具。

图结构（ReAct 循环的最小框架版）：
    START → agent（LLM 决策：返回 tool_calls 或最终回答）
              ├─ 有 tool_calls → tools（ToolNode：执行 → 回填 ToolMessage）→ agent
              └─ 无 tool_calls → END

与 play_run_agent.py（§1.1 手写循环）对照：
- 手写版：自己 while、自己 json.loads、自己执行、自己 append role="tool" 消息；
- 本文件：决策仍由真实 LLM 做，但「执行 + 回填」交给 ToolNode，消息类型换成
  langchain-core 的 AIMessage / ToolMessage，状态是 MessagesState。
- 没装 langchain-openai：用裸 openai SDK 调模型，再用 langchain_core 的两个现成转换器
  convert_to_openai_tool（@tool schema → OpenAI tools）与
  convert_to_openai_messages（LangChain 消息 → OpenAI messages）接起来。
  ToolNode 省掉的是「执行 + 回填」样板代码；不省「何时停、最多几轮、要不要人审批」。

运行（在 week08/ 目录下；需要第 1 节的 .env / LLM_API_KEY）：
    python coding/play_toolnode.py
    python coding/play_toolnode.py --show-graph   # 额外打印 mermaid 图结构
"""
from __future__ import annotations

import json
import os
import random
import sys

from dotenv import load_dotenv
from langchain_core.messages import AIMessage, HumanMessage, convert_to_openai_messages
from langchain_core.tools import tool
from langchain_core.utils.function_calling import convert_to_openai_tool
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode
from openai import OpenAI

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

load_dotenv()

MAX_STEPS = 4  # 失控循环兜底：最多问 LLM 4 次（与 play_run_agent.py 同思路）


@tool
def roll_dice(sides: int = 6) -> str:
    """掷一次骰子，返回点数。sides 为骰子面数（默认 6）。"""
    n = max(2, int(sides))
    return f"🎲 掷出 {random.randint(1, n)} 点（{n} 面骰）"


# ToolNode 的执行清单：它按 AIMessage.tool_calls 的 name 在 [roll_dice] 里找同名工具
tools_node = ToolNode([roll_dice])

# 给 LLM 看的工具说明书：@tool schema → OpenAI tools 格式（不需要 langchain-openai）
OPENAI_TOOLS = [convert_to_openai_tool(roll_dice)]


class AgentState(MessagesState):
    llm_calls: int  # 已调用 LLM 几次（MAX_STEPS 兜底用）


def get_model():
    """返回 (client, model)——裸 openai SDK，配置全从环境变量读。"""
    client = OpenAI(
        base_url=os.getenv("LLM_BASE_URL", "https://api.deepseek.com"),
        api_key=os.getenv("LLM_API_KEY") or os.getenv("DEEPSEEK_API_KEY") or "not-needed",
    )
    return client, os.getenv("LLM_MODEL", "deepseek-flash")


def agent(state: AgentState) -> dict:
    """LLM 决策节点：调一次模型，把回复转成 AIMessage 存进 messages。"""
    if state.get("llm_calls", 0) >= MAX_STEPS:
        print(f"[agent] 已达最大步数 {MAX_STEPS}，停止（兜底）")
        return {"messages": [AIMessage(content=f"已达最大步数 {MAX_STEPS}，停止（兜底）。")]}

    client, model = get_model()
    step = state.get("llm_calls", 0) + 1
    resp = client.chat.completions.create(
        model=model,
        messages=[
            {
                "role": "system",
                "content": "你是一个会用工具的助手。需要掷骰子时必须调用工具，不要自己编点数。",
            },
            *convert_to_openai_messages(state["messages"]),
        ],
        tools=OPENAI_TOOLS,
        temperature=0.1,
    )
    msg = resp.choices[0].message
    # OpenAI 响应 → langchain-core AIMessage：arguments 是 JSON 字符串，转成 args dict
    ai = AIMessage(
        content=msg.content or "",
        tool_calls=[
            {
                "name": tc.function.name,
                "args": json.loads(tc.function.arguments or "{}"),
                "id": tc.id,
                "type": "tool_call",
            }
            for tc in (msg.tool_calls or [])
        ],
    )
    if ai.tool_calls:
        brief = ", ".join(f"{tc['name']}({tc['args']})" for tc in ai.tool_calls)
        print(f"[agent 第 {step} 次] LLM 决定调用：{brief}")
    else:
        print(f"[agent 第 {step} 次] LLM 给出最终回答：{ai.content}")
    return {"messages": [ai], "llm_calls": step}


def route_after_agent(state: AgentState) -> str:
    """条件边：有 tool_calls → tools；否则 → END。"""
    last = state["messages"][-1]
    nxt = "tools" if getattr(last, "tool_calls", None) else END
    print(f"route_after_agent → {nxt}")
    return nxt


g = StateGraph(AgentState)
g.add_node("agent", agent)
g.add_node("tools", tools_node)
g.add_edge(START, "agent")
g.add_conditional_edges("agent", route_after_agent)
g.add_edge("tools", "agent")
graph = g.compile()

if __name__ == "__main__":
    print("给 LLM 看的 OpenAI tools schema（由 @tool 自动生成再转换）：")
    print(json.dumps(OPENAI_TOOLS, ensure_ascii=False, indent=2)[:600])

    result = graph.invoke({
        "messages": [HumanMessage(content="请用工具帮我掷一次 20 面骰子，告诉我掷出了几点。")],
        "llm_calls": 0,
    })
    print("\n=== 跑完后的消息 ===")
    for m in result["messages"]:
        extra = f"（name={m.name}）" if getattr(m, "name", None) else ""
        if getattr(m, "tool_calls", None):
            extra += f"  tool_calls={m.tool_calls}"
        print(f"[{type(m).__name__}] {getattr(m, 'content', '')!r}{extra}")
    print("\n链路：LLM 返回 tool_calls → ToolNode 执行 roll_dice 并回填 ToolMessage → LLM 依据工具结果给出最终回答。")

    if "--show-graph" in sys.argv:
        print("\n--- 图结构（mermaid 源码） ---")
        print(graph.get_graph().draw_mermaid())
