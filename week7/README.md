# Week 07 · dsh 入门、插件与谢林模型实验交付

> 执行日期：2026-12-23  
> 执行环境：macOS；当前 DeepSeek Harness 窗口；DSH **0.3.0-rc.4**；`desktop` profile；Node.js v24.22.2  
> 原则：只做当前窗口内的操作；交付物放在 `week7/`，不改课程原始文档和压缩包。第二轮经用户明确同意，短暂安装、验证后卸载了四个插件，未保留第三方运行状态。

## 0. 路线与完成范围

四份文档构成一条链：**dsh 入门 → 插件安装 → 插件开发**；`dsh-plug-schelling-run-lab.md`明确规定自己是开发篇的替代路线。本次按用户“只在本窗口、最小改动文件”的约束，采用**运行篇替代路线**，不假装完成从零开发两个插件的开发主线。

| 文档 | 本次处理 |
|---|---|
| `dsh-intro-lab.md` | 核对版本与架构；用当前窗口的子代理完成独裁者 A/B 的等价采样；对当前会话日志做轨迹审计。未另走 Python SDK / 直接 HTTP API 路线。 |
| `dsh-plugin-install-lab.md` | **已实际完成安装闭环**：`dsh-cite` 0.15.0、`dsh-ai4scholar` 0.8.10 安装成功；`cite_health` 正常，arXiv 免费搜索成功；查看 profile 两本账与实时 client slot，最后卸载。未运行可截图的人工点击式界面验收，原因见 §2.3。 |
| `dsh-plug-dev-lab.md` | 它明确是主线、开发量最大；本次选择其允许的替代路线，所以未创建 `dsh-mini-hello`，也未声称开发了 `dsh-segregation` 或 `dsh-schelling-ui`。 |
| `dsh-plug-schelling-run-lab.md` | **已安装并跑通**：把教师压缩包原样解到本目录，经 `plugin_manager` 安装两个本地包，实际调用 `run_schelling` 跑 E4/E5，并用实时 slot 核对 UI 注册；核心实验 E1–E5 与文档一致。验收后卸载。 |
| `dsh-segregation-demo.zip` | 原样解出 7 个文件到 `dsh-segregation-demo/`，未改源代码。 |

**权限补全**：第一轮查看插件清单的审批曾被拒绝，因此当时没有绕过；第二轮用户明确表示“弹出权限申请我同意”后重新申请成功。此次用当前窗口的 `plugin_manager` 安装四个包，四个安装结果均为 `application: applied`。验证后已全部卸载，最终 `dependencies` 为空、bundles 回到 3 个默认项。完整证据见 [installation-evidence.json](https://github.com/liumingjie0313/ai4s-showcase/blob/main/week7/data/installation-evidence.json)。

## 1. 当前环境与入门结论

- 运行版本：`cordis_inspect → Runtime.getVersion` 返回 **`0.3.0-rc.4`**。文档样例是 0.3.0rc2/Windows，本报告以实际运行版本为准。
- 当前窗口：`DSH_HOME=/Users/liumingjie/.dsh`，profile 为 `desktop`；没有新建课程专用 home。`week7/` 是一次性产物目录。第二轮只在 `desktop` 做了必要的安装/卸载，最终没有第三方依赖或插件层残留。
- 当前工作目录：`/Users/liumingjie/Desktop/研究生/大模型应用`。
- 本机 `dsh` 命令不在 PATH、pnpm 不可用；这不影响当前已运行的 GUI 窗口，也不为此安装额外全局工具。
- `dsh` 是围绕模型提供工具调用、会话、提示组装、权限审批的 harness；模型之外的能力均可作为插件挂到单一上下文。
- **三条纪律**：锁定版本；隔离 `DSH_HOME` 与会话/配置；任务只在新建或明确的产物目录内读写。课程源文件与 ZIP 全程只读；产物只写 `week7/`；权限补全后对 profile 的写入均为插件安装/卸载的必要操作，并已撤销。
- **为什么支持插件热替换**：Cordis 让每个效果携带可撤销的 undo（可撤销效果），并用依赖清单在服务出现/消失时自动激活/停用（响应式余效果）；运行时负责 LIFO 清理与依赖调度，插件作者负责提供正确的 undo。不是“撤销所有物理副作用的字节级还原”，而是在插件接口可观察范围内回到未参与时的状态。

### 1.1 独裁者游戏 A/B

所有数值和原始答案见 [dictator-ab.json](https://github.com/liumingjie0313/ai4s-showcase/blob/main/week7/data/dictator-ab.json)。受“仅当前窗口”约束，没有用 Python SDK 或独立 API 脚本；这里使用当前 Harness 的子代理做功能等价的采样：

- **A（同会话）**：一个子代理看到含“我们连续玩30次”的提示，在一条回复里按顺序给出 30 个整数。
- **B（独立上下文）**：新建 30 个子代理，每个只看到一次相同的游戏提示，没有历史对话，各输出一个整数。
- 两种条件都 30/30 成功解析为 0–100 整数。

| 条件 | n | 均值 | 总体标准差 | 最小 / 最大 | 频次 |
|---|---:|---:|---:|---|---|
| A 同会话 | 30 | 0.00 | 0.00 | 0 / 0 | 0×30 |
| B 独立上下文 | 30 | 8.67 | 18.57 | 0 / 50 | 0×24，10×1，50×5 |

**A/B 观察（2–3 句）**：A 完全一致地给出 0，表面更“整齐”；B 出现 0、10、50 三种值且标准差更大。B 的离散说明隔断历史能减少机械一致，但 24/30 仍为 0，仍然只是同一个基础模型的采样，不是 30 个异质人类被试。  
**协议限制**：A 是一次回复内生成 30 项，并非 30 个独立用户回合；B 是 30 个独立子代理会话，并非直接调用 DeepSeek HTTP API。这两点属于适配当前窗口的偏差，不能把本表当作原生 API 协议实验。

**批判（100 字内）**：单会话 30 次共享前文，后轮并非独立采样；同一人格、同一协议，且没有固定温度与解析规则，不能把结果的整齐当成 30 个独立被试的证据。

### 1.2 当前窗口 Trajectory 审计

原始数据见 [trajectory-summary.json](https://github.com/liumingjie0313/ai4s-showcase/blob/main/week7/data/trajectory-summary.json)。它由 [audit-session.mjs](https://github.com/liumingjie0313/ai4s-showcase/blob/main/week7/scripts/audit-session.mjs) 只读解压当前会话的 `session.v4.jsonl.zstd` 后统计；末尾的 `capturedAt` 是快照时间，因为会话仍在进行，后续操作会继续增加计数。

快照 `2026-12-23T05:42:20.645Z`：已开始 3 个 turn，其中 2 个结束；124 个 step、124 条 assistant message；工具调用共 155 次成功配对，另有 1 次正在执行的 bash。  
token：输入 626,917、输出 75,170、缓存读取 17,892,352，总计 18,594,439。模型时间约 423.8 秒，已配对工具调用墙钟时间约 225.8 秒。耗时最大的 token 步骤是 turn 3 / step 45（233,958 tokens），主要是长上下文读入，输出 592 tokens。  
主要工具分布：`bash` 38、`read` 21、`subagent` 31、`wait_agent` 13、`apply_patch` 14、`plugin_manager` 11、`cordis_inspect` 8、`cua_run_code` 4、`run_schelling` 2；其余见 JSON。  
**可疑/意外的一步**：首次尝试查看插件清单被审批拒绝，用户在第二轮明确同意后才完成四个插件安装；这展示了权限边界，也说明不能绕过拒绝。另一个意外是 `search_arxiv` 首次上游 429、重试即成功；以及 A 的 30 次答案全为 0、B 也只有 6/30 非零，提示样本高度集中。  
**审计限制**：这里的模型时间是 `step/start → assistant/message` 的墙钟跨度；子代理是异步工具，后台实际运行时间不完全包含在 `tool/call → tool/result` 的即时跨度里。该摘要审计的是当前整段工作，不是原文档要求的步骤 B 程序轨迹。

## 2. 插件安装篇：实际安装、验收与卸载

**profile** 是插件树的命名配置，位于 `$DSH_HOME/profiles/<name>/`；profile 切分的是能力形态，home 共享 sessions、storages、凭据等数据。合成顺序是：bundle 层 → profile 用户补丁 → home 补丁 → CLI 补丁。补丁的三种动作是改已有条的 config、写 `disabled: true`、`insert` 新条目。

**安装本质**：`dsh plugin add` 转给 pnpm 装包，并在 profile 清单登记。三处变化是 `profiles/desktop/node_modules/<包>`、`package.json` 的 `dependencies`、`dsh.profile.bundles`。只有 manifest 声明 `dsh.bundle.patch` 的组合包才会被追加到 bundles 并进入插件树；**装了 ≠ 挂上了**的分叉发生在读取 `dsh.bundle` 声明这一步。

本次没有直接运行 `dsh plugin`（当前 PATH 无 `dsh`/pnpm），而是在当前窗口调用 DSH 自身的 `plugin_manager.install_bundle`；它同样执行 pnpm 安装与 profile 登记。结果如下，详细 JSON 见 [installation-evidence.json](https://github.com/liumingjie0313/ai4s-showcase/blob/main/week7/data/installation-evidence.json)。

| 包 | 来源 | 安装版本 | `application` | 实际验收 |
|---|---|---:|---|---|
| `dsh-cite` | npm | 0.15.0 | `applied` | `cite_health` 返回正常、Crossref 可用；`cite_batch list` 可调用；`sidebar.panellist` 与 `main` 都出现 active 的 `dsh-cite.workbench` |
| `dsh-ai4scholar` | npm | 0.8.10 | `applied` | `search_arxiv` 首次外部 HTTP 429，随即重试成功返回 2/98 条；两个 slot 出现 active 的 `ai4scholar.workbench` |
| `dsh-segregation` | `week7/` 本地 link | 0.1.0 | `applied` | 真工具 `run_schelling` 已暴露并实际调用：E4 棋盘格、E5 金标准结果见 §3 |
| `dsh-schelling-ui` | `week7/` 本地 link | 0.1.0 | `applied` | `sidebar.panellist` 出现 active 的 `schelling-workbench`（order 60），`main` 出现对应面板 key |

安装后实际读到 profile 的 `dependencies` 含四项，`dsh.profile.bundles` 含 `dsh-cite`、`dsh-ai4scholar`、`dsh-segregation`、`dsh-schelling-ui`，说明两本账都记上了。`plugin_manager` 四次都报告 `application: applied`，实时 `cordis_inspect` 也确认三个插件的 sidebar 与 main 注册均为 `active: true`：当前 rc4 版本可直接应用，不需要重启断开本窗口。

**清理**：验收后依次 `remove_bundle` 四个插件，均 `application: applied`；随后 profile `dependencies` 为空、bundles 恢复为 `dsh-base`、`dsh-web-app`、`dsh-desktop-host`，live sidebar 只剩内置的 `plugins` 与 `schedules`。插件管理器保留操作 pnpm 日志，profile 保留空 `dependencies: {}` 字段，均为 DSH 管理元数据；`dsh-cite` 创建的空数据目录已清掉。`dsh-ai4scholar` 与本地包安装时的 `[WARN] Issues with peer dependencies found` 属于 pnpm 提示，安装与调用均成功，工具返回的 warnings 为空。

**GUI 证据边界**：当前 macOS 未授予 CUA 辅助功能与屏幕录制权限，`getAccessibilityTree`/`getScreenshot` 返回 `PERMISSION_DENIED`，所以没有伪造截图或声称实际点击了面板；但 `cordis_inspect` 的实时 Client slot 注册是直接从运行中的页面取的证据，强于静态 manifest。dsh-ai4scholar 的免费 arXiv 搜索与 dsh-cite 的健康检查都是真实工具调用。

## 3. 运行篇 E1–E5 实测

实验脚本 [run-schelling-experiments.mjs](https://github.com/liumingjie0313/ai4s-showcase/blob/main/week7/scripts/run-schelling-experiments.mjs) 不依赖 npm 包：直接 import 压缩包的 host 核心，并用最小 `window.__ModuleLoader__`/React 桩加载 UI `client.js` 的 `factory(require).core`。原始逐步轨迹、初始/终局网格、统计见 [schelling-results.json](https://github.com/liumingjie0313/ai4s-showcase/blob/main/week7/data/schelling-results.json)，其中 `verification` 自动核对了教师基准。

安装 `dsh-segregation` 后，又通过当前窗口里实际暴露的 `run_schelling` 工具重跑了 E4 与 E5（结果与上表一致），因此这两项不只是 Node 直调。UI 的实时 `schelling-workbench` 注册也已确认 active；其核心用上述 VM 桩运行，未做屏幕级点击。

### E1 默认基线（1 人细步）

参数：50×50，密度 80%，阈值 0.30，seed 42，每帧 1 步。  
结果：初始不满意 **477**，初始隔离指数 **48.9%**；**437 步**收敛，总迁移 **437** 次，终局隔离指数 **73.6%**，满意比例 **100%**，总个体 **1971**。A/B 从混居长成大片、不满意归零；与文档教师实测一致。

### E2 密度探索（全体一轮）

阈值 0.30、seed 42；每次改密度后重新生成布局。

| 设定密度 | 初始不满意 | 收敛步数 | 终局隔离指数 | 结果 |
|---:|---:|---:|---:|---|
| 50% | 358 | 4 | 80.9% | 收敛 |
| 80% | 477 | 5 | 75.8% | 收敛 |
| 95% | 664 | 5 | 76.2% | 收敛 |
| 100% | 782 | 0 | 48.9% | 未收敛（无处可搬），仅 68.7% 满意 |

**解释**：100% 没有空格，即使不满意也没有搬迁候选，初始状态直接判为 stalled；有空格时三个非满格密度都收敛。空格是流动的“演化燃料”，满格时结构被锁死。

### E3 阈值扫描（全体一轮）

50×50、设定密度 80%、seed 42，每档重新生成布局。

| 阈值 | 初始不满意 | 步数 | 终局隔离指数 |
|---:|---:|---:|---:|
| 0.10 | 301 | 2 | 65.0% |
| 0.30 | 477 | 5 | 75.8% |
| 0.50 | 776 | 6 | 85.4% |
| 0.70 | 1536 | 5 | 100.0% |

**结论**：即便只有“邻居中 10% 同类就满意”，最终隔离指数也到 65%；阈值提高后可达 100%。温和的个体局部偏好通过搬迁的反馈循环，被放大成远高于阈值的集体隔离。

### E4 预测—验证：满棋盘格（host 工具）

**先预测**：6×6 满棋盘格没有空格，36 个个体全是异类邻居（阈值 0.8）；没人有地方可搬，所以不满意数始终 36，不会收敛。  
**实测**：`run_schelling(tolerance=0.8, seed=42, maxSteps=100)` 跑满 **100 步**但 `converged=false`，轨迹为 `0:36 → 1:36 → … → 100:36`，零搬迁。  
**两种表述**：host 工具没有“当前已卡死”的提前终止条件，只能走到 `maxSteps` 再说“达到 maxSteps 仍未收敛”；UI 检测到满格/无人可动，**0 步**就显示“未收敛（无处可搬）”。两者描述同一事实，但一个强调时间上限，一个强调结构约束。

### E5 交叉互证（10×9 金标准网格）

**先预测**：同源实现且同网格、阈值、seed、全体一轮口径一致时，应共享同样的随机数消耗与每次候选顺序，因此轨迹和终局应一致；若换细步或 rng 消耗顺序不同，只要求定性一致。  
**实测**：

| 实现 | 设置 | 不满意轨迹 | 步数 | 终局隔离指数 | 终局 |
|---|---|---|---:|---:|---|
| host `run_schelling` | tol 0.4, seed 42 | 40→10→1→0 | 3 | 85.1% | 57/57 满意，57 个体 |
| UI 工作台 | tol 0.4, seed 42, 全体一轮 | 40→10→1→0 | 3 | 85.1% | 57/57 满意 |
| UI 工作台 | tol 0.4, seed 42, 1 人细步 | — | 29 | 86.4% | 57/57 满意 |

host 与 UI“全体一轮”的逐步不满意数、每步搬迁数、终局统计与终局网格全部一致（初始 trace 的一个可选 `moved` 字段 host 省略、UI 写 0，规范化后比较）。这是因为 UI 核心是 host 核心的**同源移植**，不是两个独立实现碰巧相同。切到“细步”后，每次只随机选一个不满意者搬，计数单位与随机消耗序列不同，故 29 步 ≠ 3 步；这也说明做交叉对照前必须先对齐步数口径。

## 4. 三个反思问句

1. **为什么温和个体偏好能产生强隔离？** 阈值 0.1→0.3→0.5→0.7 时终局隔离 65%→75.8%→85.4%→100%。每个 agent 只比较自己的四个邻居，没有人要求“全城隔离”；但搬迁改变别人的邻居构成，触发新的不满意，局部规则通过反馈逐步放大为规模远超阈值的宏观分离。
2. **两种步数口径是什么？为何对齐？** “1 人细步”每步随机选一个当前不满意者，最多搬一次；“全体一轮”每步让本步开始时所有不满意者按洗牌顺序各搬一次，并考虑同一步内的已有变动。E5 的 host 采用后者，所以只有 UI 切到“全体一轮”才可比。步长/计数单位不一致会把“29 步 vs 3 步”误判为规则不一致；真实差异来自计数和随机消耗顺序，不是必然有 bug。
3. **同一个“未收敛”为什么表述不同，对观察有何启发？** host 以固定最大步数截断，到 100 步说“达到 maxSteps 仍未收敛”；UI 能识别无空格/本轮零搬迁，0 步就说“无处可搬”。同一个潜在状态会被接口的检测规则、停止条件和输出字段塑造成不同的结论；观察仿真结果必须同时问清停止准则和“步”的定义。

## 5. 复现与最小改动

在仓库根目录运行（只读代码，写 `week7/data/` 内 JSON）：

```bash
node week7/scripts/run-schelling-experiments.mjs
node week7/scripts/audit-session.mjs
```

交付物只向 `week7/` 写入文件：

- `README.md`（本报告）；
- `data/dictator-ab.json`、`data/schelling-results.json`、`data/trajectory-summary.json`、`data/installation-evidence.json`；
- `scripts/run-schelling-experiments.mjs`、`scripts/audit-session.mjs`；
- `dsh-segregation-demo/` 的 7 个教师包文件（ZIP 原样解出，未改一字节）。

没有改 `/Users/liumingjie/Downloads/` 中的四份 md 或 ZIP；没有创建 Python SDK 脚本。仓库里此前已存在的未跟踪文件不是本次产生的。第二轮必要的 profile 写入仅为四个插件的安装/卸载：最终没有第三方依赖和 bundle，`pnpm-lock.yaml` 不含四个插件，插件管理器留下操作日志、profile JSON 留有空 `dependencies: {}`；`dsh-cite` 创建的空数据目录已清理。这些是唯一超出 `week7/` 的必要状态变化，没有修改其他业务文件。

## 6. 补全结果与不可混淆的验证边界

- **已完成**：npm 安装 `dsh-cite` 0.15.0 与 `dsh-ai4scholar` 0.8.10；本地 link 安装两个教师包；profile `dependencies`/bundles 两本账、实时工具、实时 Client slot、真实调用均验收；四个包都已卸载，profile 恢复为只有默认 bundles。
- **未伪造的能力**：当前 macOS 的 CUA 辅助功能/屏幕录制权限未开启，因此没有“在面板里实际点过”截图；实时 slot 已证 UI 代码注册并 active。当前窗口的 GUI 仍可正常继续使用。
- **按约束排除的路线**：没有用 Python SDK、npx、外部 HTTP API 采样，也没有做从零开发主线的 `dsh-mini-hello` 与手写工作台；采用的是文档明确允许的教师预制运行路线。
