# -*- coding: utf-8 -*-
# Week 08 任务一：生成节点流水线（先跑通流程）
# langgraph-intro-lab.md 第 1 节代码的参考实现；运行：在 week08/ 目录下 python coding/task1.py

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


# 1) 共享状态：全图的「白板」，所有节点都读写它
class ResearchState(TypedDict):
    research_goal: str    # 研究目标（入口，由用户给出）
    hypotheses: str       # 当前版本的假设（generate 节点产出）
    round: int            # 已完成的生成轮数


# 2) 节点 = 普通函数：读状态 → 调 LLM → 返回 dict 更新状态
def generate(state: ResearchState) -> dict:
    user = (
        f"研究目标：「{state['research_goal']}」\n"
        "请据此提出 2 条面向研究目标的研究假设。要求：每条都是"
        "明确变量间关系、直指研究问题的陈述句，用编号列出。"
    )
    hyp = _chat(
        "你是一位科研假设生成器，只提出面向研究目标的研究假设。", user, temperature=0.8
    )
    return {"hypotheses": hyp, "round": state.get("round", 0) + 1}


# 3) 组装图：START → generate → END
g = StateGraph(ResearchState)
g.add_node("generate", generate)
g.add_edge(START, "generate")
g.add_edge("generate", END)
graph = g.compile()

# 4) 调用：用 stream 边跑边收集每一步，先输出结果、再回放整个工作过程
INIT = {
    "research_goal": "课程论文写作中使用AI对学生成长的影响机理是什么",
    "hypotheses": "",
    "round": 0,
}

print("开始运行图…（1 次 LLM 调用，稍等几秒）", flush=True)
state = dict(INIT)   # 手动镜像图的合并规则（同名键覆盖），记录每个节点收到的状态
process_log = []
for step in graph.stream(INIT, stream_mode="updates"):
    for node, update in step.items():
        process_log.append((node, dict(state), update))   # 记下：收到什么、返回什么
        state.update(update)

result = state   # 保留与 invoke 版一致的命名——任务二的 test_task2.py 会断言模块级 result

# ① 输出最终结果
print(f"轮数: {state['round']}")
print(f"假设:\n{state['hypotheses']}")

# ② 再把整个工作过程打印一遍：ResearchState 逐字段展开，一行一个字段
FIELDS = ("research_goal", "hypotheses", "round")   # ResearchState 的全部字段

def _show(label: str, snapshot: dict) -> None:
    """逐字段打印快照：本步更新里没有的字段，标注（未更新）。"""
    print(f"  {label}:")
    for key in FIELDS:
        if key not in snapshot:
            print(f"    {key:<14}= （未更新）")
            continue
        text = "（空）" if snapshot[key] == "" else str(snapshot[key])
        text = text.replace("\n", "\n" + " " * 20)   # 多行文本的续行缩进对齐
        print(f"    {key:<14}= {text}")

print("\n===== 工作过程回放 =====")
for i, (node, received, update) in enumerate(process_log, 1):
    print(f"[第 {i} 步] 节点 {node}")
    _show("收到状态（完整）", received)
    _show("返回更新（增量）", update)