"""课程论文 AI 使用态度极化仿真：路线 A（Mesa 规则世界 + 指标 + A/B 留痕）。

规则：同阵营邻居占比 ≥ 0.8 → 回音激化（朝己见 +0.03）；否则 → 接触软化（向邻居均值靠拢 15%）。

用法：
    python src/sim.py                # 同 seed 跑基线 A 与破茧干预 B，落盘 runs/run.json
"""
from __future__ import annotations

import copy
import json
import math
import random
import statistics
import sys
from pathlib import Path

import mesa
import networkx as nx
from mesa.space import NetworkGrid

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

ROOT = Path(__file__).resolve().parent.parent
GAP = 0.5
ECHO_STEP = 0.03
ECHO_SAME_RATIO = 0.8
CONTACT_RATE = 0.15   # 接触异见时向邻居均值靠拢的比例（接触假说软版本）
ECHO_THRESHOLD = 0.2  # 异见占比阈值（= 1 - ECHO_SAME_RATIO）

DEFAULT_CFG = {
    "topic": "研究生在课程论文写作中应该尽可能多地使用AI工具辅助",
    "n": 12,
    "rounds": 6,
    "seed": 42,
    "topology": "community",  # community（回音室）/ small_world（跨群接触）
    "network_params": {"groups": 2, "k_intra": 3, "bridges": 1},
    "opinions": {"init_distribution": "bimodal", "center": 0.7},
    "interventions": {"echo_break": {"enabled": False, "round": 2, "n_bridges": 2}},
}

NAMES = [
    "林同学", "陈同学", "王同学", "李同学", "赵同学", "周同学",
    "吴同学", "徐同学", "孙同学", "马同学", "朱同学", "胡同学",
]
MAJORS = ["金融", "会计", "社会学", "法学", "经济", "统计"]


def clamp(x: float) -> float:
    return max(-1.0, min(1.0, float(x)))


def _community_graph(n: int, groups: int, k_intra: int, bridges: int, rng: random.Random) -> nx.Graph:
    """分群网络：组内 small-world 子图 + 环兜底连通，组间 bridges 条随机桥边。"""
    G = nx.Graph()
    G.add_nodes_from(range(n))
    camps = {}
    sizes = [n // groups + (1 if i < n % groups else 0) for i in range(groups)]
    start = 0
    for g, size in enumerate(sizes):
        nodes = list(range(start, start + size))
        for i, node in enumerate(nodes):
            camps[node] = g
            for d in range(1, k_intra // 2 + 1):
                G.add_edge(node, nodes[(i + d) % size])
        start += size
    cross = [(u, v) for u in range(n) for v in range(u + 1, n) if camps[u] != camps[v] and not G.has_edge(u, v)]
    rng.shuffle(cross)
    for u, v in cross[:bridges]:
        G.add_edge(u, v)
    return G, camps


def build_network(cfg: dict, seed: int) -> tuple[nx.Graph, dict[int, int], dict]:
    """生成网络与阵营归属；camp 派生规则与设计文档 §3.2 一致。"""
    rng = random.Random(seed)
    n = int(cfg["n"])
    topo = cfg["topology"]
    params = cfg.get("network_params", {})
    if topo == "community":
        G, camps = _community_graph(
            n, params.get("groups", 2), params.get("k_intra", 3), params.get("bridges", 1), rng
        )
    elif topo == "small_world":
        G = nx.watts_strogatz_graph(n, params.get("k", 4), params.get("p", 0.3), seed=seed)
        camps = {i: i % 2 for i in range(n)}
    elif topo == "random":
        G = nx.gnp_random_graph(n, params.get("p", 0.3), seed=seed)
        camps = {i: i % 2 for i in range(n)}
    elif topo == "scale_free":
        G = nx.barabasi_albert_graph(n, params.get("m", 2), seed=seed)
        camps = {i: i % 2 for i in range(n)}
    else:
        raise ValueError(f"未知拓扑：{topo}")
    # 布局只算一次，回放时节点位置固定
    layout = nx.spring_layout(G, seed=seed)
    return G, camps, {i: [float(layout[i][0]), float(layout[i][1])] for i in range(n)}


def opinion_stats(opinions: list[float]) -> dict:
    """极化指数 = 总体标准差；簇数 = 排序后相邻差 > GAP 的断口数 + 1。"""
    srt = sorted(float(x) for x in opinions)
    n = len(srt)
    mean = statistics.fmean(srt) if n else 0.0
    std = statistics.pstdev(srt) if n > 1 else 0.0
    clusters = 1
    for a, b in zip(srt, srt[1:]):
        if b - a > GAP:
            clusters += 1
    return {
        "mean": round(mean, 6),
        "polarization": round(std, 6),
        "n_clusters": clusters,
        "extremist_fraction": round(sum(abs(x) > 0.5 for x in srt) / n, 6) if n else 0.0,
    }


def cross_cutting_ratio(G: nx.Graph, camps: dict[int, int]) -> float:
    """连接异阵营端的边占比（结构自变量）。"""
    if G.number_of_edges() == 0:
        return 0.0
    return round(sum(camps[u] != camps[v] for u, v in G.edges()) / G.number_of_edges(), 6)


def mean_neighbor_diff(G: nx.Graph, opinions: list[float]) -> float:
    if G.number_of_edges() == 0:
        return 0.0
    return round(statistics.fmean(abs(opinions[u] - opinions[v]) for u, v in G.edges()), 6)


class OpinionAgent(mesa.Agent):
    """一个带立场与阵营的意见持有者；step() 按回音激化 / 对比固守规则更新立场。"""

    def __init__(self, model, camp: int, init_opinion: float, persona: str):
        super().__init__(model)  # Mesa 3.x：unique_id 自动分配
        self.camp = camp
        self.opinion = clamp(init_opinion)
        self.persona = persona
        self.rule = "init"
        self.same_ratio = 1.0

    def step(self):
        nbs = self.model.grid.get_neighbors(self.pos, include_center=False)
        if not nbs:
            self.rule = "isolated"
            return
        same = sum(1 for a in nbs if a.camp == self.camp)
        self.same_ratio = same / len(nbs)
        mean_nb = statistics.fmean(a.opinion for a in nbs)
        if self.same_ratio >= ECHO_SAME_RATIO:
            direction = 1.0 if self.opinion >= 0 else -1.0
            self.opinion = clamp(self.opinion + direction * ECHO_STEP)
            self.rule = "echo"
        else:
            self.opinion = clamp(self.opinion + CONTACT_RATE * (mean_nb - self.opinion))
            self.rule = "contact"
        self.model.record(self.pos, self.model.round, self.opinion, self.rule, self.same_ratio)


class PolarizationModel(mesa.Model):
    """Mesa 3.x 世界层：网络、轮次推进、破茧干预钩子、数据采集。"""

    def __init__(self, cfg: dict, seed: int | None = None):
        cfg = copy.deepcopy(cfg)
        seed = cfg["seed"] if seed is None else seed
        super().__init__(rng=seed)  # Mesa 3.5：rng= 取代已弃用的 seed=
        self.cfg = cfg
        self.round = 0
        G, camps, layout = build_network(cfg, seed)
        self.grid = NetworkGrid(G)
        self.camps = camps
        self.layout = layout
        self.trace: list[dict] = []
        center = float(cfg["opinions"].get("center", 0.7))
        for i in range(int(cfg["n"])):
            op0 = center if i % 2 == 0 else -center
            persona = f"{NAMES[i % len(NAMES)]}｜{MAJORS[i % len(MAJORS)]}｜研究生"
            a = OpinionAgent(self, camps[i], op0, persona)
            self.grid.place_agent(a, i)
        self.datacollector = mesa.DataCollector(
            model_reporters={
                "polarization": lambda m: opinion_stats([a.opinion for a in m.agents])["polarization"],
                "n_clusters": lambda m: opinion_stats([a.opinion for a in m.agents])["n_clusters"],
                "cross_cutting_ratio": lambda m: cross_cutting_ratio(m.grid.G, m.camps),
            }
        )
        self.datacollector.collect(self)

    def record(self, agent_id, round_no, opinion, rule, same_ratio):
        self.trace.append({
            "agent": agent_id, "round": round_no, "opinion": round(opinion, 6),
            "rule": rule, "same_ratio": round(same_ratio, 6),
        })

    def apply_echo_break(self, n_bridges: int):
        """破茧干预：在跨阵营非边对中随机加桥边，用 model.random 保证 seed 可复现。"""
        candidates = [
            (u, v) for u in self.grid.G.nodes() for v in self.grid.G.nodes()
            if u < v and self.camps[u] != self.camps[v] and not self.grid.G.has_edge(u, v)
        ]
        self.random.shuffle(candidates)
        for u, v in candidates[:n_bridges]:
            self.grid.G.add_edge(u, v)

    def snapshot(self) -> dict:
        ops = [a.opinion for a in sorted(self.agents, key=lambda a: a.pos)]
        m = opinion_stats(ops)
        m["mean_neighbor_diff"] = mean_neighbor_diff(self.grid.G, ops)
        m["cross_cutting_ratio"] = cross_cutting_ratio(self.grid.G, self.camps)
        return {
            "round": self.round,
            "opinions": {str(a.pos): round(a.opinion, 6) for a in sorted(self.agents, key=lambda a: a.pos)},
            "edges": [list(e) for e in self.grid.G.edges()],
            "metrics": m,
        }

    def step(self):
        cfg_eb = self.cfg["interventions"].get("echo_break", {})
        if cfg_eb.get("enabled") and self.round + 1 == int(cfg_eb.get("round", 2)):
            self.apply_echo_break(int(cfg_eb.get("n_bridges", 2)))
        self.agents.shuffle_do("step")  # Mesa 3.x：AgentSet 取代 schedule
        self.round += 1
        self.datacollector.collect(self)


def run_simulation(cfg: dict) -> dict:
    """单次运行：返回 config / seed / rounds / trace / cost。"""
    model = PolarizationModel(cfg)
    rounds = [model.snapshot()]
    for _ in range(int(cfg["rounds"])):
        model.step()
        rounds.append(model.snapshot())
    return {
        "config": cfg,
        "seed": cfg["seed"],
        "rounds": rounds,
        "trace": model.trace,
        "cost": {"llm_calls": 0, "tokens": 0, "usd": 0.0, "backend": "mock"},
    }


def run_ab(cfg: dict) -> dict:
    """同 seed 跑基线 A 与破茧干预 B，仅翻转 echo_break.enabled。"""
    base = copy.deepcopy(cfg)
    base["interventions"]["echo_break"]["enabled"] = False
    intervention = copy.deepcopy(cfg)
    intervention["interventions"]["echo_break"]["enabled"] = True
    a, b = run_simulation(base), run_simulation(intervention)
    return {
        "seed": cfg["seed"],
        "baseline": a,
        "intervention": b,
        "summary": {
            "baseline_polarization": [r["metrics"]["polarization"] for r in a["rounds"]],
            "intervention_polarization": [r["metrics"]["polarization"] for r in b["rounds"]],
            "baseline_cross_cutting": [r["metrics"]["cross_cutting_ratio"] for r in a["rounds"]],
            "intervention_cross_cutting": [r["metrics"]["cross_cutting_ratio"] for r in b["rounds"]],
        },
    }


if __name__ == "__main__":
    artifact = run_ab(DEFAULT_CFG)
    out = ROOT / "runs" / "run.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(artifact, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"已落盘：{out}")
    print("基线极化    :", artifact["summary"]["baseline_polarization"])
    print("破茧极化    :", artifact["summary"]["intervention_polarization"])
    print("基线跨群暴露:", artifact["summary"]["baseline_cross_cutting"])
    print("破茧跨群暴露:", artifact["summary"]["intervention_cross_cutting"])
