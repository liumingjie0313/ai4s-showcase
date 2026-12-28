# 脚本使用指南

## 脚本清单

| 脚本 | 功能 | 调用方式 |
|------|------|----------|
| `init_case.py` | 初始化案件工作区 | `python3 scripts/init_case.py --name "案件名" --base "路径"` |
| `update_state.py` | 更新案件状态 | `python3 scripts/update_state.py --case "案件路径" --stage "阶段" --field "字段" --value "值"` |
| `validate_schema.py` | JSON Schema 校验 | `python3 scripts/validate_schema.py --data "数据文件" --schema "schema文件"` |
| `generate_case_id.py` | 生成案例编号 | `python3 scripts/generate_case_id.py --domain "领域" --base "知识库路径"` |
| `deduplicate.py` | 案例去重 | `python3 scripts/deduplicate.py --case "案例JSON" --base "知识库路径"` |
| `update_index.py` | 更新 XLSX 索引 | `python3 scripts/update_index.py --base "知识库路径" --record "案例JSON"` |
| `generate_report.py` | 生成 Word 报告 | `python3 scripts/generate_report.py --case "案件路径" --output "输出路径"` |
| `archive_case.py` | 案件归档 | `python3 scripts/archive_case.py --case "案件路径" --base "知识库路径"` |
| `check_integrity.py` | 文件完整性检查 | `python3 scripts/check_integrity.py --case "案件路径"` |

## 使用原则

1. **法律判断由 Agent 完成**，不用简单脚本伪装法律分析
2. **确定性工作交给脚本**：编号、去重、索引、目录创建
3. **脚本使用跨平台路径**（Python pathlib），不硬编码 Mac 绝对路径
4. **所有脚本包含日志和异常处理**
5. **Python 优先使用标准库**

## 依赖

- python-docx（Word 生成）
- openpyxl（XLSX 索引）
- jsonschema（Schema 校验）

依赖记录在 `requirements.txt` 中。

## 路径约定

脚本使用相对路径或通过参数传入路径，不硬编码任何绝对路径。

```python
from pathlib import Path

# 正确：使用参数传入
case_path = Path(args.case)

# 错误：硬编码绝对路径
# case_path = Path.home() / "case-workspace" / "CASE-001"
```
