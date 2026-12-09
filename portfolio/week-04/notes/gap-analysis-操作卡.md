# gap-analysis 操作卡：怎么跑 Gap 识别链

> 配套 `OpenCode操作卡.md`（review-gen 版）。本卡针对 gap-analysis 系统的启动、
> 识别链、末端闸口与常见问题。

## 一、启动（与 review-gen 同样的目录纪律）

```bash
cd "/Users/liumingjie/Desktop/研究生/大模型应用"
opencode
```

配置在工作区根 `.opencode/agents/gap-analysis/`，从根目录启动一定能发现 5 个角色；
从 week4 子目录启动也能向上发现（CLI 非交互时需 `--auto`，见第五节）。

切换到主编：`/agents` → 选 `gap-analysis/orchestrator`（或 Ctrl+X 再 A）。
横幅显示 `gap-analysis/orchestrator` 即正确。

## 二、发指令

**首跑**（用 W3 三层语料）：

```
开始一轮 gap 识别。语料用工作区根 review/ 的三层资产：终稿 final/综述.md、
逐篇提取矩阵 02-extraction.md（局限栏即单篇信号）、文献池 01-pool.md。
按识别链推进：gap-extractor 三层扫描抽候选 → gap-verifier 三档核验 →
gap-scout 四维侦察。到末端闸口停下，呈现验证裁决清单等我逐条裁决。
不要越过闸口、不要定稿 20-gaps.md。
```

**续跑**（会话中断或下次打开）：

```
继续。读 week4/gap-analysis/PROGRESS.md，从中断点继续。
```

## 三、识别链会怎么跑

```
orchestrator 启动检查（三层语料存在性 + 工作目录骨架）
  → gap-extractor 三层扫描：抽 22–42 条候选（每 10 篇池内文献 8–15 条）
      • 每条带六类型标注 + 池内锚点 + 原文摘录 + 信号强度
  → gap-verifier 三档核验（候选 >10 条时分批、每批约 10 条、强信号优先）
      • 伪空白（给反证线索，淘汰）/ 相邻（最近邻对比，降权保留）/ 候选真空白（标"待人工抽查"）
  → gap-scout 四维侦察（数据/方法/时间/伦理）+ MVR + 贡献类型预判
  → ⏸ 末端闸口：呈现验证裁决清单，等你逐条裁决
```

子代理在独立子会话后台运行，父级收到的是报告——**不是实时转播**。

## 四、末端闸口怎么裁

它会给每条幸存 gap 呈现：六类型标注、锚点摘要、三档判定与最近邻对比、
四维结论与 MVR、贡献类型预判。你对每条表态：

```
GAP-07：同意降权保留。最近邻差异声明站得住，但数据维要改用全国面板才成立。
GAP-12：推翻 verifier 的"伪空白"判定——它给的反证文献其实是相邻而非直接覆盖，
  差异在因变量层面，应恢复候选资格。
GAP-19：修正类型标注为"评价真空"而非"知识真空"，因为已有研究提出命题但没实证检验。
```

裁决理由要写清楚——Audit Scribe 会把裁决和理由一起记进
`week4/gap-analysis/memory/decisions.md`，然后才定稿 `20-gaps.md`。
**你不裁，它就不定稿、不收尾**——这是这套系统唯一的闸口，收口动作在你这里。

## 五、常见问题

| 症状 | 原因 | 怎么办 |
|---|---|---|
| `/agents` 里没有 `gap-analysis/` | 启动目录不对 | 退出，`cd` 到工作区根再 `opencode` |
| CLI 报 `external_directory` 拒绝 | 从 week4 子目录跑，配置在上级 | 从根目录跑，或加 `--auto` |
| 子代理跑一半结果丢了 | 前台运行被中断，后台报告没回传父级 | 用后台运行；或续跑时让它把结果写成文本报告回传 |
| 说找不到 `30-notes/` / `10-pool.md` | agent 按讲义标准名找，本机名不同 | orchestrator 启动检查里已写本机映射；若仍报，检查它有没有读 prompt |
| 抽取全是终稿转折句、没有单篇局限 | extractor 只扫了一层 | 回 prompt 写死三层语料，尤其 `02-extraction.md` 局限列 |
| 抽出的 gap 没锚点 | 违反 M&K 硬标准 | 回 prompt 加"没有锚点的 gap 是'我觉得'，不得产出" |
| 核验后 gap 一个不剩 | verifier 过狠，把"相邻"全判死 | 回 prompt 强调"相邻是对比差异后降权，不是直接砍" |
| 四维结论全是"可行"没理由 | scout 空泛 | 回 prompt 加"每维必须给一句具体理由" |
| 闸口没停直接收尾 | 闸口纪律没写死 | orchestrator prompt 里"用户逐条裁决后才能定稿"加粗重写 |

## 六、非交互方式

```bash
cd "/Users/liumingjie/Desktop/研究生/大模型应用"
opencode run --auto --agent gap-analysis/orchestrator "开始一轮 gap 识别…"
opencode run --auto --session <会话ID> "继续，读 PROGRESS.md 从中断点推进…"

opencode debug agent gap-analysis/gap-verifier   # 查权限边界
```

`--auto` 只放行未被明确 deny 的权限；edit deny 等边界仍生效。

## 七、产出文件

```
week4/gap-analysis/
├── PROGRESS.md              进度与中断点
├── 20-gaps.md               Gap 证据表（裁决前锁定，裁决后定稿）
└── memory/
    ├── decisions.md         人工裁决留痕
    └── run-log.md           运行日志（阶段推进、异常升级）
```

**记住一句话**：三层语料喂进去，抽取→核验→侦察自动跑，末端闸口逐条裁，
裁决理由留痕后才定稿——研究判断不可委托。
