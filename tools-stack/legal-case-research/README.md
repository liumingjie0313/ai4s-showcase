# 法律类案检索与案例知识管理系统

跨平台法律类案检索 Agent Skill，支持 WorkBuddy、OpenCode、Codex 三平台。

## 功能

- 案件材料读取与案情分析
- 争议焦点提炼与用户确认
- 四层递进类案检索
- 案例真实性与来源核验
- 专业数据库预算审批与全文处理
- 裁判原文摘录
- 正式 Word 报告生成
- 长期案例知识库归档

## 目录结构

```
legal-case-research/
├── SKILL.md              # 主 Skill 文件
├── references/           # 参考文档（按需加载）
│   ├── workflow.md       # 详细工作流
│   ├── search_rules.md   # 四层检索规则
│   ├── verification.md   # 真实性核验标准
│   ├── approval.md       # 审批流程规则
│   ├── excerpt_rules.md  # 原文摘录规则
│   ├── workspace.md      # 案件工作区说明
│   ├── scripts_guide.md  # 脚本使用指南
│   ├── word_report.md    # Word 报告规范
│   └── archive.md        # 归档规则
├── scripts/              # Python 脚本
├── templates/            # 模板文件
├── schemas/              # JSON Schema
│   ├── case_state.json
│   ├── case_record.json
│   ├── search_log.json
│   └── db_approval.json
├── tests/                # 测试
└── README.md
```

## 安装

### WorkBuddy

1. 将本目录复制到 `~/.workbuddy/skills/legal-case-research/`（用户级）
   或项目的 `.workbuddy/skills/legal-case-research/`（项目级）
2. 安装 Python 依赖：`pip install -r requirements.txt`
3. 在 WorkBuddy 中确认 Skill 已加载

### OpenCode / Codex

参见 `../platform-adapters/` 下的适配说明。

## 依赖

- Python 3.8+
- python-docx
- openpyxl
- jsonschema
- pyyaml

安装：`pip install -r requirements.txt`

## 使用

1. 将案件材料放入案件工作区 `01_原始案情材料/`
2. 告知 Agent 开始法律类案检索
3. 按工作流逐步执行，关键节点需用户确认

## 有限自主模式

- AI 自主完成：材料读取、案情分析、公开检索、候选筛选、原文摘录
- 用户确认：争议焦点、检索方向、案例选择、数据库操作、Word 生成、归档

## 版本

见 `../VERSION`
