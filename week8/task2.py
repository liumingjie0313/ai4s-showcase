# -*- coding: utf-8 -*-
# Week 08 任务二：加批评节点与条件边（「生成 → 批评 → 修订」循环）
# langgraph-intro-lab.md 第 2 节 TODO 的参考实现；运行：在 week08/ 目录下 python coding/task2.py

import os
import sys
from typing import TypedDict

from dotenv import load_dotenv
from openai import OpenAI
from langgraph.graph import StateGraph, START, END

# Windows 控制台默认 GBK：统一按 UTF-8 输出，避免中文/特殊符号触发 UnicodeEncodeError
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

load_dotenv()

MAX_ROUNDS = 3


def _chat(system: str, user: str, temperature: float = 0.7) -> str:
    """一次 LLM 调用：裸 openai SDK，配置全走环境变量（与课程案例同一约定）。"""
    client = OpenAI(
        base_url=os.getenv("LLM_BASE_URL", "https://api.deepseek.com"),
        api_key=os.getenv("LLM_API_KEY") or os.getenv("DEEPSEEK_API_KEY") or "not-needed",
    )
    resp = client.chat.completions.create(
        model=os.getenv("LLM_MODEL", "deepseek-flash"),
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        temperature=temperature,
    )
    return resp.choices[0].message.content or ""


class ResearchState(TypedDict):
    research_goal: str
    hypotheses: str
    critique: str      # 批评意见
    round: int
    passed: bool       # 批评者是否判为通过


def generate(state: ResearchState) -> dict:
    rnd = state.get("round", 0) + 1
    print(f"[第 {rnd} 轮] generate：调用 LLM 提假设…", flush=True)
    if state.get("round", 0) == 0:
        user = (   # 第一轮：依目标提假设
            f"研究目标：「{state['research_goal']}」\n"
            "请据此提出 2 条面向研究目标的研究假设。要求：每条都是"
            "明确变量间关系、直指研究问题的陈述句，用编号列出。"
        )
    else:
        user = (   # 后续轮次：把上一轮假设与批评意见一并交给 LLM，要求逐条回应批评
            f"研究目标：「{state['research_goal']}」\n"
            f"上一轮假设：\n{state.get('hypotheses', '')}\n"
            f"批评意见：\n{state.get('critique', '')}\n"
            "请逐条回应批评，给出修订后的 2 条假设（仍面向研究目标、编号列出）。"
        )
    hyp = _chat(
        "你是一位科研假设生成器，只提出面向研究目标的研究假设。", user, temperature=0.8
    )
    return {"hypotheses": hyp, "round": state.get("round", 0) + 1}


def critic(state: ResearchState) -> dict:
    print("critic：调用 LLM 审阅假设…", flush=True)
    user = (
        f"研究目标：「{state['research_goal']}」\n"
        f"待审假设：\n{state['hypotheses']}\n"
        "请从三个标准审阅：① 目标一致性（是否紧扣研究目标）② 可行性（能否用数据/实验检验）"
        "③ 新颖性（是否只是常识）。"
        "输出格式：第一行只能是 VERDICT: PASS 或 VERDICT: REVISE；"
        "随后逐条给出具体、可操作的批评（若 PASS 则简述满足理由）。"
    )
    text = _chat("你是一位严格但公正的方法学批评者。", user, temperature=0.2)
    return {"critique": text, "passed": "VERDICT: PASS" in text}


def route_after_critic(state: ResearchState) -> str:
    # 返回值必须与 add_node 注册的节点名一字不差（END 是 LangGraph 的常量）
    nxt = END if (state.get("passed") or state.get("round", 0) >= MAX_ROUNDS) else "generate"
    print(f"route_after_critic: passed={state.get('passed')} round={state.get('round', 0)} → {nxt}", flush=True)
    return nxt


g = StateGraph(ResearchState)
g.add_node("generate", generate)
g.add_node("critic", critic)
g.add_edge(START, "generate")
g.add_edge("generate", "critic")
g.add_conditional_edges("critic", route_after_critic)
graph = g.compile()

print("开始运行图…（真实 LLM 调用，最多 6 次，每次几秒，请耐心等待）", flush=True)
result = graph.invoke({
    "research_goal": "课程论文写作中使用AI对学生成长的影响机理是什么",
    "hypotheses": "",
    "critique": "",
    "round": 0,
    "passed": False,
})
print(f"轮数: {result['round']}")
print(f"通过: {result['passed']}")
print(f"假设:\n{result['hypotheses']}")
print(f"批评:\n{result['critique']}")