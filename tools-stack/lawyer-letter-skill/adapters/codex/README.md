# Codex 平台适配层

> 本文件描述律师函Skill在Codex（OpenAI CLI）平台的适配方案与最小验证命令。

---

## 平台状态：部分验证

Codex的Skill机制与WorkBuddy有差异，MCP调用能力受限，但Python脚本执行和文件操作基本兼容。

---

## 一、路径变量

| 变量 | WorkBuddy路径 | Codex路径 |
|------|--------------|-----------|
| Skill安装目录（用户级） | `~/.workbuddy/skills/` | `~/.agents/skills/` |
| Skill安装目录（项目级） | `.workbuddy/skills/` | `.agents/skills/` |
| 项目源代码 | `~/Documents/LegalAI/lawyer-letter-skill/` | 同左（共用） |
| 案件档案 | `~/Documents/LegalAI/案件档案/` | 同左（共用） |
| 桌面成果 | `~/Desktop/法律文书/` | 同左（共用） |
| MCP配置 | `~/.workbuddy/mcp.json` | Codex MCP支持待确认 |

**关键差异**：Skill安装目录不同，MCP调用能力可能受限。

---

## 二、安装方式

```bash
# 用户级安装（推荐）
mkdir -p ~/.agents/skills/lawyer-letter-skill
cp ~/Documents/LegalAI/lawyer-letter-skill/SKILL.md ~/.agents/skills/lawyer-letter-skill/

# 项目级安装
mkdir -p .agents/skills/lawyer-letter-skill
cp ~/Documents/LegalAI/lawyer-letter-skill/SKILL.md .agents/skills/lawyer-letter-skill/
```

**注意**：Codex安装目录只放SKILL.md入口文件。核心规则、脚本、知识库统一从`~/Documents/LegalAI/lawyer-letter-skill/`加载。

---

## 三、Python脚本执行

Codex执行Python脚本的方式与WorkBuddy一致：

```bash
python3 ~/Documents/LegalAI/lawyer-letter-skill/scripts/case_manager/init_case.py \
    --name "测试案件" --client "委托人" --recipient "收函方" \
    --purpose "催收款项" --case-type "合同款项催收" --strategy "正式催告型"
```

**验证命令**：
```bash
# 验证Python环境
python3 --version
python3 -c "from docx import Document; print('python-docx OK')"
python3 -c "from decimal import Decimal; print('Decimal OK')"
```

---

## 四、MCP与外部Skill调用差异

| 能力 | WorkBuddy | Codex |
|------|-----------|-------|
| 北大法宝MCP | 已连接，Agent直接调用 | **不确定**：Codex MCP支持待确认 |
| legal-case-research Skill | Agent通过Skill调用 | **不确定**：需在Codex安装同Skill |
| paddleocr Skill | Agent调用脚本 | 需在Codex环境安装 |
| Python直接调用MCP | 不支持（设计如此） | 同左 |

**关键限制**：Codex可能无法直接调用WorkBuddy已连接的北大法宝MCP。

**替代方案**：
- 法律检索部分在Codex上由律师手动操作或使用替代工具
- 系统标记"法律检索待核验"，不影响其他功能
- 金额计算、DOCX生成、质量审查等Python脚本功能不受影响

---

## 五、最小闭环验证命令清单

```bash
# 1. 验证Skill入口可读取
cat ~/.agents/skills/lawyer-letter-skill/SKILL.md | head -5

# 2. 验证Python环境
python3 -c "from docx import Document; from decimal import Decimal; print('环境OK')"

# 3. 验证案件初始化
python3 ~/Documents/LegalAI/lawyer-letter-skill/scripts/case_manager/init_case.py \
    --name "Codex验证" --client "测试" --recipient "测试" \
    --purpose "验证" --case-type "合同款项催收" --strategy "正式催告型"

# 4. 验证金额计算
python3 ~/Documents/LegalAI/lawyer-letter-skill/scripts/amount_calculator/calculate.py \
    --principal 100000 --annual-rate 0.09 --start-date 2024-01-01 \
    --end-date 2026-11-30 --type interest

# 5. 验证DOCX生成（需要内容JSON）
python3 ~/Documents/LegalAI/lawyer-letter-skill/scripts/docx_generator/generate_letter.py \
    --content ~/Documents/LegalAI/lawyer-letter-skill/tests/fixtures/test_case_001/letter_content.json \
    --output /tmp/codex_verify_letter.docx

# 6. 验证回归测试
python3 ~/Documents/LegalAI/lawyer-letter-skill/tests/run_regression.py
```

---

## 六、功能兼容性矩阵

| 功能 | 兼容性 | 说明 |
|------|--------|------|
| 案件初始化 | ✅ 完全兼容 | Python脚本执行 |
| 材料解析 | ✅ 完全兼容 | python-docx/PyMuPDF/openpyxl |
| OCR产物读取 | ✅ 完全兼容 | 读取MD文件 |
| 事实提取 | ✅ 完全兼容 | Python脚本 |
| 金额计算 | ✅ 完全兼容 | Python Decimal |
| DOCX生成 | ✅ 完全兼容 | python-docx |
| 质量审查 | ✅ 完全兼容 | Python脚本 |
| 版本管理 | ✅ 完全兼容 | Python脚本 |
| 桌面同步 | ✅ 完全兼容 | Python脚本 |
| 法律检索（MCP） | ⚠️ 待验证 | Codex MCP支持不确定 |
| 类案检索（Skill） | ⚠️ 待验证 | 需在Codex安装同Skill |

---

## 七、待验证事项

1. Codex是否识别本SKILL.md的YAML frontmatter格式
2. Codex的MCP调用能力（是否支持WorkBuddy MCP配置）
3. Codex的`~/.agents/skills/`目录发现机制
4. Codex长任务执行能力
5. Codex是否能访问`~/Documents/LegalAI/`目录
