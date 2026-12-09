# Week 04 实验归档总索引

> 这是 `week4/` 的**导航首页**。所有本周实验产出都在这里，按类别列清。
> 不知道从哪开始？直接看 [`小白操作手册.md`](./小白操作手册.md)。

---

## 一、这周做了什么（30 秒版）

Week 04 搭了**两套多智能体系统**，都跑通并交付了：

| 系统 | 干什么 | 角色 | 状态 |
|---|---|---|---|
| **review-gen** | 7 个 AI 分工写文献综述，你在 3 个闸口拍板 | 1 主 + 6 子 | 已搭建、验收通过；试跑停在 G-大纲闸口（等你裁决，可续跑） |
| **gap-analysis** | 5 个 AI 沿"抽取→核验→侦察"链找研究空白，你末端逐条裁决 | 1 主 + 4 子 | **已完全闭环定稿**：12 条正式 gap + 1 弱信号 + 4 淘汰 |

两套系统共用同一套 OpenCode 机制（primary/subagent/权限/闸口），
区别在**方法论**：review-gen 走 LiRA 写综述，gap-analysis 走 M&K 六类型找 gap。

---

## 二、目录全景（哪些能动、哪些不能动）

```
week4/
├── README.md                    ← 你正在看的总索引
├── 小白操作手册.md               ← 零基础上手指南（两套系统全覆盖）
├── gap-analysis-交付说明.md      ★ gap 实验交付清单（讲义 4 项逐项对照）
├── agents-lab.md                讲义①：review-gen 课堂实验
├── gap-analysis-lab.md          讲义②：gap-analysis 课后实验
│
├── notes/                       【所有实验笔记，只读参考】
│   ├─ review-gen 系列 ─────────────────────────────
│   │   ├── 实验梳理.md              全套梳理：7 角色对照、权限设计、验收、待办
│   │   ├── 第1步-目录与角色清单.md   六步流程 → 7 角色映射
│   │   ├── 第2步-精写3个角色.md      frontmatter 逐行拆解、V2→V1 对照、两条铁律
│   │   ├── 第3步-快补4个角色.md      人格从 W3 搬运对照、照抄模式
│   │   ├── 第4步-验收.md             4 项检查全部通过 + 试运行实录
│   │   ├── 第5步-打磨与试跑.md       真跑记录、避坑清单、LiRA 对照
│   │   └── OpenCode操作卡.md         启动/切换/快捷键/踩坑速查
│   └─ gap-analysis 系列 ──────────────────────────
│       ├── gap-analysis-第1-3步-搭建角色.md   5 角色搭建与权限核验
│       ├── gap-analysis-第4-5步-试跑与闸口.md 全链实测 + 故障处置 + 裁决落地
│       ├── gap-analysis-对照自查.md           讲义 11 维度自查（11/11 ✅）
│       ├── gap-analysis-操作卡.md             怎么跑 gap 识别链
│       └── gap-analysis-观察实验记录.md       4 条自主实验模板（待你填）
│
├── 教师参考实现/                 【标准答案，只读，别拿去跑】
│   ├── review-gen-原始包.zip     教师版原始压缩包
│   └── review-gen/               教师版 7 个角色（V2 写法，本机不认其 frontmatter）
│
├── review/                      ⛔ review-gen 工作区 —— 勿移动/改名
│   ├── PROGRESS.md                 进度（当前：G-大纲待裁决）
│   ├── 01-pool.md / 02-extraction.md / 03-outline.md
│   ├── 04-drafts/                  分节草稿
│   ├── memory/decisions.md         G-大纲闸口的裁决留痕
│   └── archive/                    归档快照
│
└── gap-analysis/                ⛔ gap 工作区 —— 勿移动/改名
    ├── 20-gaps.md                  ★ 定稿：12 正式 + 1 弱信号 + 4 淘汰
    ├── PROGRESS.md                 状态：已定稿、闸口闭环
    └── memory/
        ├── decisions.md            ★ 13 条逐条裁决留痕
        ├── run-log.md              运行日志（含故障与降级处置）
        └── 验证裁决清单-待裁决.md  裁决材料存档（已完成裁决）
```

### ⛔ 两个"绝对不能动"的地方

1. **`.opencode/agents/`（在工作区根，不在 week4 里）**
   - 12 个角色配置文件（`review-gen/` 7 个 + `gap-analysis/` 5 个）
   - OpenCode 从这里发现角色；移走后 `/agents` 里就找不到它们了
2. **`week4/review/` 和 `week4/gap-analysis/` 两个工作目录**
   - 角色的权限规则写死了这些路径（如 Writer 只能写 `review/04-drafts/**`、
     Scribe 只能写 `week4/gap-analysis/**`）
   - 改名后权限边界会失效，笔记里的引用也会断

> 归档只做了三件事：补齐讲义②、把原始 zip 归到教师参考实现目录、建本索引。
> 其余文件全部留在原位，系统照常可跑。

---

## 三、按需求找文件

| 你想做什么 | 去看哪个文件 |
|---|---|
| 完全不会用，想照着敲 | `小白操作手册.md` |
| 想知道两套系统区别 | 本文件第一节 + `notes/实验梳理.md` |
| 想改角色人格 / 懂权限 | `notes/第2步-精写3个角色.md`（V2→V1 兼容坑在这） |
| 想续跑 review-gen | `notes/OpenCode操作卡.md` + `review/PROGRESS.md` |
| 想看 gap 最终成果 | `gap-analysis/20-gaps.md` |
| 想看自己做过哪些决定 | `gap-analysis/memory/decisions.md`、`review/memory/decisions.md` |
| 想写实验反思 / 结课作业 | `notes/gap-analysis-对照自查.md`、`notes/gap-analysis-观察实验记录.md` |
| 想知道踩过哪些坑 | `notes/第5步-打磨与试跑.md`、`gap-analysis/memory/run-log.md` |
| **要交作业 / 查交付清单** | **`gap-analysis-交付说明.md`**（讲义 4 项逐项对照 + 验收清单） |
| 想对照标准答案 | `教师参考实现/review-gen/`（**只抄正文，frontmatter 保留本地写法**） |

---

## 四、状态速查

- **review-gen**：配置就绪、7 角色可识别、权限核验通过；试跑已到 G-大纲闸口，
  裁决后由 Scribe 记入 `decisions.md` 才能继续。
- **gap-analysis**：全链闭环。你的 4 项裁决（C1 接受、C3+C4 合并、C13 转纯规范、
  C14 降弱信号）已落盘；`20-gaps.md` 解除锁定，可作 W5 hypothesis-gen 输入。
- **本机兼容性**：OpenCode 1.19.5 **只认 V1 `permission:` 写法**，讲义的 V2
  `permissions:` 不加载。所有运行版配置都已转 V1；教师版保留 V2 原文仅供对照。

---

*归档时间：2026-12-02*
