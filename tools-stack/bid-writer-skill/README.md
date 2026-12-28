# 标书制作 Skill

这是一个本地、可审计的 Word 标书生产工具链。它把招标文件、模板、历史标书和本次项目材料按角色绑定，生成 source map、`bid_plan.yaml`、可编辑 DOCX 和质量门禁报告。

## 公开范围

本仓库副本保留：

- `SKILL.md`：Agent 调用规则和流程；
- `scripts/`：工作区扫描、source map、素材管理、DOCX 构建和质量检查；
- `references/`：标书起草与合规清单；
- `examples/`：使用“示例律师事务所”等虚构主体脱敏后的配置样例。

未上传 `knowledge_base/`：原目录包含长期积累的具体律所、律师、资质和历史项目材料。公开版本要求使用者在自己的私有素材库中重新绑定，不得补造人员、业绩、证书或报价。

## 最小检查

```bash
python3 -m py_compile scripts/*.py
python3 scripts/03_vault_manager.py --help
```

完整操作时先阅读 `SKILL.md`，再在独立项目目录中声明 `template`、`requirements`、`historical_bid`、`lawyer_material` 和 `output` 等角色。原始招标文件和模板应留在私有工作区。
