# WorkBuddy 平台适配层

> 本文件描述律师函Skill在WorkBuddy平台的适配方案。

---

## 平台状态：已验证

WorkBuddy是本项目的主要开发和运行环境。

---

## Skill 发现机制

WorkBuddy通过 `~/.workbuddy/skills/` 目录发现Skill。

### 安装方式（推荐：一键安装器）

分发包已提供自包含 Skill 与一键安装器，**优先使用**：

```bash
# 进入分发包根目录后执行
python3 install.py --platform workbuddy              # 用户级，软链接（推荐）
python3 install.py --platform workbuddy --method copy # 复制模式，完全独立
python3 install.py --platform workbuddy --uninstall   # 卸载
```

安装器会自动校验 SKILL.md frontmatter、必需目录与关键脚本语法。详细说明见分发包根目录的 `安装说明-WorkBuddy.md`。

### 手动安装（备用）

```bash
# 方式1：软链接整个自包含 skill 目录（推荐）
ln -s <分发包>/payload/lawyer-letter-skill ~/.workbuddy/skills/lawyer-letter-skill

# 方式2：复制整个自包含 skill 目录
cp -r <分发包>/payload/lawyer-letter-skill ~/.workbuddy/skills/lawyer-letter-skill
```

> 注意：不要只复制 SKILL.md 入口文件——本 Skill 为自包含结构，脚本从 `__file__` 推导根目录，需保留 core/knowledge/scripts/config 等完整目录才能独立运行。

### SKILL.md 格式要求
- YAML frontmatter（name, description, disable）
- 正文描述触发条件和工作流
- 已满足WorkBuddy Skill规范

---

## 工具调用

| 能力 | 支持状态 | 说明 |
|------|----------|------|
| 文件读取 | ✅已验证 | Read工具 |
| 文件写入 | ✅已验证 | Write/Edit工具 |
| Python执行 | ✅已验证 | Bash工具执行python3 |
| MCP调用 | ✅已验证 | 北大法宝MCP已连接 |
| Skill调用 | ✅已验证 | legal-case-research已安装 |
| 长任务 | ✅已验证 | 后台任务支持 |
| 用户确认 | ✅已验证 | AskUserQuestion工具 |

---

## 路径配置

| 路径 | 值 |
|------|-----|
| Skill源代码 | ~/Documents/LegalAI/lawyer-letter-skill/ |
| 案件档案 | ~/Documents/LegalAI/案件档案/ |
| 桌面成果 | ~/Desktop/法律文书/ |

---

## 已验证的端到端流程

1. ✅ 案件初始化（init_case.py）
2. ✅ 材料解析（parse_files.py）
3. ✅ 事实提取（extract_facts.py）
4. ✅ 金额计算（calculate.py + Decimal）
5. ✅ DOCX生成（generate_letter.py）
6. ✅ 质量审查（check_quality.py）
7. ✅ 版本管理（save_version.py）
