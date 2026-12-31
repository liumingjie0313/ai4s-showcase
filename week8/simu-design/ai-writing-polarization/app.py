"""课程论文 AI 使用态度极化仿真 · Streamlit 配置台（路线 B）。

运行：
    streamlit run app.py
"""
from __future__ import annotations

import copy
import sys
from pathlib import Path

import plotly.graph_objects as go
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))
from sim import DEFAULT_CFG, build_network, run_ab, run_simulation  # noqa: E402

st.set_page_config(page_title="态度极化仿真 · AI 课程论文写作", layout="wide")

# ---------- 侧栏：配置台 ----------
st.sidebar.header("⚙️ 仿真配置")
n = st.sidebar.slider("agent 数", 6, 30, int(DEFAULT_CFG["n"]))
rounds = st.sidebar.slider("轮数", 2, 15, int(DEFAULT_CFG["rounds"]))
seed = st.sidebar.number_input("随机种子", 0, 9999, int(DEFAULT_CFG["seed"]))
topology = st.sidebar.selectbox("网络拓扑", ["community", "small_world", "random", "scale_free"],
                                index=0)
center = st.sidebar.slider("初始立场强度 center", 0.4, 0.9, 0.7, 0.05)
echo_break = st.sidebar.toggle("开启破茧干预（echo_break）", value=True)
break_round = st.sidebar.number_input("干预轮次", 1, max(1, rounds), 2)
run = st.sidebar.button("▶️ 运行仿真（同 seed A/B 对比）", type="primary")

cfg = copy.deepcopy(DEFAULT_CFG)
cfg.update({"n": n, "rounds": rounds, "seed": int(seed), "topology": topology})
cfg["opinions"]["center"] = center
cfg["interventions"]["echo_break"]["enabled"] = echo_break
cfg["interventions"]["echo_break"]["round"] = int(break_round)

if run:
    st.session_state["ab"] = run_ab(cfg)
    st.session_state["cfg"] = cfg

# ---------- 主区 ----------
st.title("态度极化仿真：课程论文 AI 使用争议")
st.caption("Mesa 规则世界（回音激化 + 接触软化）· 同 seed 基线 A vs 破茧干预 B · 零 LLM 成本")

if "ab" not in st.session_state:
    st.info("在侧栏点「▶️ 运行仿真」开始。")
    st.stop()

ab = st.session_state["ab"]
a, b = ab["baseline"], ab["intervention"]
cfg_used = st.session_state["cfg"]
tab_curve, tab_net, tab_trace, tab_cfg = st.tabs(["📈 极化曲线", "🕸️ 网络回放", "🧾 逐轮留痕", "⚙️ 配置与说明"])

with tab_curve:
    for label, key in [("极化指数（立场标准差）", "polarization"), ("跨群暴露率（结构自变量）", "cross_cutting_ratio")]:
        fig = go.Figure()
        for name, run_data, color in [("基线 A（无干预）", a, "#d62728"), ("干预 B（破茧）", b, "#1f77b4")]:
            fig.add_trace(go.Scatter(
                x=[r["round"] for r in run_data["rounds"]],
                y=[r["metrics"][key] for r in run_data["rounds"]],
                mode="lines+markers", name=name, line=dict(color=color, width=2),
            ))
        fig.add_vline(x=cfg_used["interventions"]["echo_break"]["round"], line_dash="dash",
                      annotation_text="破茧干预", annotation_position="top right")
        fig.update_layout(title=label, height=360, xaxis_title="轮次", yaxis_title=label,
                          legend=dict(orientation="h", y=1.12))
        st.plotly_chart(fig, width="stretch")

    st.subheader("A/B 差异摘要")
    st.dataframe({
        "指标": ["末轮极化指数", "末轮簇数", "末轮跨群暴露率", "末轮极端者比例"],
        "基线 A": [
            a["rounds"][-1]["metrics"]["polarization"],
            a["rounds"][-1]["metrics"]["n_clusters"],
            a["rounds"][-1]["metrics"]["cross_cutting_ratio"],
            a["rounds"][-1]["metrics"]["extremist_fraction"],
        ],
        "干预 B": [
            b["rounds"][-1]["metrics"]["polarization"],
            b["rounds"][-1]["metrics"]["n_clusters"],
            b["rounds"][-1]["metrics"]["cross_cutting_ratio"],
            b["rounds"][-1]["metrics"]["extremist_fraction"],
        ],
    }, width="stretch", hide_index=True)

with tab_net:
    r_round = st.slider("拖动轮次回放（节点位置固定、颜色随立场变）", 0, rounds, 0)
    which = st.radio("查看哪条轨道", ["基线 A", "干预 B"], horizontal=True)
    snap = (a if which == "基线 A" else b)["rounds"][r_round]
    _, _, layout = build_network(cfg_used, int(seed))
    xs = [layout[i][0] for i in range(n)]
    ys = [layout[i][1] for i in range(n)]
    ops = [snap["opinions"][str(i)] for i in range(n)]
    edge_x, edge_y = [], []
    for u, v in snap["edges"]:
        edge_x += [layout[u][0], layout[v][0], None]
        edge_y += [layout[u][1], layout[v][1], None]
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=edge_x, y=edge_y, mode="lines", line=dict(color="#999", width=1),
                             hoverinfo="none", showlegend=False))
    fig.add_trace(go.Scatter(
        x=xs, y=ys, mode="markers+text", text=[f"{o:+.2f}" for o in ops],
        marker=dict(size=24, color=ops, colorscale="RdBu", cmid=0, cmin=-1, cmax=1,
                    line=dict(color="#333", width=1)),
        hovertext=[f"agent {i+1}｜{o:+.2f}" for i, o in enumerate(ops)],
        showlegend=False,
    ))
    fig.update_layout(title=f"{which} · 第 {r_round} 轮网络（红=反对，蓝=支持）",
                      height=520, xaxis=dict(visible=False), yaxis=dict(visible=False))
    st.plotly_chart(fig, width="stretch")

with tab_trace:
    which_t = st.radio("轨道", ["基线 A", "干预 B"], key="trace_which", horizontal=True)
    trace = (a if which_t == "基线 A" else b)["trace"]
    st.dataframe(
        [{"轮次": t["round"] + 1, "agent": t["agent"], "新立场": t["opinion"],
          "规则": t["rule"], "同阵营邻居占比": t["same_ratio"]} for t in trace],
        width="stretch", hide_index=True,
    )

with tab_cfg:
    st.json(cfg_used)
    st.markdown("规则：同阵营邻居 ≥ 0.8 → 回音激化（朝己见 +0.03）；否则 → 接触软化（向邻居均值靠拢 15%）。"
                "裁决点在研究判断层：看完曲线后决定是否开启破茧再跑。")
