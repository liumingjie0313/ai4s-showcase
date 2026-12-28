---
name: lawyer-letter-skill
description: 商事律师函智能生成与案件管理系统。当用户需要起草律师函、分析商事合同纠纷、催收合同款项、处理合同违约争议、生成正式律师函DOCX文档时使用本Skill。覆盖案件建立、材料解析、事实提取、法律检索、金额计算、发函策略、文书生成、质量审查的完整业务流程。
disable: false
---

# 商事律师函智能生成 Skill

## Skill 概述

本 Skill 是一套以商事合同纠纷为主要应用场景的律师函智能生成与案件管理系统。使用者建立案件项目、上传案件材料、说明发函目的后，系统完成案件材料识别、事实提取、法律检索、金额计算、风险分析、发函策略设计和正式律师函DOCX生成。

### 核心设计原则

1. **策略先于写作** [GR-001]：不得收到材料后立即生成律师函，必须先完成案件分析和发函策略
2. **事实优先于文采** [GR-001]：不得补充不存在的事实，重要事实必须有来源标记 [GR-009]
3. **律师保留决策权** [GR-001]：重大法律判断、权利处分和最终文书必须经律师确认
4. **金额程序核验** [GR-006]：金额计算使用Python Decimal独立核验，不依赖语言模型估算
5. **案件严格隔离**：不同案件的材料、事实、金额不得交叉引用

### 强制性底线（不可绕过）

- 事实不得虚构，重要事实必须有来源和核验状态 [GR-009]
- 金额必须有明确组成、计算依据和独立核验结果 [GR-006/LL-F-007]
- 不得虚构法律规范、司法解释或案例
- 不得在未经律师确认的情况下实施重大权利处分
- 不得未经确认直接输出声称已经可以对外发送的最终律师函
- 不得将一个案件的特殊结论直接迁移到其他案件

---

## 适用场景

- 合同款项催收
- 合同履行催告
- 逾期付款及违约责任主张
- 工程结算及工程款催收
- 合同解除及解除通知
- 违约警告
- 合同权利义务确认
- 商事纠纷权利保留

---

## 十阶段核心工作流

详细工作流见 `core/workflow.md`。以下为摘要：

### 阶段1：案件初始化
创建独立案件目录，分配唯一编号，记录基本信息，识别案件类型。

### 阶段2：材料解析
批量导入文件，识别类型，提取文本，建立材料索引。详见 `core/workflow.md` 第二节。

### 阶段3：事实提取与证据管理
建立结构化事实表，每项事实标注来源和证明程度。**落实 GR-009**。详见 `core/workflow.md` 第三节。

### 阶段4：法律关系和争议分析
识别交易结构，拆解法律关系，提取争议焦点。参考 GR-007/GR-008/LA-H 系列规则。

### 阶段5：法律检索
优先复用北大法宝MCP和类案检索Skill。核验法律规范效力状态和适用时间。

### 阶段6：金额计算与核验
使用Python Decimal独立计算。区分程序计算正确性和债权主张法律成立性。详见 `core/workflow.md` 第六节和 `scripts/amount_calculator/`。

### 阶段7：发函策略设计
形成发函策略报告，提交律师确认。详见 `core/workflow.md` 第七节。

### 阶段8：律师函生成
根据确认后的策略生成律师函DOCX。详见 `core/document-generation.md`。

### 阶段9：质量控制
独立质量审查模块检查事实、法律、金额、文书和DOCX格式。详见 `core/quality-control.md`。

### 阶段10：最终交付与案件归档
形成独立成果包，归档到案件目录和桌面成果目录。

---

## 人工确认机制

采用固定底线+风险触发机制。详见 `core/confirmation-protocol.md`。

### 必须人工确认的事项
1. 重大事实存在冲突
2. 核心法律关系或法律结论存在重大争议
3. 金额计算口径存在选择
4. 需要决定是否解除合同、承认事实、放弃权利、变更权利或作出其他重大处分
5. 发函对象、发函目的或发函策略存在重大选择
6. 律师函最终对外文本

### 可自动执行的工作
- 材料整理和初步归类
- 文档格式化
- 事实初步提取（标注待确认）
- 金额程序计算（结果待确认）
- DOCX排版生成（标记为草稿）

---

## 知识库动态加载

知识库存放于 `knowledge/` 目录，根据案件类型动态加载相关规则。

### 规则引用方式
规则通过编号引用，不在SKILL.md中复制全文。运行时从以下文件读取：
- `knowledge/general-rules/*.md` — 通用规则文件（GR-001至GR-009）
- `knowledge/case-experience/proposed-rules.md` — 全部规则索引（LL-F/LA-H/GR）
- `knowledge/case-experience/rule-change-log.md` — 规则修订记录

### 案件类型与规则推荐映射
详见 `config/case-type-rules.json`。

---

## 脚本模块

| 模块 | 路径 | 功能 |
|------|------|------|
| 案件管理 | `scripts/case_manager/` | 案件初始化、目录创建、状态管理 |
| 材料解析 | `scripts/document_parser/` | 文件类型识别、文本提取、材料分类 |
| 证据管理 | `scripts/evidence_manager/` | 事实表管理、证据对应、冲突检测 |
| 金额计算 | `scripts/amount_calculator/` | Decimal计算、明细输出、Excel复核 |
| DOCX生成 | `scripts/docx_generator/` | 律师函排版生成、参数可配置 |
| 质量审查 | `scripts/quality_checker/` | 结构化质量检查、报告生成 |
| 版本管理 | `scripts/version_manager/` | 版本记录、历史追溯、增量更新 |

所有脚本通过命令行调用，具有明确输入、输出和错误处理。

---

## 目录结构

```
lawyer-letter-skill/
├── SKILL.md                    ← 本文件（Skill入口）
├── core/                       ← 核心工作流文件
├── knowledge/                  ← 知识库（规则、蓝本、模板）
├── scripts/                    ← Python脚本模块
├── config/                     ← 配置文件
├── adapters/                   ← 平台适配层
├── tests/                      ← 测试套件
├── docs/                       ← 开发文档
└── 08_案件工作档案/             ← 案件工作档案
```

### 目录与环境配置
- **Skill 目录**（本目录）：自包含。脚本从 `__file__` 自动推导本目录为 `PROJECT_ROOT`，因此可被复制到任意平台的 Skill 安装目录后独立运行，无需修改代码。
- **案件档案目录**：默认 `~/Documents/LegalAI/案件档案/`
- **桌面成果目录**：默认 `~/Desktop/法律文书/`

以上两个数据目录可用环境变量覆盖（无需改脚本）：
- `LAWYERLETTER_SKILL_ROOT`：Skill 根目录（一般无需设置，脚本自动推导）
- `LAWYERLETTER_CASE_ROOT`：案件档案根目录
- `LAWYERLETTER_DESKTOP_ROOT`：桌面成果目录

跨平台安装与平台适配见 `adapters/` 目录及分发包内的 `install.py`。

---

## 触发条件

当用户表达以下意图时触发本Skill：
- "起草律师函""生成律师函""写律师函"
- "催收款项""催告履行""违约通知"
- "合同纠纷分析""商事纠纷"
- "生成律师函Word""律师函DOCX"
- 上传合同、付款凭证等案件材料并要求分析

---

## 与其他Skill/MCP的协作

| 工具 | 用途 | 调用方式 |
|------|------|----------|
| 北大法宝MCP | 法律法规检索、效力状态核验、引用真实性验证 | Agent通过MCP工具调用 |
| legal-case-research Skill | 类案检索、争议焦点分析 | Agent通过Skill调用 |
| workbuddy-docx Skill | Word文档排版（可选） | Agent通过Skill调用 |
| paddleocr-pdf-to-markdown Skill | 图片与扫描型PDF转Markdown | Agent调用外部Skill脚本 |

**Python脚本不直接调用MCP工具。** Agent负责法律检索决策和MCP调用，Python负责文件解析、金额计算、DOCX生成等确定性工作。

**平台差异说明**：北大法宝MCP、`legal-case-research`、paddleocr 等外部能力并非本 Skill 自带，需在运行平台单独接入。若某平台无法提供这些外部能力，Agent 应明确告知用户该部分不可用，不得以虚构内容替代。本 Skill 的核心工作流（案件管理、事实提取、金额计算、DOCX生成、质量审查）不依赖外部 MCP，可在 Codex/Antigravity 独立运行。

### paddleocr-pdf-to-markdown 集成规范

**触发条件**：材料解析阶段（阶段2）遇到以下情况时，由 Agent 调用 paddleocr-pdf-to-markdown：
- 图片文件（`png/jpg/jpeg/bmp/tif/tiff/webp`）
- 无法直接提取有效文本的扫描型 PDF（PyMuPDF 提取文本为空或过少）

**调用流程（Agent执行，Python不直接调用）**：
1. **预检**：先执行 `--dry-run` 预检页数与大小，确认不超配额
   ```bash
   python3 <paddleocr-skill目录>/scripts/pdf_to_markdown.py "<文件或目录>" --dry-run
   ```
2. **转换**：执行实际转换，输出到**当前案件目录内的独立解析子目录**
   ```bash
   export PADDLEOCR_ACCESS_TOKEN="<从环境变量读取，严禁写入代码或配置>"
   python3 <paddleocr-skill目录>/scripts/pdf_to_markdown.py "<文件或目录>" --output-dir "<案件目录>/02_解析产物/ocr_markdown/" --include-images
   ```

   `<paddleocr-skill目录>` 按当前平台自动定位：WorkBuddy 为 `~/.workbuddy/skills/paddleocr-pdf-to-markdown`；Codex 为 `~/.agents/skills/paddleocr-pdf-to-markdown`；Antigravity 为 `~/.gemini/config/skills/paddleocr-pdf-to-markdown` 或工作区 `.agents/skills/paddleocr-pdf-to-markdown`。若未安装该 Skill，则跳过 OCR、标记材料"待 OCR"，不得当作已阅读。
3. **解析产物读取**：`parse_files.py` 自动扫描 OCR 生成的 `.md` 文件，跳过 `*_assets/` 附件目录

**输出目录规范**：
- OCR 产物统一存放于 `<案件目录>/02_解析产物/ocr_markdown/`
- **严禁污染原始材料目录**（`01_原始案件材料/`）
- 每个原始文件生成同名 `.md` 和 `<文件名>_assets/` 图片目录

**来源绑定规则 [GR-009]**：
- `parse_files.py` 建立原始文件 ↔ 转换后 MD 的双向映射，记录转换状态
- `extract_facts.py` 从 MD 提取事实时，`source_file` 字段绑定**原始证据文件名**（如"验收报告.pdf"），同时 `page_location` 附带 MD 定位索引（如"MD第3段·对应原文P2"）
- 质量审查 `check_quality.py` 检查来源标记时追溯至原始文件

**凭据安全底线**：
- Token 仅通过环境变量 `PADDLEOCR_ACCESS_TOKEN` 读取
- **严禁**将 Token 写入任何代码、配置文件、测试样例或日志
- 测试环境中无 Token 时，使用 Mock/离线夹具测试，不调用真实 API

**异常处理**：
- 转换失败或超配额跳过 → 标记为"OCR转换失败"，不得当作已阅读
- 无法读取的材料 → 标记待处理，触发人工确认
