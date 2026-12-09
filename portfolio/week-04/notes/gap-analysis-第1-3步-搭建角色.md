# gap-analysis 课后实验 · 第1–3步：搭建 5 个角色

> 实验来源：`~/Downloads/gap-analysis-lab.md`（Week 04 课后实验）
> 配置位置：工作区根 `.opencode/agents/gap-analysis/`（与 review-gen 同级）
> 工作目录：`week4/gap-analysis/`（本对话产出约定放 week4）

## 一、这套系统与 review-gen 的本质区别

review-gen 的角色来自 LiRA 论文；gap-analysis 的角色来自 **gap 方法论（M&K 2015）**——
每个角色背后都有一篇文献的理由。工作流不是由机制决定的，是由方法论决定的：

| | review-gen | gap-analysis |
|---|---|---|
| 工作流来源 | LiRA：检索→筛选→提取→组织→生成→审查 | M&K：抽取→核验→侦察 |
| 通向的产出 | 综述成品 | **经验证的 Gap 证据表** |
| 闸口 | 三个（G-纳入/G-大纲/G-终审），分布全程 | **一个，收口在末端裁决** |
| 机制 | 同一套：primary/subagent/permissions/闸口 | 同一套（通用零件） |

## 二、5 个角色与职责分工

```
gap-analysis/
├── orchestrator.md      primary   编排识别链 + 末端闸口 + 必传上下文；只编排不生成
├── gap-extractor.md     subagent  三层扫描抽候选 + 六类型标注 + 池内锚点；只读
├── gap-verifier.md      subagent  三档核验 + 最近邻对比；只读但持检索权（Zotero/websearch）
├── gap-scout.md         subagent  四维侦察 + MVR + 贡献类型预判；只读
└── audit-scribe.md      subagent  唯一写 week4/gap-analysis/**；留痕与定稿
```

**两道质检验的东西根本不同**（这是最容易搞混的点）：
- **verifier 验"真假"**：gap 与文献的关系——有人做过吗？有近似工作吗？靠**检索**
- **scout 验"做得了"**：gap 与研究资源的关系——数据可得吗？方法驾驭得了吗？靠**评估**
- 先后纪律：可行性侦察只对真空白有意义。先问真的假的，再问做得了做不了。

## 三、三个自测问题（讲义第1步）

1. **verifier 和 review-gen 的 reviewer 都"核验"，为什么不同？**
   verifier 验 gap 真伪——反证/最近邻材料**在池外**，必须现查；reviewer 核引用真伪——
   材料**已在池里**，核对即可。核查工具随核查对象升级。
2. **为什么 verifier 持检索权而 extractor 不用？**
   extractor 的材料在综述语料里（池内），verifier 的材料在池外——**权限随职责走**。
3. **为什么 scout 在 verifier 之后？**
   可行性侦察只对真空白有意义——先问真的假的，再问做得了做不了。

## 四、关键适配（本机特有）

**1. 权限写法：讲义 V2 → 本机 V1**
讲义 frontmatter 用 `permissions: action/resource/effect`，本机 OpenCode 1.19.5 不加载它
（第2节已实证）。全部转成 V1 `permission:` 映射：`subagent→task`、`shell→bash`。
已用 `opencode debug agent` 逐个核验：orchestrator 无 edit、三个识别链角色 edit+bash 全 deny、
scribe 只写 `week4/gap-analysis/**`。

**2. 三层语料命名映射**
讲义标准名 → 本机 W3 实际名（orchestrator 启动检查里已写死）：

| 讲义标准名 | 本机实际 | 提供的信号 |
|---|---|---|
| `30-notes/` 逐篇笔记 | `review/02-extraction.md` 的「局限」列 | 单篇局限，gap 密度最高 |
| `90-final.md` 终稿 | `review/final/综述.md` | "然而/尚未/仍待"转折句 + 缺陷与不足一节 |
| `10-pool.md` 文献池 | `review/01-pool.md` | 28 纳入（池内锚点范围） |

**3. 六类型判定特征表内联**（讲义硬要求：agent 读不到课程仓库）
extractor prompt 里写入 M&K 2015 六类型原文判据 + 典型信号句：
矛盾证据 / 理论应用真空 / 评价真空 / 方法冲突 / 知识真空 / 行动-知识冲突。
知识真空标注"占比最高但最易是伪空白"的警示。

## 五、验收结果（第1步 + 权限）

- `opencode agent list`：`gap-analysis/` 5 个角色全部识别，orchestrator primary、其余 subagent ✓
- `opencode debug agent` 逐个核验权限边界 ✓
- 六类型判定特征表已内联 ✓
- 三层语料映射已写进 orchestrator 启动检查 ✓

## 六、素材缺口说明

课前分发的"5 文件骨架模板包"和 `knowledge/m2-1-gap-analysis.md` 不在本地
（用户只提供了讲义本身）。已按讲义第2、3步内联的参考 prompt + 自写补全，
5 个文件均为完整版（frontmatter + system prompt），不依赖模板包。
