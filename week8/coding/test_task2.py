"""任务二零成本冒烟测试：验证你新建并补全的 `week08/task2.py` 的路由逻辑、循环上限与裁决解析。

不联网、不烧 token：在 import 被测模块**之前**把 `openai` 换成假客户端，
模块级 `graph.invoke(...)` 就会走假 LLM，于是可以断言「循环到底跑了几轮、何时停」。
被测对象是你按 langgraph-intro-lab.md 第 2 节新建的 `week08/task2.py`——
不是 `coding/task2.py` 参考实现（那是做完后对照核对用的）。

用法（在 week08/ 目录下）：
    python coding/test_task2.py              # 跑全部场景
    python coding/test_task2.py --show-graph # 额外打印图结构（mermaid 源码）

四个场景：
    1. 批评者永远 PASS   → 1 轮收工（2 次调用），passed=True
    2. 批评者永远 REVISE → 跑满 MAX_ROUNDS 才停（2×MAX_ROUNDS 次调用），passed=False
    3. 裁决写成小写 verdict: pass → 匹配不上，表现与 REVISE 相同（隐蔽坑演示）
    4. 路由函数纯逻辑单测 → 直接调 route_after_critic，不经图

学生补全 TODO 后先跑这个脚本，就能在不动真实 API 的前提下确认：
路由返回值与节点名一致、条件边真的会回修、上限兜底真的生效、裁决解析没写错。
"""
from __future__ import annotations

import contextlib
import io
import sys
import types
from pathlib import Path

CODING = Path(__file__).resolve().parent   # coding/（参考实现在这里）
WEEK08 = CODING.parent                     # week08/（你新建的 task2.py 在这里）
# 冒烟测试的对象是学生新建的 week08/task2.py，而非 coding/ 参考实现：
if not (WEEK08 / "task2.py").exists():
    sys.exit("[错误] 未找到 week08/task2.py——请先按 langgraph-intro-lab.md 第 2 节新建并补全 TODO，再运行本测试")
sys.path.insert(0, str(WEEK08))

# Windows 控制台默认 GBK：统一按 UTF-8 输出，中文/符号不乱码
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")


def _load_with_fake_llm(verdict: str):
    """用假 openai 客户端加载 task2，返回 (模块, 调用计数, 模块自身的输出)。

    verdict: "PASS" / "REVISE" / "lower"（小写裁决，用来演示解析坑）
    """
    calls = {"n": 0}

    def _resp(content: str):
        return types.SimpleNamespace(
            choices=[types.SimpleNamespace(message=types.SimpleNamespace(content=content))]
        )

    class _Completions:
        def create(self, *, model, messages, temperature=None, **kw):
            calls["n"] += 1
            system = messages[0]["content"]
            if "批评者" in system:
                if verdict == "PASS":
                    return _resp("VERDICT: PASS\n两条假设紧扣目标、可检验、非平凡。")
                if verdict == "lower":
                    return _resp("verdict: pass\n（小写，故意让 in 匹配失败）")
                return _resp("VERDICT: REVISE\n1. 太常识化；2. 关键变量未操作化。")
            return _resp("1. 假设一：X 正向影响 Y。\n2. 假设二：Z 调节 W。")

    class _FakeOpenAI:
        def __init__(self, **kw):
            self.chat = types.SimpleNamespace(completions=_Completions())

    fake = types.ModuleType("openai")
    fake.OpenAI = _FakeOpenAI
    sys.modules["openai"] = fake                      # ← 关键：必须在 import 之前
    sys.modules.pop("task2", None)                    # 让每个场景各自重新执行一遍

    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):             # 收掉模块自身的打印，便于断言
        import task2 as m                            # noqa: PLC0415

    return m, calls, buf.getvalue()


def scenario_ends_early() -> None:
    """场景 1：批评者判 PASS → 条件边应立刻走 END。"""
    m, calls, _ = _load_with_fake_llm("PASS")
    print(f"[PASS]    round={m.result['round']}  passed={m.result['passed']}  调用次数={calls['n']}")
    assert m.result["round"] == 1, "PASS 应 1 轮收工"
    assert m.result["passed"] is True
    assert calls["n"] == 2, "1 轮 = generate + critic 各一次"


def scenario_hits_cap() -> None:
    """场景 2：批评者永远 REVISE → 必须靠 MAX_ROUNDS 兜底停下。"""
    m, calls, _ = _load_with_fake_llm("REVISE")
    print(f"[REVISE]  round={m.result['round']}  passed={m.result['passed']}  调用次数={calls['n']}")
    assert {"generate", "critic"} <= set(m.graph.nodes), "节点名不对：检查 add_node 注册名"
    assert m.result["round"] == m.MAX_ROUNDS, f"应跑满 MAX_ROUNDS={m.MAX_ROUNDS} 才停"
    assert m.result["passed"] is False, "REVISE 场景下 passed 应为 False"
    assert calls["n"] == 2 * m.MAX_ROUNDS, "每轮应有 generate + critic 各一次调用"


def scenario_lowercase_verdict() -> None:
    """场景 3：裁决写成小写 → `"VERDICT: PASS" in text` 匹配不上。

    这不是 bug 演示，而是**真实最常见的坑**：LLM 输出格式稍有一点变化，
    passed 就永远 False，图看起来「能跑」但循环停不下来，只能等 MAX_ROUNDS。
    """
    m, calls, _ = _load_with_fake_llm("lower")
    print(f"[小写]    round={m.result['round']}  passed={m.result['passed']}  调用次数={calls['n']}"
          "   ← 匹配失败，退化为跑满上限")
    assert m.result["passed"] is False, "小写裁决不应被误判为 PASS"
    assert m.result["round"] == m.MAX_ROUNDS
    assert calls["n"] == 2 * m.MAX_ROUNDS


def scenario_route_unit() -> None:
    """场景 4：路由函数的纯逻辑单测（不经图，直接喂状态）。"""
    from langgraph.graph import END

    m, _, _ = _load_with_fake_llm("REVISE")
    route = m.route_after_critic
    cases = [
        ({"passed": True, "round": 1}, END, "通过 → 收工"),
        ({"passed": False, "round": 2}, "generate", "未通过且未用尽 → 回修"),
        ({"passed": False, "round": m.MAX_ROUNDS}, END, "未通过但轮次用尽 → 兜底收工"),
        ({"passed": True, "round": m.MAX_ROUNDS + 5}, END, "两个条件同时满足 → 收工"),
    ]
    for state, expected, why in cases:
        got = route(state)
        print(f"[route]   {why}: 期望 {expected!r}，实际 {got!r}")
        assert got == expected, f"{why}：期望 {expected!r}，实际 {got!r}"


def main() -> None:
    scenario_ends_early()
    scenario_hits_cap()
    scenario_lowercase_verdict()
    scenario_route_unit()
    print("\n[OK] 图接线 / 条件边路由 / MAX_ROUNDS 兜底 / 裁决解析 均符合预期")
    print("     下一步：跑 python task2.py（真实 LLM，2-6 次调用）")

    if "--show-graph" in sys.argv:
        m, _, _ = _load_with_fake_llm("REVISE")
        print("\n--- 图结构（mermaid 源码，可贴进 mermaid.live 渲染） ---")
        print(m.graph.get_graph().draw_mermaid())
        print("注意：任务二的条件边没传 path_map，所以静态图里看不到 critic → generate 的回修边。")
        print("      加上 g.add_conditional_edges('critic', route_after_critic,")
        print("          {'generate': 'generate', END: END}) 后，回修边才会出现在静态图里。")


if __name__ == "__main__":
    main()
