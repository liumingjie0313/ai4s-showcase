# rag_demo.py — 最小 RAG 检索 demo（交互式：运行后问你要检索什么）
# 依赖：chromadb、sentence-transformers（.venv 里已装，见 RAG-lab.md 第1步）
# 用法：python rag_demo.py
#   启动后按提示输入检索问题（回车 = 默认问题；再次回车 = 退出）
# 模型：sentence-transformers/all-MiniLM-L6-v2（HF 缓存命中时零下载，见 RAG-lab.md"课前分发"）

import sys
from pathlib import Path

# Windows 终端默认 GBK，强制 UTF-8 输出中文
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

DB_DIR = Path("./rag_chroma_db")
DEFAULT_QUERY = "数字技术加剧了什么样的不平等？"
TOP_K = 3

documents = [
    {
        "text": "布迪厄将文化资本分为三种形态：身体化的文化资本（如教养、品味）、客体化的文化资本（如艺术品、书籍）、制度化的文化资本（如学历证书）。文化资本通过家庭教育传递，是阶层再生产的重要机制。",
        "metadata": {"author": "布迪厄", "title": "文化资本与社会再生产", "year": "1986"},
    },
    {
        "text": "数字鸿沟不仅指接入差距，更包括使用技能、信息素养和内容创造能力的差异。老年人、低收入群体和农村居民在数字技能方面显著落后，这加剧了既有的社会不平等。",
        "metadata": {"author": "van Dijk", "title": "数字鸿沟的深层结构", "year": "2020"},
    },
    {
        "text": "社会资本理论认为，个人的社会网络中蕴含的资源可以转化为经济收益和职业机会。弱关系（acquaintances）比强关系（亲密朋友）更能提供非重复性信息，因此在求职中更有价值。",
        "metadata": {"author": "Granovetter", "title": "弱关系的力量", "year": "1973"},
    },
    {
        "text": "平台经济通过算法管理重新定义了劳动关系。外卖骑手虽然名义上是独立承包人，但平台通过派单算法、评分系统和时间监控实施着比传统雇主更精细的控制。",
        "metadata": {"author": "陈龙", "title": "算法控制与劳动异化", "year": "2023"},
    },
    {
        "text": "数字素养已成为新型文化资本。掌握数字工具的能力不仅影响就业前景，还塑造了个人在公共领域的表达能力和参与能力，形成新的社会区隔。",
        "metadata": {"author": "Ignatow", "title": "数字时代的文化资本", "year": "2017"},
    },
]


def build_collection(client, embedder):
    """把 5 篇文档嵌入并存入向量库"""
    print("嵌入并存储文档...")
    collection = client.get_or_create_collection(name="literature")
    for i, doc in enumerate(documents):
        collection.add(
            ids=[f"doc_{i}"],
            documents=[doc["text"]],
            metadatas=[doc["metadata"]],
            embeddings=[embedder.encode(doc["text"]).tolist()],
        )
    print(f"已存入 {collection.count()} 篇文档到 ChromaDB")
    return collection


def main():
    import chromadb
    from sentence_transformers import SentenceTransformer

    # 1. 加载嵌入模型（首次运行自动下载约 90MB；教师分发的缓存命中时秒载零下载）
    print("加载嵌入模型...")
    embedder = SentenceTransformer("all-MiniLM-L6-v2")

    # 2. 连接 ChromaDB（本地文件存储，存在 ./rag_chroma_db/ 目录）
    client = chromadb.PersistentClient(path=str(DB_DIR))
    collection = client.get_or_create_collection(name="literature")

    # 3. 建库：库空才写入；已存在则问用户是否重建
    if collection.count() == 0:
        collection = build_collection(client, embedder)
    else:
        ans = input(f"向量库已存在（{collection.count()} 篇）。回车直接检索，输入 r 删除重建：").strip().lower()
        if ans == "r":
            client.delete_collection("literature")
            collection = build_collection(client, embedder)
        else:
            print(f"直接检索（换模型后请输入 r 重建，两套向量不通用）")

    # 4+5. 交互式检索：语义检索 + 字面包含对比，可连续问多个问题
    print("\n输入自然语言问题做语义检索。第一次回车 = 默认问题，之后回车 = 退出。")
    print("提示：试试短词（如 \"文化资本\"），能同时看到语义检索和字面包含的差异。\n")

    first = True
    while True:
        hint = "回车=默认问题" if first else "回车=退出"
        try:
            query = input(f"检索问题（{hint}）：").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not query:
            if first:
                query = DEFAULT_QUERY
            else:
                break
        first = False

        # 语义检索：把问题也嵌入成向量，和文档向量算相似度
        print(f"\n问题：{query}（top {TOP_K}）")
        query_embedding = embedder.encode(query).tolist()

        results = collection.query(
            query_embeddings=[query_embedding],
            n_results=TOP_K,  # 返回最相似的前 k 条
        )

        print("\n语义检索结果（按相似度排序，距离越小越相关）：")
        for i, (doc, meta, dist) in enumerate(zip(
            results["documents"][0],
            results["metadatas"][0],
            results["distances"][0],
        )):
            print(f"\n[{i+1}] 相似度距离: {dist:.4f}")
            print(f"    来源：{meta['author']}({meta['year']}), 《{meta['title']}》")
            print(f"    内容：{doc[:80]}...")

        # 字面包含检索（where_document $contains）
        # ⚠️ 不要用 query_texts 不带 query_embeddings 的写法——那会触发 ChromaDB
        # 下载内置 ONNX 模型（Chroma S3 国内极慢），且与本实验的模型不是同一份文件。
        literal_results = collection.query(
            query_embeddings=[query_embedding],
            where_document={"$contains": query},
            n_results=TOP_K,
        )
        n_literal = len(literal_results["documents"][0])
        print(f"\n--- 字面包含对比 ---")
        print(f"字面包含 '{query}' 的结果（{n_literal} 条）：")
        for doc, meta in zip(literal_results["documents"][0], literal_results["metadatas"][0]):
            print(f"  - {meta['author']}({meta['year']}): {doc[:60]}...")
        if n_literal == 0:
            print("  （无——整句问题不会逐字出现在文本里；但语义检索照样按概念相近找到，这就是两者的核心区别）")
        print()


if __name__ == "__main__":
    main()
