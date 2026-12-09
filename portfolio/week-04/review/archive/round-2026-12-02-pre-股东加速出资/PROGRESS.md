# review-gen agents 版 · 进度清单

> 由 Audit Scribe 维护。
> 完整综述产物在 W3 的 `/Users/liumingjie/Desktop/研究生/大模型应用/review/`；
> 本目录是 W4 agents 版试跑的独立沙盒，避免覆盖 W3 成果。

## 当前状态

- Phase 0：已完成（骨架已存在）
- Phase 1–3：已完成（沿用 W3 已定稿语料 `01-pool.md` / `02-extraction.md`；本轮**未重新检索**）
- Phase 4：候选大纲已产出（Outline Drafter，只读），**停在 G-大纲 待用户裁决**
- 已完成闸口：G-纳入（W3 已裁决，28 篇纳入）
- 中断点：G-大纲（等待用户裁决候选大纲）

## Phase × 状态 × 轮次

| Phase | 角色 | 状态 | 轮次 | 备注 |
|---|---|---|---|---|
| 0 目录初始化 | Audit Scribe | 完成 | — | 本文件 + memory/archive/30-notes |
| 1 检索 | Researcher | 完成 | — | 沿用 W3 语料，未重检索 |
| 2 筛选 → G-纳入 | Researcher | 完成 | — | W3 已裁决 |
| 3 提取 | Researcher | 完成 | — | 28 篇矩阵；L32 未入矩阵，待处理 |
| 4 组织 → G-大纲 | Outline Drafter | **候选已就绪，待用户裁决** | 第 1 次 | 最重闸口 |
| 5 生成 → G-引用 | Writer / Editor | 未开始 | — | |
| 6 审查 → G-终审 | Reviewer | 未开始 | 0/3 | 等用户裁决 |

## 闸口裁决记录

见 `memory/decisions.md`。G-纳入 见 W3；本轮 G-大纲 待裁决。

## 本轮数据卫生待处理

（以下均待 G-大纲 与用户一并裁决）

- L32 未入矩阵：`01-pool.md` 已纳入 L32，但未进入 `02-extraction.md` 矩阵，造成 28 vs 29 口径冲突。
- D 议题统计漏计 L04：实际应为 12 篇而非 11。
- L06 空篇降权：待确认降权处理。
- B 支与 T5 偏薄：待确认是否补强或调整。
