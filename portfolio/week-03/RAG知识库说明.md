# W3 交付 · RAG 知识库说明

> 依据官网 W3 交付要求（RAG 知识库）；素材来源：`RAG-lab.md`（课程讲义，本目录）、`rag_demo.py`、`week3作业综述/05-环境配置/`、`decisions.md`。

## 一、知识库组成

| 层级 | 内容 | 位置 |
|---|---|---|
| 文献底座 | Zotero 文献库（55 篇全文，含最终 28 篇纳入） | `~/Zotero/`（个人资料库，不入站） |
| 向量索引 | `BAAI/bge-small-zh-v1.5` 中文嵌入，`update-db --fulltext --force-rebuild` 建立 | Zotero MCP 本地索引 |
| 语义检索 | `zotero_semantic_search`，自然语言查询返回相关段落 + Matched Passage | Zotero MCP |
| 最小 RAG | 教学演示：`rag_demo.py` + Chroma 本地库，5 篇示例文档 → 相似度 Top-3 | `portfolio/week-01/rag_demo.py` |
| 工具脚本 | 关键词检索、语义检索、全文提取、引用编号转换 | `week3作业综述/04-工具脚本/` |

## 二、配置要点

`week3作业综述/05-环境配置/opencode.jsonc-当前（中文模型）` 关键项：

```json
{
  "mcp": {
    "zotero": {
      "type": "local",
      "command": ["<venv>/bin/zotero-mcp"],
      "environment": {
        "ZOTERO_LOCAL": "true",
        "ZOTERO_EMBEDDING_MODEL": "BAAI/bge-small-zh-v1.5",
        "HF_HUB_OFFLINE": "1"
      }
    }
  }
}
```

> 注：展示站公开版本隐去本地绝对路径；原配置保留在 `week3作业综述/05-环境配置/` 且已被 `.gitignore` 排除。

## 三、检索方式对照

| 方式 | 命中 | 质量 |
|---|---|---|
| Zotero 关键词检索 | 字面匹配，8 词去重得 21 篇 | 漏掉用词不同的相关文献 |
| 英文模型语义检索 | 补充 10 篇，7 相关 / 3 跑题 | 中文全文 `[UNK]` 失真 |
| 中文模型语义检索 | 前 7 条全对题，相关度 0.78–0.84 | 完整可读中文段落 |

## 四、RAG 在综述中的作用

1. **检索即用**：不再依赖「读完记住」，而是从文献库按需检索相关段落。
2. **证据锚定**：每个判断可回溯到具体文献与段落（L 编号锚点）。
3. **人工闸口**：检索结果经 G-纳入 裁决后才进入文献池；语义检索结果不自动纳入。

## 五、复现步骤

```bash
# 1. 建依赖（项目根 .venv）
.venv/bin/pip install -r portfolio/week-01/requirements.txt

# 2. 配置 Zotero MCP（见上，模型用 bge-small-zh-v1.5）

# 3. 建索引
.venv/bin/zotero-mcp update-db --fulltext --force-rebuild

# 4. 跑最小 RAG 演示
.venv/bin/python rag_demo.py
```

## 六、未纳入内容

- 模型权重包 `models--sentence-transformers--all-MiniLM-L6-v2.zip`（80MB，环境依赖，已 gitignore）。
- Zotero 文献库本体与全文缓存（个人资料库，不公开）。

---

*整理时间：2026-12-09。*
