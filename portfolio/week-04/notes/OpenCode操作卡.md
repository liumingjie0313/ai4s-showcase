# OpenCode 操作卡：怎么跑 review-gen agents 版

> 快捷键与命令依据 OpenCode 官方 TUI 文档核对（1.19.5）。本卡是在 TUI 里实际操作的速查，
> 配合讲义第4步验收、第5步试跑使用。

## 一、启动（关键：目录决定能发现哪些 agent）

```bash
cd "/Users/liumingjie/Desktop/研究生/大模型应用"
opencode
```

- OpenCode 从**启动目录**开始向上逐级发现 `.opencode`。配置在工作区根 `.opencode/agents/review-gen/`，
  所以从工作区根启动一定能发现；从 week4 子目录启动也能发现（向上找到了根）。
- 想从别的目录启动：`opencode /path/to/project`，或在 TUI 里 Ctrl+O 打开最近项目。
- 工作目录在启动时确定，**会话内无法切换**——如果发现角色不对，退出后在正确目录重启。

## 二、切换到 orchestrator（三种方式，任选其一）

| 方式 | 操作 |
|---|---|
| 斜杠命令 | 输入 `/agents`，选中 `review-gen/orchestrator`，回车 |
| 快捷键 | **Ctrl+X** 再按 **A**，选择 agent |
| 循环切换 | **Shift+Tab** 在最近 agent 间轮换 |

切成功后会话横幅会显示 `review-gen/orchestrator`。它必须是 primary 模式才能直接对话——
本机已配置 `mode: primary`，验收通过。

## 三、发指令，观察流水线

试运行指令（讲义第4步示例）：

```
列出你将调度的 7 个角色与流程顺序，并说明三个必停闸口在哪。不要写文件、不要拉子代理。
```

真跑一轮（第5步）：

```
用现有 review/ 语料，从检索开始跑一轮综述。到 G-大纲闸口停下等我裁决。
```

会发生什么：
1. orchestrator 按序用 `subagent` 工具拉起子代理（Researcher → Outline Drafter → …）；
2. 子代理在**独立子会话后台运行**，你不会看到实时过程，父级在它空闲时收到**报告**；
3. 到研究判断闸口 orchestrator 会停下，呈现产物摘要 + 判断问题，等你回复。

## 四、闸口怎么回

到闸口时它会呈现清单/大纲/打分表并问你裁决。你直接回复决策即可，例如：

- G-纳入：`剔除 L05（跑题），补"算法审计"检索词`
- G-大纲：`合并 3.2 和 3.4，因为都是讲同一争议的两面；3.3 拆成两节`
- G-终审：`第 2 轮接受，条件是补一段边界讨论`

回复后 orchestrator 会委托 Audit Scribe 把决策写进 `review/memory/decisions.md`，然后才继续。
**你不回复，它不会自行推进**——这是人在环路的核心。

## 五、常用命令与快捷键（官方核对）

| 功能 | 操作 |
|---|---|
| 切换 agent | `/agents` 或 **Ctrl+X A**；**Shift+Tab** 循环 |
| 新建会话 | `/new` 或 **Ctrl+X N** |
| 历史会话 | `/sessions` 或 **Ctrl+X L** |
| 打开最近项目/会话 | **Ctrl+O** |
| 切换模型 | `/models` 或 **Ctrl+X M**；**F2** 轮换最近模型 |
| 换行 | **Shift+Enter** / **Ctrl+Enter** / **Ctrl+J** |
| 运行中插话 | **Enter**（纠正当前方向）；**Ctrl+X 再 Enter** 排队下一条 |
| 附加文件 | 输入 `@` 搜索文件选中；可带行号 `@file.ts#20-45` |
| 执行 shell | 空行输入 `!` 进入 shell 模式，如 `!git status`；**Esc** 退出 |
| 旁问（不改会话） | `/btw <问题>` |
| 撤销上一轮 | `/undo` 或 **Ctrl+X U**；重做 `/redo` 或 **Ctrl+X R** |
| 命令面板 | **Ctrl+P** |
| 多行编辑 | **Ctrl+X E**（需设 `EDITOR`） |

快捷键前缀（leader key）默认是 **Ctrl+X**。

## 六、非交互方式（脚本 / 验收用）

```bash
# 指定 agent 跑一条消息
opencode run --agent review-gen/orchestrator "列出你将调度的 7 个角色与流程顺序"

# 查看 agent 列表 / 解析后的配置
opencode agent list
opencode debug agent review-gen/orchestrator

# 会话留档
opencode session list
opencode export <sessionID>
```

本次第4步验收就是用 `opencode run --agent review-gen/orchestrator` 实际跑的，
会话标题 `W4验收-试运行指令`。

## 七、踩坑提示（结合本实验）

- **agent 不出现**：确认在正确目录启动；文件在 `.opencode/agents/review-gen/`；保存后热加载，
  必要时 `/reload`；检查 frontmatter YAML（冒号后有空格）。
- **子代理半天没动静**：后台运行是常态，父级在它空闲时收报告，不是实时转播。
- **orchestrator 说找不到 review/**：它会委托 Audit Scribe 自动建骨架，属正常行为；
  若想用已有语料，确认工作目录正确（本实验 W3 语料在工作区根 `review/`，week4 下是空沙盒）。
- **权限不生效**：本机 1.19.5 必须用 V1 `permission:` 写法，V2 `permissions:` 不加载
  （详见 `实验梳理.md` 的兼容性发现）。
