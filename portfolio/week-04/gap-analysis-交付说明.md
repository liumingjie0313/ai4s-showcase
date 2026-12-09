# gap-analysis 实验交付说明

> 对应 `gap-analysis-lab.md`「实验交付」章节的逐项对照。
> 全部交付物已归档到 `week4/`，本文件是交付清单与验收索引。
> 完成时间：2026-12-02；归档整理：2026-12-03。

---

## 一、讲义交付清单逐项对照

| # | 讲义要求 | 交付状态 | 实际位置 |
|---|---|---|---|
| 1 | `.opencode/agents/gap-analysis/` 5 个角色文件（frontmatter + system prompt 完整版） | ✅ 完成 | `.opencode/agents/gap-analysis/`（**工作区根，不在 week4**——OpenCode 必须从这里发现角色；不可移动） |
| 2 | 试跑记录：至少 1 轮完整流程（抽取→核验→侦察→末端闸口），裁决已实练并留痕 | ✅ 完成 | `notes/gap-analysis-第1-3步-搭建角色.md`、`notes/gap-analysis-第4-5步-试跑与闸口.md` |
| 3 | 最终产出物：`gap-analysis/20-gaps.md` 定稿 + `decisions.md` 裁决理由 | ✅ 完成 | `gap-analysis/20-gaps.md`、`gap-analysis/memory/decisions.md`（13 条留痕） |
| 4 | 观察与记录 4 条实验的结果笔记（反思日志素材） | ✅ 完成 | `notes/gap-analysis-观察实验记录.md`（2 条实测 + 2 条如实标注状态） |

**一句话**：讲义要求的 4 项全部齐备。

---

## 二、交付物明细

### 交付 1 · 5 个角色配置（可运行版）

```
.opencode/agents/gap-analysis/
├── orchestrator.md      主编：编排识别链、守末端闸口（无 edit 权限）
├── gap-extractor.md     抽取者：三层扫描、六类型标注（只读）
├── gap-verifier.md      核验者：三档判定 + 最近邻对比（持检索权、无 edit）
├── gap-scout.md         侦察者：四维结论 + MVR（只读）
└── audit-scribe.md      记录者：唯一写权限，仅 week4/gap-analysis/**
```

- 讲义 V2 权限写法已转**本机 V1**（`permission:` 映射）——OpenCode 1.19.5 只认 V1；
- 已用 `opencode agent list` + `opencode debug agent` 逐个核验：角色识别正确、权限边界正确；
- M&K 六类型判定特征表**内联在 extractor 的 prompt 里**（agent 读不到课程仓库，讲义硬要求）。

### 交付 2 · 试跑记录

`notes/gap-analysis-第1-3步-搭建角色.md`
- 5 角色搭建过程、V2→V1 权限转换、M&K 六类型内联、权限核验结果

`notes/gap-analysis-第4-5步-试跑与闸口.md`
- 完整流程实录：三层扫描 → 30 候选 → verifier 三批 → 去重 C1–C14 → scout 两批 → 末端闸口硬停
- 真实故障与处置：外部检索两次 300s 超时、前台 SIGTERM 两次 → 降级为池内最近邻对比 + 存疑升级人工，后台续跑 16 分钟走完
- 你的 4 项裁决与落地记录（C1 接受 / C3+C4 合并 / C13 转纯规范 / C14 降弱信号）

### 交付 3 · 最终产出物（W5 直接输入）

`gap-analysis/20-gaps.md`（15 KB，已解除 DRAFT/LOCKED）
- **12 条正式 gap**：C1、C2、C3（合并吸收原 C4）、C5–C13
- **1 条弱信号**：C14
- **4 条淘汰**：GAP-04/05/23/26
- 每条含：六类型标注 / 锚点 / verifier 三档判定与最近邻差异 / scout 四维结论 / MVR / 贡献类型预判 / 人工裁决结论及理由

`gap-analysis/memory/decisions.md`（14 KB）
- 13 条逐条裁决留痕（C3+C4 合并记一条），每条按模板写清"呈现了什么 / 我的决策 / 理由 / 下一步"
- 记录者与被记录者分离：Scribe 只记录，不改 gap 内容

### 交付 4 · 观察实验记录

`notes/gap-analysis-观察实验记录.md`
- 实验 1（三档判定）：用"外部检索超时→降级池内"的真实场景间接印证档位对检索深度敏感；追问式重跑如实标注未做
- 实验 2（权限对照）：如实标注未实跑（改运行版有风险），给出可复现操作与风险提示
- 实验 3（两系统对照）：9 维度对照表已填——同一语料、两种方法论、两种产出
- 实验 4（锚点抽查）：**3/3 条实测通过** + 扩展核验 26 个锚点全在池内 + 发现 verifier 主动剔除一处主题错位锚点（C10 的 L26）
- 汇总：三道机器约束 + 一道人工复核 = 人在环路落到实处

---

## 三、额外的自查与操作材料（讲义未硬性要求，一并交付）

| 文件 | 用途 |
|---|---|
| `notes/gap-analysis-对照自查.md` | 讲义 11 维度对照自查，11/11 全闭环 |
| `notes/gap-analysis-操作卡.md` | 怎么跑 gap 识别链的操作卡 |
| `gap-analysis/PROGRESS.md` | 流程状态：已定稿、闸口闭环 |
| `gap-analysis/memory/run-log.md` | 运行日志：含故障与降级处置全过程 |
| `gap-analysis/memory/验证裁决清单-待裁决.md` | 裁决材料存档（已完成裁决，保留供追溯） |
| `README.md` | 整个 week4 的归档总索引 |
| `小白操作手册.md` | 覆盖两套系统的零基础上手指南 |

---

## 四、交接说明（讲义特别强调）

讲义原文提醒：

> 系统产出的是**经验证的 Gap 证据表**；研究问题与假设的凝练生成归 W5 的 hypothesis-gen 系统；
> **研究问题陈述的正式文本由你本人写**——研究判断与学术表达不可委托给 AI。

因此本次交付**止于 `20-gaps.md`**，没有代你写研究问题陈述。
12 条正式 gap 是 W5 hypothesis-gen 的直接输入；从 gap 到研究问题、再到假设，
需要你本人完成研究判断与学术表达。

---

## 五、验收自检（对着这份清单打勾）

- [x] 5 个角色文件存在且能被 OpenCode 识别（`opencode agent list` 显示 gap-analysis/ 5 个）
- [x] 权限边界正确（`opencode debug agent` 逐个核验：编排者无 edit、核验/抽取/侦察只读、Scribe 唯一写）
- [x] 至少 1 轮完整试跑记录（抽取→核验→侦察→末端闸口）
- [x] 裁决已实练并留痕（13 条，decisions.md）
- [x] 20-gaps.md 定稿（12 正式 + 1 弱信号 + 4 淘汰）
- [x] 4 条观察实验记录（2 条实测 + 2 条如实标注状态）
- [x] 11 维度对照自查（11/11）
- [x] 锚点抽查（3/3 通过 + 26 个锚点全池内）
- [x] 全部文件归档到 week4（角色配置除外，须留在 `.opencode/agents/`）
