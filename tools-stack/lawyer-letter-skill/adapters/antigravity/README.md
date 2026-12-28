# Google Antigravity 适配说明

本 Skill 遵循 Agent Skills 开放标准（`SKILL.md` + YAML frontmatter），可被 Antigravity 原生发现。

## 安装目录

Antigravity 从以下位置发现 Skill：

| 作用域 | 目录 | 说明 |
|--------|------|------|
| 全局 | `~/.gemini/config/skills/<skill>/` | 所有工作区可用 |
| 工作区 | `<workspace>/.agents/skills/<skill>/` | 随项目提交，团队共享 |
| 兼容旧版 | `<workspace>/.agent/skills/<skill>/` | 向后兼容路径 |

**推荐一键安装**：

```bash
# 全局安装（软链接，源码更新即时生效）
python3 <分发包>/install.py --platform antigravity --scope user

# 工作区安装（复制模式，随项目分发）
python3 <分发包>/install.py --platform antigravity --scope project --project-root /path/to/workspace --method copy
```

## 调用方式

1. **自动触发**：当请求匹配 `SKILL.md` 中的 description（起草律师函、合同纠纷分析、款项催收等）时，Agent 会自动读取并遵循本 Skill。
2. **显式调用**：在消息框输入 `/lawyer-letter-skill`。

## 规则文件（可选）

如需把"强制性底线"作为持久规则注入（而非仅在 Skill 激活时生效），可将底线规则写入工作区 `.agents/rules/` 目录，并附带合法 trigger frontmatter：

```yaml
---
trigger: model_decision
description: 当起草律师函、分析商事合同纠纷或催收合同款项时，强制适用律师函生成 Skill 的事实与金额底线规则。
---
```

内容可使用 `@[label](path)` 语法引用本 Skill 的 `knowledge/general-rules/` 规则文件（Antigravity 会内联其正文）。注意单个规则文件上限 24KB。

## 环境依赖

- Python 3 + `python-docx`、`openpyxl`、`PyMuPDF`（金额计算与 DOCX 生成用）。
- 案件档案与桌面成果目录默认 `~/Documents/LegalAI/案件档案/`、`~/Desktop/法律文书/`，可用环境变量覆盖（见 `config/env.example`）。
- 法律检索 MCP、类案检索 Skill、paddleocr OCR Skill 为可选外部能力，未接入时 Agent 必须明确告知，不得虚构。

## 平台状态

| 功能 | 状态 |
|------|------|
| Skill 发现与触发 | 已验证（遵循开放标准，路径规范已核对官方文档） |
| 核心工作流脚本 | 已验证（路径从 `__file__` 推导，自包含运行） |
| 端到端实际运行 | 待验证（需在 Antigravity 环境内实测） |
