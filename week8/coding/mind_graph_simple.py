"""Week 08 简化版「人的心智图」：perceive（感知）→ reflect（反思）→ decide（决策）。

对照 polarization-sim-case/src/mind/ 的完整设计（Mesa + LangGraph）：
- state.py  → 本文件的 MindState（只留心智必需字段，去掉事件/评论可见性/trace 等）
- nodes.py  → 本文件的 perceive / reflect / decide / hold（用模块级函数 + _chat，与 lab 一致）
- prompts.py → 本文件里 reflect / decide 的提示词与 JSON 解析兜底
- graph.py  → build_mind_graph()：START → perceive →（有邻居）reflect → decide → END
                                                 └（无邻居）hold ────────→ END
- Mesa 的 Agent.step() 每轮调一次 graph.invoke() → 本文件用 main() 的 for 循环代替 Mesa

教学落点：
1. 人的认知可以拆成三步节点：感知（读环境，纯代码统计）→ 反思（LLM 第一人称）→ 决策（LLM 出 JSON）；
2. 记忆跨轮持久：memory 在状态里滚动累积（本文件把记忆更新写在 decide 里）；
3. 条件边：没有邻居信息时直接 hold——「没听见别人说什么，就不硬想」；
4. 解析兜底：decide 输出非法 JSON 时保持原立场（呼应 ReAct 失败模式与兜底）。

运行（在 week08/ 目录下，需要 .env 里的 LLM_* 配置）：
    python coding/mind_graph_simple.py          # 交互模式：**你就是外界环境**——每轮输入邻居立场与评论
    python coding/mind_graph_simple.py --demo   # 演示模式：跑内置 3 轮剧本（课堂投影，不需输入）
"""
from __future__ import annotations

import json
import os
import re
import statistics
import sys
from typing import TypedDict

from dotenv import load_dotenv
from openai import OpenAI
from langgraph.graph import StateGraph, START, END

load_dotenv()

# Windows 控制台默认可能是 GBK；统一按 UTF-8 输出，中文不乱码
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

MAX_MEMORY = 8  # 记忆滚动上限（防止无限增长，与案例 memory[-10:] 同理但更小）

OPINION_SCALE = "立场量表 [-1, +1]：-1 强烈反对，0 中立，+1 强烈支持。"


def _chat(system: str, user: str, temperature: float = 0.7) -> str:
    """一次 LLM 调用：裸 openai SDK，配置全走环境变量（与 lab / 案例同一约定）。"""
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


# 1) 共享状态：一个人的「白板」
class MindState(TypedDict, total=False):
    # -- 输入（每轮由外部喂进来；可跨轮持久的字段由调用方保存）--
    persona: str             # 我是谁（中性人口学简介，不含立场）
    topic: str               # 讨论议题（大家在争什么）
    opinion: float           # 我当前的立场 [-1, +1]
    observation: list[float]  # 这轮听到的邻居立场
    seen_comments: list[str]  # 这轮刷到的他人评论
    memory: list[dict]       # 长期记忆 / 信念史（跨轮持久）
    round: int               # 当前轮次（记进记忆）

    # -- 认知过程（图内产生）--
    neighbor_mean: float     # perceive：邻居立场均值
    has_neighbors: bool      # perceive：有没有听到别人（条件边用）
    reflection: str          # reflect：反思文本
    new_opinion: float       # decide：新立场
    reason: str              # decide：理由（可审计、可被「访谈」）


# 2) 节点 = 普通函数：读状态 → 返回 dict 更新状态

def perceive(state: MindState) -> dict:
    """感知节点：纯代码，不调 LLM——把环境信息整理成「我看到了什么」。"""
    obs = [float(x) for x in (state.get("observation") or [])]
    mean = statistics.fmean(obs) if obs else 0.0
    return {"neighbor_mean": mean, "has_neighbors": bool(obs)}


def route_after_perceive(state: MindState) -> str:
    """条件边：听到别人了才反思；什么都没听到 → 保持原立场。"""
    return "reflect" if state.get("has_neighbors") else "hold"


def reflect(state: MindState) -> dict:
    """反思节点：LLM 第一人称——我怎么看这个局面？我动摇了吗？"""
    obs = [float(x) for x in (state.get("observation") or [])]
    obs_text = "、".join(f"{x:+.2f}" for x in obs) if obs else "（无邻居）"
    comments = [c for c in (state.get("seen_comments") or []) if str(c).strip()]
    comments_text = "\n".join(f"- 「{c}」" for c in comments) if comments else "（没刷到评论）"
    memory = state.get("memory") or []
    memory_text = (
        "；".join(
            f"第 {m.get('round', '?')} 轮我在 {float(m.get('opinion', 0.0)):+.2f}"
            for m in memory[-5:]
        )
        if memory
        else "（暂无记忆）"
    )

    user = (
        f"讨论议题：「{state['topic']}」\n"
        f"你的身份：{state['persona']}\n"
        f"你当前的立场：{float(state.get('opinion', 0.0)):+.2f}。{OPINION_SCALE}\n"
        f"本轮邻居的立场：[{obs_text}]\n"
        f"你刷到的评论：\n{comments_text}\n"
        f"你的记忆：{memory_text}\n\n"
        "请用第一人称反思：我怎么看邻居的立场和评论？它们有没有说服我？我动摇了吗？"
        "只输出你的心理活动（2-3 句），不要给出具体数值决定。"
    )
    text = _chat(
        "你在扮演一个具体的人参与公共议题讨论。请保持角色、用第一人称说话。",
        user,
        temperature=0.7,
    )
    return {"reflection": text}


_JSON_RE = re.compile(r"\{.*\}", re.S)


def parse_decision(text: str, fallback_opinion: float) -> dict:
    """稳健解析决策 JSON；失败 → 保持原立场（兜底，不抛异常）。"""
    try:
        m = _JSON_RE.search(text or "")
        if not m:
            raise ValueError("未找到 JSON")
        obj = json.loads(m.group(0))
        val = max(-1.0, min(1.0, float(obj["new_opinion"])))
        reason = str(obj.get("reason", "")).strip() or "（模型未给出理由）"
        return {"new_opinion": val, "reason": reason}
    except Exception:
        return {
            "new_opinion": fallback_opinion,
            "reason": (
                f"（决策解析失败，保持原立场 {fallback_opinion:+.2f}。"
                f"原始输出片段：{(text or '')[:80]}）"
            ),
        }


def decide(state: MindState) -> dict:
    """决策节点：LLM 输出严格 JSON {new_opinion, reason}，解析失败则保持原立场。"""
    opinion = float(state.get("opinion", 0.0))
    obs = [float(x) for x in (state.get("observation") or [])]
    obs_text = "、".join(f"{x:+.2f}" for x in obs) if obs else "（无邻居）"
    comments = [c for c in (state.get("seen_comments") or []) if str(c).strip()]
    comments_text = "\n".join(f"- 「{c}」" for c in comments) if comments else "（没刷到评论）"

    user = (
        f"讨论议题：「{state['topic']}」\n"
        f"你的身份：{state['persona']}\n"
        f"你当前的立场：{opinion:+.2f}。{OPINION_SCALE}\n"
        f"本轮邻居的立场：[{obs_text}]\n"
        f"你刷到的评论：\n{comments_text}\n"
        f"你刚才的反思：{state.get('reflection', '')}\n\n"
        "基于以上反思，给出你的新立场和公开理由。只输出一个严格合法的 JSON 对象：\n"
        '{"new_opinion": <float -1 到 1>, "reason": "<第一人称 1-2 句，'
        '表明你对议题的立场并简述理由>"}'
    )
    text = _chat(
        "你是仿真中的决策节点。必须只输出一个严格合法的 JSON 对象，不要输出任何其他文字。",
        user,
        temperature=0.3,
    )
    out = parse_decision(text, fallback_opinion=opinion)

    # 记忆滚动更新：记下本轮「原立场 → 新立场 → 理由」，跨轮累积
    memory = list(state.get("memory") or []) + [
        {
            "round": int(state.get("round", 0)),
            "opinion": opinion,
            "new": out["new_opinion"],
            "reason": out["reason"][:160],
        }
    ]
    return {
        "new_opinion": out["new_opinion"],
        "reason": out["reason"],
        "memory": memory[-MAX_MEMORY:],
    }


def hold(state: MindState) -> dict:
    """无邻居短路：没听到任何声音，不调 LLM，保持原立场并记一条记忆。"""
    opinion = float(state.get("opinion", 0.0))
    reason = f"这轮没有邻居可以交流，我保持原有立场 {opinion:+.2f}。"
    memory = list(state.get("memory") or []) + [
        {
            "round": int(state.get("round", 0)),
            "opinion": opinion,
            "new": opinion,
            "reason": reason,
        }
    ]
    return {
        "new_opinion": opinion,
        "reason": reason,
        "reflection": "（这轮没有听到邻居的声音，跳过反思）",
        "memory": memory[-MAX_MEMORY:],
    }


# 3) 组装图
def build_mind_graph():
    g = StateGraph(MindState)
    g.add_node("perceive", perceive)
    g.add_node("reflect", reflect)
    g.add_node("decide", decide)
    g.add_node("hold", hold)

    g.add_edge(START, "perceive")
    g.add_conditional_edges(
        "perceive",
        route_after_perceive,
        {"reflect": "reflect", "hold": "hold"},
    )
    g.add_edge("reflect", "decide")
    g.add_edge("decide", END)
    g.add_edge("hold", END)
    return g.compile()


# 4) 主程序：用 for 循环代替 Mesa——每轮把「邻居立场 + 评论」喂给图，保存跨轮立场与记忆
#
# 运行模式：
#   交互模式（默认）：**你就是「外界环境」**——每轮输入邻居的立场与评论，
#                     看这个人被你的话怎样改变（立场留空 = 本轮无邻居 → hold）
#   演示模式（--demo）：跑内置 3 轮剧本，不需要输入，适合课堂投影
DEMO_ROUNDS = [
    {
        "observation": [-0.7, -0.5, -0.6],
        "seen_comments": [
            "AI 写的东西没灵魂，课程论文还是得自己一字一句写。",
            "用 AI 可以查资料，整段让它写就变味了，答辩一问就露馅。",
        ],
    },
    {
        "observation": [-0.1, 0.5, 0.7],
        "seen_comments": [
            "我上周用 AI 帮我梳理论证结构，省了一半时间，关键结论还是自己把关。",
            "我觉得只要标注清楚哪里用了 AI，它就是很正常的工具。",
        ],
    },
    {
        "observation": [-0.4, 0.0, 0.6],
        "seen_comments": [
            "问题是用了 AI 之后，自己到底有没有真的理解？",
            "工具本身中立，关键看你能不能提出好问题、检验它的结果。",
        ],
    },
]


def _read(prompt: str) -> str | None:
    """input() 的兜底包装：EOF（管道读完 / Ctrl+Z）时返回 None，不让脚本崩。"""
    try:
        return input(prompt)
    except EOFError:
        return None


def _ask_observation() -> list[float]:
    """输入邻居立场（你扮演环境）：如 -0.7, -0.5, +0.6；直接回车 = 本轮无邻居。"""
    raw = _read("① 这轮听到的邻居立场 [-1,+1]（如 -0.7, -0.5, +0.6；回车=无邻居）：")
    if raw is None:
        return []
    raw = raw.strip()
    if not raw:
        return []
    nums = re.findall(r"[-+]?\d*\.?\d+", raw)
    return [max(-1.0, min(1.0, float(x))) for x in nums]


def _ask_comments() -> list[str]:
    """逐行输入邻居评论（你替他们说话）；空行结束。"""
    print("② 这轮刷到的评论（逐行输入，空行结束；只输入一行也行）：")
    comments = []
    while True:
        line = _read("   > ")
        if line is None:
            return comments
        line = line.strip()
        if not line:
            return comments
        comments.append(line)


def _run_round(graph, state, i, observation, seen_comments):
    """一轮：对照 Mesa——Agent.step() 里调一次 graph.invoke()；跨轮字段由外部保存。"""
    out = graph.invoke({
        "persona": state["persona"],
        "topic": state["topic"],
        "opinion": state["opinion"],
        "observation": observation,
        "seen_comments": seen_comments,
        "memory": state["memory"],
        "round": i,
    })
    state["opinion"] = out["new_opinion"]
    state["memory"] = out["memory"]

    print(f"--- 第 {i} 轮 ---")
    if observation:
        print(f"邻居立场：{observation}（均值 {out['neighbor_mean']:+.2f}）")
        for c in seen_comments:
            print(f"  · 「{c}」")
    print(f"反思：{out.get('reflection', '')}")
    print(f"决策：{out['new_opinion']:+.2f}")
    print(f"理由：{out['reason']}")
    print()


if __name__ == "__main__":
    graph = build_mind_graph()

    # 一个具体的人：财经高校研究生，此刻对「课程论文是否该尽量用 AI」略有支持
    state = {
        "persona": "我是一名财经高校的硕士研究生，平时用 AI 查资料、改代码，也担心被它替代思考。",
        "topic": "研究生在课程论文写作中应该尽可能多地使用AI工具辅助",
        "opinion": 0.3,
        "memory": [],
    }

    print(f"议题：{state['topic']}")
    print(f"身份：{state['persona']}")
    raw = _read(f"初始立场（回车 = 用默认 {state['opinion']:+.2f}）：")
    if raw and raw.strip():
        raw = raw.strip()
        try:
            state["opinion"] = max(-1.0, min(1.0, float(raw)))
        except ValueError:
            print(f"  （解析失败，仍用默认 {state['opinion']:+.2f}）")
    print(f"初始立场：{state['opinion']:+.2f}\n")

    if "--demo" in sys.argv:
        # 演示模式：内置剧本，课堂投影用
        print("[演示模式] 内置 3 轮邻居剧本，逐轮运行…\n")
        for i, r in enumerate(DEMO_ROUNDS, start=1):
            _run_round(graph, state, i, r["observation"], r["seen_comments"])
    else:
        # 交互模式：你就是环境——每轮你决定邻居说什么
        print("【交互模式】每一轮由你输入邻居的立场与评论，agent 据此感知、反思、决策。")
        print("提示：立场输入留空 = 本轮无邻居（会走 hold 分支，不调 LLM）。\n")
        i = 0
        while True:
            i += 1
            observation = _ask_observation()
            comments = _ask_comments()
            _run_round(graph, state, i, observation, comments)
            again = _read("回车继续下一轮（再输入环境），输入 q 结束：")
            if again is None or again.strip().lower() == "q":
                break

    print(f"最终立场：{state['opinion']:+.2f}")
    print(f"记忆条数：{len(state['memory'])}")
    print("\n=== 记忆轨迹（可被「访谈」） ===")
    for m in state["memory"]:
        print(f"第 {m['round']} 轮：{m['opinion']:+.2f} → {m['new']:+.2f}｜{m['reason']}")
