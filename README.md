# AI4S 个人工具栈与科研产出展示站

《人工智能大模型应用（AI for Social Science）》课程作业展示网站，部署于 GitHub Pages。基于课程官方 [intro.html](https://haichaozheng.github.io/ai4s-showcase/intro.html) 及子页面（项目之旅 / 每周材料 / 精彩项目）梳理的 W1–W9 交付规范构建。

> **在线地址**：https://liumingjie0313.github.io/ai4s-showcase/
> **源码仓库**：https://github.com/liumingjie0313/ai4s-showcase

> **当前进度**：W1–W8 已完成并归档（2026-12-31），**阶段成果一（W5，25%）与阶段成果二（W8，15%）均达 100%**；W6 为 StatsPAI 实证实验（docs/w6-statspai.html），W7 为 dsh 插件实验与谢林模型仿真（docs/w7-dsh.html，源文件 week7/），W8 为 LangGraph 智能体与舆论极化仿真（docs/w8-langgraph.html，源文件 week8/）；W9 随作业推进增量更新。全程未删除或修改任何原始作业文件——归档均为复制。

---

## 一、目录结构

```
.
├── index.html                 # 主站首页（五大展示区）
├── assets/
│   ├── css/style.css          # 学术风样式 · 浅/深色双主题
│   └── js/main.js             # 主题切换 · 导航 · 时间轴交互
├── week7/                     # W7 dsh 插件实验与谢林模型仿真（README + data + scripts + 教师预制包）
├── docs/                      # 成果独立子页面（由 build.py 自动生成）
│   ├── w1-environment.html    # W1 环境搭建
│   ├── w2-search.html         # W2 检索工具
│   ├── w3-review.html         # W3 综述终稿
│   ├── w3-citation.html       # W3 引用核验
│   ├── w4-gap.html            # W4 Gap 证据表
│   ├── tool-*.html            # 自设计工具说明
│   └── tools-stack.html       # 工具栈架构汇总
├── data/
│   └── projects.json          # ★ 唯一数据源：周次状态 / 里程碑 / 工具 / 子页面清单
├── scripts/
│   └── build.py               # 一键构建脚本
├── portfolio/week-01..09/     # 按周归档的成果副本（原件未动）
├── tools-stack/               # 自设计工具与 Skill 源码副本
│   ├── my-paper-search/       # 工具①：多源检索 Skill
│   ├── review-gen/            # 工具②：人在环路综述 Skill
│   └── gap-analysis/          # 附：Gap 多智能体（5 角色）
├── .venv/                     # 独立虚拟环境（已被 .gitignore 排除）
└── .gitignore
```

---

## 二、五大展示区

| 板块 | 内容 |
|---|---|
| 研究概览与方法论重构图 | 选题、研究问题、个人 AI4S 方法论框架重构图（W1–W4 阶段版，为 W9 完整版预留位置） |
| 项目之旅时间轴 | W1–W9 全周交付清单，`Completed` / `In Progress` / `Pending` 三态标注，可展开 |
| 阶段成果一（W5 · 25%） | 检索列表、RAG 知识库、综述、Gap 证据表、问题陈述、假设候选、研究设计 |
| 阶段成果二（W8 · 15%） | 工具栈汇总，突出 3 个自设计工具的架构说明与演示 |
| 期末科研报告（W9 · 50%） | 论文、引用核验、AI 使用声明、评审 Skill、反思报告（缺失项自动生成占位卡片） |

---

## 三、一键更新脚本

所有状态与元数据集中在 `data/projects.json`。改完 JSON 后，一条命令重新生成全站：

```bash
# 首次：创建独立虚拟环境（不污染全局）
python3 -m venv .venv
.venv/bin/pip install markdown pygments

# 此后每次改完 data/projects.json 或 Markdown 成果后：
.venv/bin/python scripts/build.py
```

脚本会重新生成 `index.html` 与 `docs/` 下所有子页面（Markdown → HTML，含静态代码高亮），并打印生成清单。原始作业文件不会被改写。

### 增量更新典型场景

- **补交 W5 假设清单**：把文件放进 `portfolio/week-05/`，在 `data/projects.json` 对应 `deliverables` 项把 `status` 改为 `completed`、填入 `path`，重跑 build。
- **新增成果子页面**：在 `data/pages` 追加一条 `{file, title, source, crumb}`，重跑 build 即自动生成 `docs/<file>.html`。
- **调整周次状态**：改 `weeks[].status` 与 `milestones[].progress`，重跑 build。

---

## 四、GitHub Pages 部署步骤

1. **初始化仓库**（本项目当前尚非 git 仓库）：

   ```bash
   cd <项目根目录>
   git init
   git add .
   git commit -m "Initial AI4S portfolio"
   ```

2. **推送到 GitHub**：在 GitHub 新建公开仓库 `ai4s-showcase`（或任意名称），然后：

   ```bash
   git remote add origin https://github.com/<你的用户名>/<仓库名>.git
   git branch -M main
   git push -u origin main
   ```

3. **开启 Pages**：仓库 → Settings → Pages → Build and deployment：
   - Source 选 `Deploy from a branch`
   - Branch 选 `main` / `/(root)` → Save
   - 几分钟后访问 `https://<你的用户名>.github.io/<仓库名>/`

4. **（可选）自定义域名**：在 Pages 设置中填入 CNAME，并在仓库根目录创建同名文件写入域名。

> 站点为纯静态，无后端、无构建步骤依赖 GitHub Actions；`docs/` 与 `index.html` 已预生成，直接推送即可展示。

---

## 五、隐私与版权说明

`.gitignore` 已排除以下不公开内容，提交前请再次确认：

- **大体积模型权重**：`models--sentence-transformers--all-MiniLM-L6-v2.zip`（80 MB，环境依赖非作业产出）
- **原始文献 PDF**：`*.pdf`（版权材料）
- **案例数据包**：`portfolio/week-01/case-nlp.zip`（16MB，课程官方数据，非个人产出）
- **个人配置/潜在密钥**：`opencode.jsonc*`（含本地路径 `/Users/liumingjie/...`）
- **教师参考实现**：`week4/教师参考实现/`、`skill-creator/`（版权归属）
- **重复副本/草稿**：`week11/`、`review/`、`literature-review*`
- **系统文件**：`.DS_Store`、`*.Zone.Identifier`

如需公开原始文献或数据，请先确认版权与隐私边界，再从 `.gitignore` 移除对应规则。

---

*最后更新：2026-12-23*
