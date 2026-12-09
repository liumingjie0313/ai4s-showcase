# Week 05 · proposal-gen 多智能体实验交付

> 实验：`proposal-gen-lab.md`（观摩使用 proposal-gen 多智能体，产出个人项目开题报告素材）
> 执行日期：2026-12-09｜主 gap：C1（不能清偿标准体系化与动态标准操作化/实证检验）｜生成链 2 轮

---

## 1. 本目录结构

```text
week5/
├── README.md                          # 本文件：导航 + 一句话结论
├── proposal-gen.zip                   # 用户补充的教师参考实现（与 Downloads 版逐字节一致）
├── proposal/
│   ├── PROGRESS.md                    # 流程状态 × 轮次日志 × 中断恢复点
│   ├── memory/decisions.md            # 三闸口裁决留痕（主gap三问理由/backlog/goal卡/条数裁决）
│   ├── 40-questions.md                # 分组开放问（4问，两档）+ 3 张 goal 卡 + 押注记录
│   ├── 50-hypotheses.md               # 21 条候选 + 三维评审 + 近重复 + Elo 31 场 + 术语表 + 检索留痕 + 修订痕迹
│   ├── 60-overview.md                 # 研究概述 + 研究设计技术路线 + 四档参考文献表 + 审定记录
│   └── 研究问题陈述初稿.md             # AI 代拟素材，⚠️需本人定稿
└── notes/
    ├── 系统安装与观摩笔记.md           # 9 角色设计逻辑 + 论文映射 + 三个自测问题
    ├── 观察与审计记录.md               # 迷你 Fig.2a + 检索审计 + 可读性审计 + 人工查新线索
    └── 对照自查.md                     # 实验交付清单逐项核验
```

系统本体安装位置：`.opencode/agents/proposal-gen/`（9 文件；`opencode agent list` 已确认 9 角色全部载入）。

---

## 2. 一句话结论

以 W4 定稿 C1 为主 gap，两档凝练 4 个开放问、押 3 问，跑 2 轮生成链（12 初版 + 6 新增 + 3 演化 = 21 条候选、31 场 Elo 对辩、跨轮续赛），闸口②按竞争性并列保留 4 条假设（H1.2′ / H2.4′ / E2.1′ / B1.3′），并产出含四档文献表的研究概述与完整审计链。

---

## 3. 关键节点速查

| 想看什么 | 去哪 |
|---|---|
| 为什么选 C1、其余 gap 去哪了 | `proposal/memory/decisions.md` 闸口⓪ |
| 问句是不是开放问、goal 卡有什么约束 | `proposal/40-questions.md` §2/§4 |
| 假设长什么样、术语什么意思 | `proposal/50-hypotheses.md` §0/§2/§11.2 |
| Elo 怎么算的、有没有算错 | `proposal/50-hypotheses.md` §4.2/§9.2 + `notes/观察与审计记录.md` §1.3 |
| 人工裁决与 Elo 不一致的地方 | `notes/观察与审计记录.md` §1.2 |
| 文献哪些可靠、哪些要补 | `proposal/60-overview.md` §6 四档表 |
| W6 怎么开工 | `proposal/60-overview.md` §3.5/§3.6 |
| 还需你本人做什么 | `proposal/研究问题陈述初稿.md` §3 + `notes/对照自查.md` 例外与如实标注 |

---

## 4. 需你本人完成的最后一步

实验纪律规定"研究问题陈述的正式文本由你本人撰写"。本交付已备齐素材与初稿示范，但**不可直接署名提交**：请按 `proposal/研究问题陈述初稿.md` §3 的 7 项清单改写定稿，并补做 `search-paper-ai4s-class` 三源检索做新颖性终判（本次仅做线索级查新）。

三个闸口已按用户授权由执行者全权裁决并完整留痕；如需推翻任一裁决，从 `proposal/memory/decisions.md` 对应条目起重跑，已落盘轮次日志保留不回改。
