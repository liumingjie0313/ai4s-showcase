# OpenCode 平台适配层

> 本文件描述律师函Skill在OpenCode平台的适配方案与最小验证命令。

---

## 平台状态：部分验证

OpenCode的Skill发现机制与WorkBuddy高度兼容（YAML frontmatter + Markdown），但MCP调用和Python脚本执行路径需验证。

---

## 一、路径变量

| 变量 | WorkBuddy路径 | OpenCode路径 |
|------|--------------|--------------|
| Skill安装目录（用户级） | `~/.workbuddy/skills/` | `~/.config/opencode/skills/` |
| Skill安装目录（项目级） | `.workbuddy/skills/` | `.opencode/skills/` |
| 项目源代码 | `~/Documents/LegalAI/lawyer-letter-skill/` | 同左（共用） |
| 案件档案 | `~/Documents/LegalAI/案件档案/` | 同左（共用） |
| 桌面成果 | `~/Desktop/法律文书/` | 同左（共用） |
| MCP配置 | `~/.workbuddy/mcp.json` | `~/.config/opencode/opencode.json`（待确认） |

**关键差异**：Skill安装目录不同，但项目源代码、案件档案和桌面成果目录三平台共用。

---

## 二、安装方式

```bash
# 用户级安装（推荐）
mkdir -p ~/.config/opencode/skills/lawyer-letter-skill
cp ~/Documents/LegalAI/lawyer-letter-skill/SKILL.md ~/.config/opencode/skills/lawyer-letter-skill/

# 项目级安装
mkdir -p .opencode/skills/lawyer-letter-skill
cp ~/Documents/LegalAI/lawyer-letter-skill/SKILL.md .opencode/skills/lawyer-letter-skill/
```

**注意**：OpenCode安装目录只放SKILL.md入口文件。核心规则、脚本、知识库统一从`~/Documents/LegalAI/lawyer-letter-skill/`加载，不重复复制。

---

## 三、Python脚本执行

OpenCode执行Python脚本的方式与WorkBuddy一致，均通过Shell命令调用：

```bash
python3 ~/Documents/LegalAI/lawyer-letter-skill/scripts/case_manager/init_case.py \
    --name "测试案件" --client "委托人" --recipient "收函方" \
    --purpose "催收款项" --case-type "合同款项催收" --strategy "正式催告型"
```

**验证命令**：
```bash
# 最小闭环验证：创建案件→解析材料→质量审查
python3 ~/Documents/LegalAI/lawyer-letter-skill/scripts/case_manager/init_case.py \
    --name "OpenCode验证" --client "测试" --recipient "测试" \
    --purpose "验证" --case-type "合同款项催收" --strategy "正式催告型"
```

---

## 四、MCP与外部Skill调用差异

| 能力 | WorkBuddy | OpenCode |
|------|-----------|----------|
| 北大法宝MCP | 已连接，Agent直接调用 | 需在OpenCode配置MCP（待验证） |
| legal-case-research Skill | Agent通过Skill调用 | 需在OpenCode安装同Skill |
| paddleocr Skill | Agent调用脚本 | 需在OpenCode安装同Skill |
| Python直接调用MCP | 不支持（设计如此） | 同左 |

**替代方案**：如果OpenCode无法配置北大法宝MCP，法律检索部分由律师手动操作，系统标记"法律检索待核验"。

---

## 五、最小闭环验证命令清单

```bash
# 1. 验证Skill入口可读取
cat ~/.config/opencode/skills/lawyer-letter-skill/SKILL.md | head -5

# 2. 验证Python脚本可执行
python3 ~/Documents/LegalAI/lawyer-letter-skill/scripts/case_manager/init_case.py \
    --name "OC验证" --client "测试" --recipient "测试" \
    --purpose "验证" --case-type "合同款项催收" --strategy "正式催告型"

# 3. 验证知识库可加载
ls ~/Documents/LegalAI/lawyer-letter-skill/knowledge/general-rules/

# 4. 验证金额计算模块
python3 ~/Documents/LegalAI/lawyer-letter-skill/scripts/amount_calculator/calculate.py \
    --principal 100000 --annual-rate 0.09 --start-date 2024-01-01 \
    --end-date 2026-11-30 --type interest

# 5. 验证回归测试
python3 ~/Documents/LegalAI/lawyer-letter-skill/tests/run_regression.py
```

---

## 六、待验证事项

1. OpenCode是否识别本SKILL.md的YAML frontmatter
2. OpenCode的MCP配置方式（`~/.config/opencode/opencode.json`格式待确认）
3. OpenCode的文件系统访问范围是否覆盖`~/Documents/LegalAI/`
4. OpenCode长任务执行能力（端到端工作流约需5-10分钟）
