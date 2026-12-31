# -*- coding: utf-8 -*-
# Week 08 第 2 节进阶案例：critic 按需调用 Zotero MCP 核查文献证据
# 实验文档：langgraph-tool-mcp-lab.md 第 3 节；运行：在 week08/ 目录下 python coding/task2_mcp.py
#
# 与 coding/task2.py 的图结构完全一样（START → generate → critic → 条件边），
# 区别是 critic 节点内部多了一个按需调工具的小循环：
#   发现只读工具 schema → LLM 决定是否/调哪个/参数 → 调 MCP → 结果回填 → 再让 LLM 裁决。
# 只给 critic 暴露任务白名单里的 2 个只读工具（关键词 + 语义）；MCP 不可用/零命中时
# 降级为只做方法学判断，不引用文献。

import json
import os
import sys
from typing import TypedDict

from dotenv import load_dotenv
from openai import OpenAI
from langgraph.graph import StateGraph, START, END

from zotero_mcp_tools import call_zotero_tool, get_tools_for_task

# Windows 控制台默认 GBK：统一按 UTF-8 输出，避免中文/特殊符号触发 UnicodeEncodeError
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

load_dotenv()

MAX_ROUNDS = 3         # generate → critic 大循环上限
MAX_TOOL_ROUNDS = 2    # critic 内部按需检索的轮数上限（用尽后强制裁决）
MAX_EVIDENCE_CHARS = 1800
LINE = "=" * 72


def _section(title: str) -> None:
    print(f"\n{LINE}\n{title}\n{LINE}", flush=True)


def _print_block(label: str, text: str) -> None:
    print(f"\n[{label}]\n{text}", flush=True)


def _complete(
    messages: list[dict],
    tools: list[dict] | None = None,
    temperature: float = 0.7,
):
    """一次 LLM 调用：裸 openai SDK，返回完整 message（含 tool_calls）。"""
    client = OpenAI(
        base_url=os.getenv("LLM_BASE_URL", "https://api.deepseek.com"),
        api_key=os.getenv("LLM_API_KEY") or os.getenv("DEEPSEEK_API_KEY") or "not-needed",
    )
    kwargs = {
        "model": os.getenv("LLM_MODEL", "deepseek-flash"),
        "messages": messages,
        "temperature": temperature,
    }
    if tools:
        kwargs["tools"] = tools
    return client.chat.completions.create(**kwargs).choices[0].message


def _chat(system: str, user: str, temperature: float = 0.7) -> str:
    msg = _complete(
        [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        temperature=temperature,
    )
    return msg.content or ""


class ResearchState(TypedDict, total=False):
    research_goal: str
    hypotheses: str
    critique: str
    round: int
    passed: bool
    # —— 第 2 节新增：critic 自主检索收集到的证据与工具状态 ——
    evidence: str      # critic 检索到的证据（已裁剪，最多 1800 字符）
    tool_ok: bool      # 是否成功拿到过至少一条非空证据


def generate(state: ResearchState) -> dict:
    rnd = state.get("round", 0) + 1
    _section(f"[第 {rnd} 轮] ① generate：调用 LLM 生成/修订假设")
    system = "你是一位科研假设生成器，只提出面向研究目标的研究假设。"
    if state.get("round", 0) == 0:
        user = (
            f"研究目标：「{state['research_goal']}」\n"
            "请据此提出 2 条面向研究目标的研究假设。要求：每条都是"
            "明确变量间关系、直指研究问题的陈述句，用编号列出。"
        )
    else:
        user = (
            f"研究目标：「{state['research_goal']}」\n"
            f"上一轮假设：\n{state.get('hypotheses', '')}\n"
            f"批评意见：\n{state.get('critique', '')}\n"
            "请逐条回应批评，给出修订后的 2 条假设（仍面向研究目标、编号列出）。"
        )
    if state.get("round", 0) > 0:
        _print_block("generate · 上一轮假设（待改进）", state.get("hypotheses", ""))
        _print_block("generate · 上一轮批评/反馈", state.get("critique", ""))
    _print_block("generate · system 提示词", system)
    _print_block("generate · user 输入", user)
    hyp = _chat(system, user, temperature=0.8)
    label = "generate · 改进后的假设" if state.get("round", 0) > 0 else "generate · 首次生成的假设"
    _print_block(label, hyp)
    return {"hypotheses": hyp, "round": state.get("round", 0) + 1}


def critic(state: ResearchState) -> dict:
    """LLM 审阅者节点：按需调用只读 Zotero MCP 工具（工具白名单仅 2 个）。"""
    rnd = state.get("round", "?")
    _section(f"[第 {rnd} 轮] ② critic：调用 LLM 审阅（按需调用 Zotero MCP 工具）")

    tool_schemas = None
    try:
        tool_schemas = get_tools_for_task("novelty_check")
        print(
            f"[critic] 发现 {len(tool_schemas)} 个只读工具（任务白名单：novelty_check）：",
            flush=True,
        )
        for s in tool_schemas:
            fn = s["function"]
            params = fn.get("parameters", {}).get("properties", {})
            required = fn.get("parameters", {}).get("required", [])
            desc = (fn.get("description") or "").replace("\n", " ")
            if len(desc) > 160:
                desc = desc[:160] + "…"
            print(f"  - {fn['name']}：{desc}", flush=True)
            print(
                f"    参数：{', '.join(params) or '（无）'}；"
                f"必填：{', '.join(required) or '（无）'}",
                flush=True,
            )
    except Exception as e:  # Zotero 没开 / zotero-mcp 找不到 / 连接异常
        print(f"[critic] [兜底] Zotero MCP 不可用：{type(e).__name__}: {e}", flush=True)

    base = (
        f"研究目标：「{state['research_goal']}」\n"
        f"待审假设：\n{state['hypotheses']}\n\n"
    )
    task = (
        "请审阅以上假设：① 目标一致性（是否紧扣研究目标）② 可行性（能否用数据/实验检验）"
        "③ 新颖性（是否只是已有文献的复述）。\n"
        "输出格式：第一行只能是 VERDICT: PASS 或 VERDICT: REVISE；"
        "随后逐条给出具体、可操作的批评（若 PASS 则简述满足理由）。"
    )

    if tool_schemas:
        tool_guide = (
            "【按需调用只读 Zotero MCP 工具（提问者自己的文献库，数量很少、可能不全）】\n"
            "- 判断 ③ 新颖性前，先调用 zotero_search_items：query 用 1–3 个短的英文关键词"
            "（多词收窄）；必要时传 qmode=\"everything\" 同时匹配标题/作者/年份/摘要。\n"
            "- 若关键词零命中，或想找语义相关文献，再调用 zotero_semantic_search"
            "（query 用简短英文主题描述）。\n"
            "- 最多检索 2 轮；不需要核查新颖性时可以不调用工具。\n"
            "- 引用库内最接近的文献时必须用完整标题；无直接相关文献只写"
            "「个人库内未见直接对应」，不得断言「无人研究」。\n"
            "- 工具不可用、报错或零命中时：只做方法学判断（①目标一致性、②可行性），"
            "不要引用任何具体文献。"
        )
        system = (
            "你是一位严格但公正的方法学批评者，可以按需调用只读 Zotero MCP 工具"
            "核查证据，不编造文献。"
        )
        user = base + tool_guide + "\n\n" + task
    else:
        system = "你是一位严格但公正的方法学批评者，只依据给定材料判断，不编造文献。"
        user = (
            base
            + "【本次 Zotero MCP 不可用】\n"
            + "只做方法学判断（① 目标一致性、② 可行性），不要评价 ③ 新颖性，"
            + "也不要引用任何具体文献。\n\n"
            + task
        )

    _print_block("critic · system 提示词", system)
    _print_block("critic · user 输入（含待审假设与工具使用规则）", user)

    messages: list[dict] = [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]
    evidence_chunks: list[str] = []
    tool_ok = False
    final_text = ""

    for step in range(1, MAX_TOOL_ROUNDS + 2):
        force_final = (not tool_schemas) or (step > MAX_TOOL_ROUNDS)
        if step > MAX_TOOL_ROUNDS:
            limit_msg = (
                "检索轮数已用尽：请立即停止调用工具，只基于已有材料给出最终裁决"
                "（首行 VERDICT: PASS 或 VERDICT: REVISE）。"
            )
            messages.append({"role": "user", "content": limit_msg})
            _print_block("critic · 轮数用尽追加指令", limit_msg)
        tools_desc = "无（强制裁决）" if force_final else f"{len(tool_schemas)} 个只读工具"
        print(
            f"\n[critic] 工具循环 第 {step} 步：调用 LLM（tools={tools_desc}）",
            flush=True,
        )
        msg = _complete(
            messages,
            tools=None if force_final else tool_schemas,
            temperature=0.2,
        )
        tool_calls = list(getattr(msg, "tool_calls", None) or [])
        reasoning = getattr(msg, "reasoning_content", None)
        if reasoning and str(reasoning).strip():
            _print_block(f"critic · 第 {step} 步 LLM 思考（reasoning）", str(reasoning))
        if (msg.content or "").strip() and tool_calls and not force_final:
            _print_block(
                f"critic · 第 {step} 步 LLM 反馈文本（随 tool_calls 返回）",
                msg.content or "",
            )
        if force_final or not tool_calls:
            final_text = msg.content or ""
            break

        # 把带 tool_calls 的 assistant 消息记入历史（OpenAI 期望的格式）
        messages.append({
            "role": "assistant",
            "content": msg.content or "",
            "tool_calls": [
                {
                    "id": tc.id,
                    "type": "function",
                    "function": {
                        "name": tc.function.name,
                        "arguments": tc.function.arguments or "{}",
                    },
                }
                for tc in tool_calls
            ],
        })
        for tc in tool_calls:
            name = tc.function.name
            raw_args = tc.function.arguments or "{}"
            print(f"[critic] LLM 决定调用工具：{name}", flush=True)
            print(f"[critic] 工具参数 arguments：{raw_args}", flush=True)
            try:
                args = json.loads(raw_args)
                if not isinstance(args, dict):
                    raise ValueError("工具参数必须是 JSON object")
                result = call_zotero_tool(name, args, task="novelty_check")
            except Exception as e:
                print(
                    f"[critic] [兜底] Zotero MCP 调用失败：{type(e).__name__}: {e}",
                    flush=True,
                )
                content = (
                    f"工具调用失败：{type(e).__name__}: {e}。"
                    "不要引用任何具体文献；若无法核查，只做方法学判断。"
                )
                print(
                    f"[critic] 已回填错误消息（role:\"tool\", tool_call_id={tc.id}）",
                    flush=True,
                )
            else:
                if result.strip():
                    tool_ok = True
                    evidence_chunks.append(result)
                    print(
                        f"[critic] MCP 返回证据（{len(result)} 字符，已裁剪）：",
                        flush=True,
                    )
                    print(result, flush=True)
                    content = result
                    print(
                        f"[critic] 已回填 role:\"tool\"（tool_call_id={tc.id}）",
                        flush=True,
                    )
                else:
                    print("[critic] [兜底] 零命中：本轮无证据", flush=True)
                    content = "（零命中：文献库中未检索到匹配条目）"
                    print(
                        f"[critic] 已回填零命中提示（role:\"tool\", tool_call_id={tc.id}）",
                        flush=True,
                    )
            messages.append({"role": "tool", "tool_call_id": tc.id, "content": content})
            print(
                f"[critic] 工具反馈已回填 messages（当前 {len(messages)} 条），"
                "交由下一轮 LLM 思考裁决",
                flush=True,
            )

    if not final_text.strip():
        final_text = "VERDICT: REVISE\n未能在限定步数内得到模型裁决（兜底）。"
    evidence = "\n\n".join(evidence_chunks)[:MAX_EVIDENCE_CHARS]
    passed = "VERDICT: PASS" in final_text
    print(
        f"\n[critic] 裁决完成（tool_ok={tool_ok}，成功证据 {len(evidence_chunks)} 条，"
        f"evidence 共 {len(evidence)} 字符）",
        flush=True,
    )
    _print_block("critic · 最终裁决全文", final_text)
    print(
        f"[critic] 解析裁决：{'VERDICT: PASS' if passed else 'VERDICT: REVISE'} "
        f"→ passed={passed}",
        flush=True,
    )
    return {
        "critique": final_text,
        "passed": passed,
        "evidence": evidence,
        "tool_ok": tool_ok,
    }


def route_after_critic(state: ResearchState) -> str:
    # 返回值必须与 add_node 注册的节点名一字不差（END 是 LangGraph 的常量）
    nxt = END if (state.get("passed") or state.get("round", 0) >= MAX_ROUNDS) else "generate"
    print(
        f"[route] route_after_critic: passed={state.get('passed')} "
        f"round={state.get('round', 0)} → {nxt}",
        flush=True,
    )
    return nxt


g = StateGraph(ResearchState)
g.add_node("generate", generate)
g.add_node("critic", critic)
g.add_edge(START, "generate")
g.add_edge("generate", "critic")
g.add_conditional_edges("critic", route_after_critic)
graph = g.compile()

def main() -> None:
    _section("task2_mcp：critic 按需调用只读 Zotero MCP 工具")
    print(
        "开始运行图…（每轮 generate 1 次 LLM + critic 按需调 MCP 并裁决；最多 3 轮，请耐心等待）",
        flush=True,
    )
    result = graph.invoke({
        "research_goal": "如何提高LLM-based silicon samples的类人保真度",
        "hypotheses": "",
        "critique": "",
        "round": 0,
        "passed": False,
        "evidence": "",
        "tool_ok": False,
    })
    _section("运行结束 · 最终状态")
    print(f"轮数: {result['round']}")
    print(f"通过: {result['passed']}")
    print(f"证据检索成功: {result['tool_ok']}")
    print(
        f"\n[最终状态 · 检索证据]（共 {len(result.get('evidence', ''))} 字符）\n"
        f"{result.get('evidence') or '（无）'}"
    )
    print(f"\n[最终状态 · 假设]\n{result['hypotheses']}")
    print(f"\n[最终状态 · 批评]\n{result['critique']}")


if __name__ == "__main__":
    main()
