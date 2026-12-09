# Skill Improvement Plan: my-paper-search

## Priority Summary
- **High Priority**: 4 items
- **Medium Priority**: 2 items
- **Low Priority**: 1 item

## High Priority Improvements

### 1. 新建 references/ 并迁移细节内容
**File**: SKILL.md:全文 / references/
**Dimension**: Content Organization
**Impact**: +30 points（Organization）

**Current**:
CSV 字段说明、WOS 参数、故障排查全部内联在 SKILL.md，无 references/ 目录。

**Suggested**:
- `references/output-schema.md`：CSV 列规范、留痕规则、覆盖对比匹配算法
- `references/source-parameters.md`：arXiv/WOS/scholar 参数与限速说明
- `references/troubleshooting.md`：429/401/DNS/SSL/占位源排障
- SKILL.md 增加"参考资料"一节，注明何时读哪个文件

**Reason**: 满足渐进披露原则，SKILL.md 只保留入口与索引。

### 2. 脚本增加可执行位
**File**: scripts/*.py
**Dimension**: Structural Integrity
**Impact**: +10 points（Structure）

**Current**:
`-rw-r--r--`，不可直接执行。

**Suggested**:
```bash
chmod +x scripts/_common.py scripts/my_arxiv_search.py scripts/my_scholar_search.py scripts/my_wos_search.py scripts/search_all.py
```

**Reason**: 细则要求脚本可执行（Resource References 40 分项）。

### 3. YAML 增加 version 字段
**File**: SKILL.md:1-6
**Dimension**: Structural Integrity
**Impact**: +5 points（Structure）

**Current**:
```yaml
---
name: my-paper-search
description: 跨库文献检索技能：……
---
```

**Suggested**:
```yaml
---
name: my-paper-search
description: 本技能应在用户检索文献、查论文……时使用；触发词：……
version: 1.1.0
---
```

**Reason**: 细则鼓励使用可选字段 version。

### 4. 压缩 description 并改为标准第三人称句式
**File**: SKILL.md:3
**Dimension**: Description Quality
**Impact**: +10 points（Description）

**Current**:
318 字符，以"跨库文献检索技能：……"开头。

**Suggested**:
"本技能应在用户检索文献、查论文、做多源检索……时使用；触发词：检索文献、查论文、多源检索、my-paper-search……"（150-300 字符，保留排除项）

**Reason**: 满足第三人称格式与长度评分项。

## Medium Priority Improvements

### 5. 新增 examples/sample-output.csv
**File**: examples/sample-output.csv
**Dimension**: Structural Integrity
**Impact**: +10 points（Directory Structure）

**Suggested**: 提供 3 行真实留痕样例（arxiv/wos/scholar 各一），并在 SKILL.md 引用。

**Reason**: 让调用方一眼看到 CSV 结构；完善目录结构。

### 6. 清理 scripts/__pycache__
**File**: scripts/__pycache__/
**Dimension**: Structural Integrity
**Impact**: +5 points（Directory Structure 的"无多余文件"）
**Suggested**: 删除缓存目录，保持技能目录干净。
**Reason**: 测试产物不属于技能内容。

## Low Priority Improvements

### 7. 能力边界与依赖段落动词化
**File**: SKILL.md:9-26
**Dimension**: Writing Style
**Impact**: +5 points（Style）

**Suggested**: "只做：检索 arXiv……" → "执行三源检索……；禁止检索 CNKI……；先设置 WOS_API_KEY……"

**Reason**: 祈使句一致性。

## Quick Wins (Easy Fixes)
1. `chmod +x scripts/*.py`（1 分钟）
2. 删除 `__pycache__`（10 秒）
3. 加 `version` 字段（10 秒）

## Estimated Time to Complete
- High Priority: ~0.5 小时
- Medium Priority: ~0.3 小时
- Low Priority: ~0.2 小时
- **Total**: ~1 小时

## Expected Score Improvement
- Current: 74/100 (C)
- After High Priority: 90/100 (A-)
- After All: 94/100 (A)
