---
name: 标书制作
description: 基于招标文件、投标要点、Word 模板、历史标书和长期律师素材库制作完整投标文件草稿；生成可引用的 source map 与结构化 bid_plan，组装封面、目录、正文、表格、律师简历、证照原图和页脚，并执行可审计的质量门禁。
---

# 标书制作

## 适用边界

用于制作或更新可编辑的 `.docx` 投标文件、起草完整草稿、抽取历史律师材料并做交付前质量检查。支持两条生成路径：

1. **模板原位路径**：已有完整可编辑 Word 模板时，用 `04_build_bid_docx.py` 填留空符、插入简历/图片/目录；
2. **结构化起草路径**：提供招标文件、投标要点和可选模板时，先做 source map，再由 Codex 编写并核实 `bid_plan.yaml`，用 `06_compose_bid_docx.py` 生成完整草稿。

PDF 指定页渲染是视觉截取参照；扫描件、加密 PDF、旧 `.doc`/`.wps` 和图片页不能冒充可原位编辑的 Word 模板。最终合规、事实、报价、签章和平台上传仍由经办人复核。

脚本位于 `scripts/`，命令均在下方给出。首次使用先检查依赖：

```bash
python3 -c "import docx, lxml, PIL, fitz, yaml"
```

缺少依赖时安装 `python-docx lxml Pillow PyMuPDF PyYAML`。不要为了测试在素材库或桌面临时创建虚拟环境。

## 核心不变量

- 文件角色只按用户明确声明绑定。文件名包含“模板”“简历”不是自动采用它的理由。
- 本次招标文件、澄清答疑和用户确认的事实优先于历史标书；不得补造业绩、人员、证书、报价或承诺。
- `05_bid_source_map.py` 只提供原文坐标与信号，不是法律结论；战略判断、评分口径和最终承诺由 Codex 与律师复核。
- `bid_plan.yaml` 是结构化起草的唯一内容源。未确认的事实写 `{{待确认:事项}}`，不得用推测性文字掩盖；输出中的待确认项必须向用户列明。
- `06_compose_bid_docx.py` 只负责文档工程，不代替法律推理；正文的法律判断必须来自招标文件、投标要点、用户确认和专业撰写。
- 每条重要事实、报价、期限、人员安排和业绩尽量在 `bid_plan.yaml` 中用 `source_refs` 指向 source map 坐标。
- 律师内容只从同名、同归属的素材库记录插入。姓名、登记记录和 XML 片段不一致时停止，不能“跳过即可”。
- 历史材料提取必须保留 `word/media` 原图字节；不得用整页截图、重绘或低清预览冒充头像、执业证或证书。
- 模板改写采用原位替换。只有用户明确提供版式并且确实需要时，才把截取页图像化；正式交付优先使用可编辑 DOCX。
- 有歧义的律师锚点、同类留空符、模板选择或业务事实，先核对配置、扫描结果和预览；仍不明确时向用户确认。

## 标准流程

### 1. 建立本次工作区并声明角色

给每个文件或目录显式绑定角色：

| 角色 | 用途 |
| --- | --- |
| `template` | 本次可编辑 Word 模板 |
| `requirements` | 招标文件、评分办法、答疑澄清 |
| `bid_points` | 投标要点、内部讨论稿、报价或团队策略说明 |
| `historical_bid` | 可供抽取的历史标书 |
| `lawyer_material` | 待核实的律师原始资料 |
| `firm_asset` | 当前律所主体、资质与荣誉图片 |
| `reference` | 其他参照材料 |
| `output` | 生成物目录 |

扫描并识别 DOCX 留空位置：

```bash
python3 scripts/01_workspace_scanner.py \
  --workspace "/项目工作区" \
  --output "/项目工作区/.bidwork/scan.json" \
  --bind "template=/项目工作区/01_模板/投标模板.docx" \
  --bind "requirements=/项目工作区/02_招标文件/招标文件.pdf" \
  --bind "historical_bid=/项目工作区/03_历史标书" \
  --bind "output=/项目工作区/04_交付"
```

脚本识别 `{{字段}}`、`【待填写】`、`[[字段]]`、连续下划线、空括号及空方括号。只有用户确认“请填写/待填/留空”等括号也应视为空白时，才加 `--aggressive-brackets`。页眉页脚、文本框、图形文字和扫描页不保证被识别，须在合规复核中查看。

如需从 PDF 截取明确页码范围内的模板，追加
`--template-pdf <PDF> --start-page <起始页> --end-page <结束页> --make-template-docx`。页号从 1 开始且两端包含。输出 `template_pages.json` 记录源页、图像哈希、文本层和留空坐标；文本层缺失时 `needs_ocr` 为真。该 DOCX 是视觉参照，不能当作可编辑模板填入正文。若同一模板另有 DOCX，用 `--template-source` 明确指定。

先读取 `scan.json` 的 `warnings`、`template_slots` 和 `role_counts`。角色为空的文件不会进入后续处理。

### 2. 从招标文件和投标要点起草整本标书

完整方法见 [references/bid-drafting-playbook.md](references/bid-drafting-playbook.md)，示例见 `examples/bid_plan.example.yaml` 与 `examples/bid_qa.example.yaml`。

#### 2.1 生成 source map

```bash
python3 scripts/05_bid_source_map.py \
  --bind "requirements=/项目/招标文件.docx" \
  --bind "bid_points=/项目/投标要点.docx" \
  --bind "template=/项目/投标模板.docx" \
  --output "/项目/.bidwork/source_map.json" \
  --markdown "/项目/.bidwork/source_map.md"
```

脚本对 DOCX/PDF 生成带 `P#`、`T#`、`T#R#C#` 坐标的原文索引、标题结构、表格目录和资格/评分/否决/报价/业绩等信号摘录。复杂 PDF 或扫描件须结合原文核对。

#### 2.2 编写 `bid_plan.yaml`

先做内部响应矩阵，再写计划：

- 按招标文件顺序搭建 `sections`，用 `level: 1|2|3` 映射 Heading 1—3；
- 每个资格、评分点、否决项和实施方案子项都要有对应章节、段落、表格或承诺；
- 团队、业绩、证照、图片从长期素材库和用户确认材料中选，不把历史项目内容直接带入；
- 重要事实尽量带 `source_refs`，格式见 source map 坐标；
- 未决事实使用 `{{待确认:事项}}`，不要猜。

#### 2.3 生成结构完整、可编辑的草稿

```bash
python3 scripts/06_compose_bid_docx.py \
  --config "/项目/.bidwork/bid_plan.yaml" \
  --source-map "/项目/.bidwork/source_map.json" \
  --vault "/项目/.bidwork/vault" \
  --output "/项目/04_交付/投标文件-草稿.docx" \
  --report "/项目/04_交付/投标文件-草稿构建报告.json"
```

该生成器支持封面、目录域、分页分节、正文页脚 PAGE 域、Heading 1—4、段落与 runs、表格/合并/重复表头/行不跨页、律师简历 XML、原始图片与 `{{待确认:…}}` 清单。它不会自动撰写法律论证；复杂制式表单仍可用模板原位路径。

### 3. 无损提取历史标书中的律师材料

先提供律师姓名锚点，再运行：

```bash
python3 scripts/02_extract_and_index.py \
  --input "/项目工作区/03_历史标书" \
  --output "/项目工作区/.bidwork/extracted" \
  --name "张三" --name "李四"
```

姓名也可由 `--name-file <UTF-8清单>` 或 `--vault <素材库目录>` 提供。脚本从完整 ZIP 路径安全解包至 `unpacked/<doc_id>/`，原样复制 `word/media/`，生成 `packages/<doc_id>/<姓名>/`：

- `assets/resume|avatar|license/`：原始图片副本及 SHA-256；
- `resume_fragment.xml`：捕获段落的 OOXML 深拷贝、样式/编号闭包与图片关系；
- `resume_preview.docx`：供人工确认归属与截取边界的独立预览；
- `package.json`：完整图文顺序、候选锚点、范围与告警；
- 顶层 `bid_assets_index.json`：不含正文和 Base64 的轻量索引。

必须打开有告警或候选锚点不止一个的预览。脚本只处理独立段落或表格单元格中能安全确定的范围内内容；团队名单、跨单元格拼版或同名律师出现歧义时，不把“找到姓名”当作已经确认归属。

### 4. 导入长期素材库并补齐事实

```bash
python3 scripts/03_vault_manager.py import-lawyer \
  --vault "/项目工作区/.bidwork/vault" \
  --package "/项目工作区/.bidwork/extracted/packages/<doc_id>/张三"
```

默认拒绝覆盖同名律师；核对预览和来源后确实要替换才加 `--replace`。导入后维护 `profile.json`：

```bash
python3 scripts/03_vault_manager.py update --vault "<素材库>" --name "张三" \
  --set "title=合伙人" --set "firm=某某律师事务所" \
  --set "practice_areas=争议解决、公司治理" \
  --set "bar_number=执业证号"
python3 scripts/03_vault_manager.py set-avatar --vault "<素材库>" --name "张三" --image "/高清头像.jpg"
python3 scripts/03_vault_manager.py import-asset --vault "<素材库>" \
  --file "/营业执照原图.png" --title "律师事务所营业执照" \
  --category business_license --asset-id firm_license
```

律所主体图片类别只用 `business_license`、`practice_license`、`honor`、`qualification`、`other`。不要仅凭图片 OCR 或文件名把未知图片自动标成某位律师的执业证。

### 5. 编写构建配置并生成最终 DOCX（模板原位填充路径）

常用模板见 `README.md`。最稳妥的留空引用是扫描索引中的 `slot_id`；`key`、`label` 和固定文本都支持，但多处匹配时必须给从 1 开始的 `occurrence`。业务字段找不到、匹配不唯一或同一位置重复填充时，默认报错且不写出半成品。

```bash
python3 scripts/04_build_bid_docx.py \
  --template "/项目工作区/01_模板/投标模板.docx" \
  --config "/项目工作区/.bidwork/build.yaml" \
  --vault "/项目工作区/.bidwork/vault" \
  --output "/项目工作区/04_交付/投标文件-正本.docx" \
  --report "/项目工作区/04_交付/投标文件-构建报告.json"
```

构建器按顺序：

1. 在原 `w:t` 所属 run 中填留空符，保留段落与字符格式；空下划线/括号的显式下划线会去除，值可含换行；
2. 按素材库姓名读取 XML 片段，校验姓名后逐元素深拷贝，迁移编号、冲突样式和原始图片；
3. 直接在锚点位置插入原图并指定厘米宽高，源文件不转码；
4. 在占位段落生成 Word TOC 域，`levels` 只能是 2 或 3，并打开“更新域”标记；
5. 检查 ZIP、重开 DOCX，并核对输出内嵌媒体与源原图的 SHA-256。任何原图字节不匹配都会使构建失败。

`--report` 记录每次填充、插入、图片哈希、残留留空符和告警。构建成功不等于内容已合格：要打开 Word 更新目录（必要时 Ctrl+A 后 F9），检查分页、表格、字体、页眉页脚、签章位置和残留占位符。

### 6. 通用质量门禁

无论走 `04` 模板路径还是 `06` 结构化路径，交付前先运行：

```bash
python3 scripts/07_bid_quality_gate.py \
  --docx "/项目/04_交付/投标文件-草稿.docx" \
  --plan "/项目/.bidwork/bid_plan.yaml" \
  --config "/项目/.bidwork/qa.yaml" \
  --output "/项目/04_交付/质量门禁.json" \
  --markdown "/项目/04_交付/质量门禁.md"
```

`qa.yaml` 可配置必需/禁止标题、旧项目串稿词、必需文本、按章节关键词、占位符与待确认上限、表格空白格、目录/更新域/页脚 PAGE 域、行不跨页/重复表头、修订/批注/隐藏文字和最小结构数量。脚本退出码非 0 时不得把草稿当成完成品。

### 7. 最终复核

交付前按 [references/compliance_checklist.md](references/compliance_checklist.md) 逐项复核。至少完成：

- 对照本次招标文件和澄清答疑检查资格、实质性响应、评分证据、报价与承诺；
- 全文搜索旧项目名、旧采购人、其他标段、旧人名、旧报价和模板提示语；
- 核对拟派律师本人与姓名、照片、执业证、业绩、执业机构一致；
- 检查目录实际更新到所需级别，最终页眉页脚、页码、签字盖章与正副本一致；
- 保存最终构建报告和合规复核记录，清理不再需要的临时解包副本。

## 独立导出律师简历

不制作整份标书时，直接导出素材库中的个人简历：

```bash
python3 scripts/03_vault_manager.py export-lawyer \
  --vault "/项目工作区/.bidwork/vault" \
  --name "张三" \
  --output "/项目工作区/04_交付/张三-律师简历.docx" \
  --include-licenses
```

`--format json|md` 可导出结构化资料；`--no-avatar`、`--include-licenses`、`--include-supporting` 只影响 DOCX。辅助证明只有在明确要求随附时才追加，不能混进执业证段落。独立导出同样直接嵌入素材库原图。

## 维护长期素材库

Skill 自带空库位于 `knowledge_base/`。初始化已存在，无需重复运行 `init`。`import-lawyer` 将素材按姓名归档至 `lawyers/<姓名>/`，`import-asset` 归档至 `firm_assets/<asset-id>/`。`list`、`show`、`search` 用于查库，`validate` 校验登记文件哈希；只有用户明确要接受当前文件的现状时才运行 `rebuild`，因为它会按磁盘现状重建哈希并把未登记素材类别重置为 `other`。
