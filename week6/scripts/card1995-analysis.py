"""
Week 06 实验：Card (1995) IV / 2SLS 锚定验证 + 审计链路 + 出版级表格导出
路径 A：直接 import statspai as sp 调用估计器（与 MCP 路径 B 等价的底层引擎）

运行：  .venv/bin/python week6/scripts/card1995-analysis.py
环境：  statspai 1.53.0 / Python 3.13.12
数据：  sp.load_dataset("card_1995")（真实 NLSYM 抽取，simulated=False）

所有产物写入 week6/output/ 与 week6/notes/。
"""

import json
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import statspai as sp

# ---------- 路径 ----------
HERE = Path(__file__).resolve().parent           # week6/scripts
WEEK6 = HERE.parent                              # week6
OUT = WEEK6 / "output"
NOTES = WEEK6 / "notes"
OUT.mkdir(parents=True, exist_ok=True)
NOTES.mkdir(parents=True, exist_ok=True)

FORMULA = "lwage ~ (educ ~ nearc4) + exper + expersq + black + south + smsa"
CONTROLS = ["exper", "expersq", "black", "south", "smsa"]

# md 基准（StatsPAI 1.48.0, 2026-12），用于核实
BENCH = {
    "educ_coef": 0.1323, "educ_se": 0.0492,
    "ci_low": 0.0358, "ci_high": 0.228,
    "first_stage_f": 16.72, "N": 3010,
}

results = {"meta": {"statspai_version": sp.__version__, "python": sys.version.split()[0],
                    "formula": FORMULA, "instrument": "nearc4", "controls": CONTROLS}}


def rule(title=""):
    line = "=" * 72
    print("\n" + line + ("\n" + title if title else "") + "\n" + line)


# ---------- §3.0 数据画像 ----------
rule("§3.0 数据画像 describe_data（先描述、再估计）")
df = sp.load_dataset("card_1995")

profile = {
    "n_rows": int(df.shape[0]),
    "n_cols": int(df.shape[1]),
    "simulated": bool(df.attrs.get("simulated", False)),
    "paper": df.attrs.get("paper", ""),
    "sha256": df.attrs.get("sha256", ""),
    "total_missing": int(df.isna().sum().sum()),
    "columns": list(df.columns),
    "describe": sp.describe(df).to_dict(orient="records"),
    "sumstats": json.loads(sp.sumstats(df, output="dataframe").to_json(orient="index")),
}
results["data_profile"] = profile

print(f"规模: {profile['n_rows']} 行 × {profile['n_cols']} 列")
print(f"simulated: {profile['simulated']}   paper: {profile['paper']}")
print(f"缺失总数: {profile['total_missing']}")
print("\n变量类型/取值概览:")
print(sp.describe(df).to_string(index=False))
print("\n数值摘要:")
print(sp.sumstats(df, output="text"))

# nearc4 分组对比（IV 第一阶段直觉）
rule("§3.0 nearc4 分组对比（相关性直觉）")
grp = (
    df.groupby("nearc4")
      .agg(n=("educ", "size"), educ_mean=("educ", "mean"),
           lwage_mean=("lwage", "mean"), exper_mean=("exper", "mean"),
           black_share=("black", "mean"))
      .round(4)
)
print(grp.to_string())
g1, g0 = grp.loc[1], grp.loc[0]
group_table = {
    "nearc4_1": {k: float(v) for k, v in g1.items()},
    "nearc4_0": {k: float(v) for k, v in g0.items()},
    "diff": {
        "n": int(g1["n"] - g0["n"]),
        "educ_mean": round(float(g1["educ_mean"] - g0["educ_mean"]), 4),
        "lwage_mean": round(float(g1["lwage_mean"] - g0["lwage_mean"]), 4),
        "exper_mean": round(float(g1["exper_mean"] - g0["exper_mean"]), 4),
        "black_share": round(float(g1["black_share"] - g0["black_share"]), 4),
    },
}
results["group_contrast"] = group_table
print(f"\neduc 均值差 = {group_table['diff']['educ_mean']:+.4f} 年")

# ---------- §3.2/3.3 2SLS ----------
rule("§3.2/3.3 2SLS 锚定估计")
m = sp.ivreg(FORMULA, df)

coef = float(m.params["educ"])
se = float(m.std_errors["educ"])
ci = [float(x) for x in m.conf_int().loc["educ"].tolist()]
nobs = int(m.nobs)
f_stat = float(m.diagnostics["First-stage F (educ)"])

est = {"educ_coef": round(coef, 6), "educ_se": round(se, 6),
       "ci_low": round(ci[0], 6), "ci_high": round(ci[1], 6),
       "t_stat": round(coef / se, 4),
       "first_stage_f": round(f_stat, 4), "N": nobs}
results["estimate"] = est
print(f"educ 系数 = {coef:.6f}  SE = {se:.6f}  CI = [{ci[0]:.4f}, {ci[1]:.4f}]")
print(f"第一阶段 F = {f_stat:.4f}   N = {nobs}")

# 对照基准
checks = {
    "educ_coef": abs(coef - BENCH["educ_coef"]) < 0.001,
    "educ_se": abs(se - BENCH["educ_se"]) < 0.001,
    "ci_low": abs(ci[0] - BENCH["ci_low"]) < 0.002,
    "ci_high": abs(ci[1] - BENCH["ci_high"]) < 0.002,
    "first_stage_f": abs(f_stat - BENCH["first_stage_f"]) < 0.05,
    "N": nobs == BENCH["N"],
}
results["benchmark_check"] = {"baseline": BENCH, "checks": checks, "all_pass": all(checks.values())}
print("\n对照 md 基准:", "全部通过 ✓" if all(checks.values()) else f"存在差异 {checks}")

tidy = m.tidy()
results["coef_table"] = json.loads(tidy.to_json(orient="records"))
print("\n完整系数表:")
print(tidy.to_string(index=False))

# ---------- §4 审计链路 ----------
rule("§4 审计链路 audit_result（审稿人清单）")
audit_report = sp.audit(m)
audit_dict = dict(audit_report)
results["audit"] = audit_dict
print(audit_report)
print("AuditReport keys:", list(audit_dict.keys()))

# data_provenance / replay
snippet = {}
for key in ("data_provenance", "replay", "validation_status", "next_calls", "summary", "checks"):
    if key in audit_dict:
        snippet[key] = audit_dict[key]
results["audit_details"] = snippet

# Anderson-Rubin 弱工具稳健推断（补齐 missing 项）
rule("§4 补跑 Anderson-Rubin 弱工具稳健 CI")
ar = sp.anderson_rubin_ci("lwage", "educ", ["nearc4"], exog=CONTROLS, data=df)
ar_info = {
    "intervals": [list(map(float, iv)) for iv in ar.as_intervals()],
    "lower": float(ar.lower), "upper": float(ar.upper),
}
results["anderson_rubin"] = ar_info
print(f"AR 95% CI: {ar_info['intervals']}  (lower={ar.lower}, upper={ar.upper})")

# ieved：audit 后再看一次，确认 anderson_rubin 证据被登记
audit_report2 = sp.audit(m, evidence={"anderson_rubin": {"has_run": True}})
results["audit_after_ar"] = str(audit_report2)
print("\n补跑 AR 后的审计:")
print(audit_report2)

# ---------- §5 导出出版级表格 ----------
rule("§5/§6 出版级表格导出 regtable()")
md_table = sp.regtable(m, output="markdown")
md_path = OUT / "card1995-regtable.md"
md_path.write_text(str(md_table), encoding="utf-8")
print("Markdown 预览:")
print(str(md_table)[:1200])

docx_path = OUT / "card1995-regtable.docx"
try:
    sp.regtable(m, output="word", filename=str(docx_path))
    export_status = f"docx via sp.regtable(output='word') -> {docx_path.name}"
except Exception as exc:  # 兼容不同版本的导出参数
    export_status = f"regtable word failed: {exc}; fallback to result.to_docx"
    m.to_docx(str(docx_path))
results["export"] = {"status": export_status,
                     "docx_exists": docx_path.exists(),
                     "docx_bytes": docx_path.stat().st_size if docx_path.exists() else 0}
print("导出状态:", export_status, "| docx exists:", docx_path.exists())

# ---------- 汇总落盘 ----------
json_path = OUT / "card1995-results.json"
json_path.write_text(json.dumps(results, ensure_ascii=False, indent=2, default=str), encoding="utf-8")

# 人类可读的画像笔记
profile_md = NOTES / "data-profile.md"
profile_md.write_text(
    "# §3.0 数据画像与核实\n\n"
    f"- 规模：**{profile['n_rows']} 行 × {profile['n_cols']} 列**\n"
    f"- `simulated`: **{profile['simulated']}**（真实数据，非模拟副本）\n"
    f"- 缺失：**{profile['total_missing']}**（9 列全无缺失）\n"
    f"- 数值摘要（select）：lwage 均值 {float(profile['sumstats']['lwage']['Mean']):.4f}，"
    f"educ 均值 {float(profile['sumstats']['educ']['Mean']):.4f} "
    f"(sd {float(profile['sumstats']['educ']['Std. Dev.']):.4f})，"
    f"exper 均值 {float(profile['sumstats']['exper']['Mean']):.4f}\n\n"
    "## nearc4 分组对比\n\n"
    "| 组 | n | educ 均值 | lwage 均值 | exper 均值 | black 占比 |\n"
    "|---|---|---|---|---|---|\n"
    f"| nearc4=1 | {g1['n']:.0f} | {g1['educ_mean']:.2f} | {g1['lwage_mean']:.2f} | "
    f"{g1['exper_mean']:.2f} | {g1['black_share']*100:.1f}% |\n"
    f"| nearc4=0 | {g0['n']:.0f} | {g0['educ_mean']:.2f} | {g0['lwage_mean']:.2f} | "
    f"{g0['exper_mean']:.2f} | {g0['black_share']*100:.1f}% |\n"
    f"| 差 | — | **{group_table['diff']['educ_mean']:+.2f} 年** | "
    f"{group_table['diff']['lwage_mean']:+.2f} | {group_table['diff']['exper_mean']:+.2f} | "
    f"{group_table['diff']['black_share']*100:+.1f}pp |\n\n"
    "读数：相关性成立（educ 差 +0.83 年）；但 black/exper 亦不平衡 → IV 排除性约束的威胁信号。\n",
    encoding="utf-8",
)
print(f"\n[OK] 已写 {json_path.name} / {md_path.name} / {docx_path.name} / {profile_md.name}")
