# Week 3 作业归档 · 综述生成 Skill 与人机协同流程

> 打包时间：2026-11-27 ｜ 选题：股东出资加速到期
> 本文件夹是**副本归档**，原始文件仍留在原路径（尤其 `.opencode/skills/review-gen/` 需保持原位，OpenCode 才能识别该 skill）。

## 目录结构

| 目录 | 内容 |
|---|---|
| `00-作业要求/` | `review-gen-lab (1).md`（本次作业说明）、`zotero-lab.md`（前置实验文档） |
| `01-原始skill包/` | 微信收到的 `literature-review.zip` 及解压版——经评估**不符合作业要求**（全自动路线，缺闸口/留痕/Zotero 底座），仅作对照与写作素材 |
| `02-自建skill/` | `review-gen/`——本次交付的 skill：`SKILL.md` + 5 个 references（闸口协议、Researcher、Outline Drafter、Subsection Writer、Reviewer） |
| `03-综述产出/` | 完整工作目录：进度、决策留痕、文献池、提取矩阵、大纲、四节草稿、润色稿、Reviewer 打分、**终稿与引用核对报告** |
| `04-工具脚本/` | 本次执行用的 Python 脚本（Zotero 检索、语义检索、全文提取、引用编号转换等），供复现 |
| `05-环境配置/` | 语义检索修复前后的 `opencode.jsonc` 对照（英文模型 default → 中文 bge-small-zh-v1.5） |

## 流水线状态：✅ 全部完成

六阶段（检索 → 筛选 → 提取 → 组织 → 生成 → 审查）走完，四个人工闸口全部有裁决留痕：

- **G-纳入**：换中文嵌入模型 + 纳入 28 篇、剔除 3 篇
- **G-大纲**：按争议分四节，精读 4 篇全文
- **G-引用**：T1/T2/T3 各抽查 3 条调原文核对通过；T4 经用户授权放行
- **G-终审**：Reviewer 四准则 17/20，用户接受并附条件"先转编号+全篇引用核对"

## 重点文件速查

- **终稿**：`03-综述产出/final/综述.md`（正文 61 处连续编号引用，参考文献 [1]–[29]）
- **引用审计**：`03-综述产出/final/引用对应核对报告.md`、`引用转换对照表.md`
- **反思日志素材**：`03-综述产出/memory/decisions.md`（每次闸口的"呈现了什么 / 我的决策 / 对照 LiRA 的理由"）
- **进度与课后待办**：`03-综述产出/PROGRESS.md`

## 未纳入本归档的项

- `models--sentence-transformers--all-MiniLM-L6-v2.zip`（83 MB，工作区根目录）——作业前已有的模型权重包，属于环境依赖而非作业产出；现在实际使用的是 `BAAI/bge-small-zh-v1.5`（HF 缓存）。
- Zotero 文献库本体与全文缓存——保存在 `~/Zotero/`，属于个人资料库，未复制。

## 复用提示

若要在本机继续用这个 skill，把 `02-自建skill/review-gen/` 整个目录放回 `.opencode/skills/` 下即可（原路径已保留一份，正常无需操作）。续跑前先读 `review/PROGRESS.md`。
