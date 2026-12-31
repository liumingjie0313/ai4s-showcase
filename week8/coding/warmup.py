# Week 08 热身：最小可运行图（不调 LLM、不需要 .env）
# 对应 langgraph-intro-lab.md 第 0 节「热身」

from langgraph.graph import StateGraph, MessagesState, START, END


def mock_llm(state: MessagesState):
    return {"messages": [{"role": "ai", "content": "hello world"}]}


graph = StateGraph(MessagesState)
graph.add_node(mock_llm)          # 不传名字，LangGraph 自动取函数名 "mock_llm"
graph.add_edge(START, "mock_llm")
graph.add_edge("mock_llm", END)
graph = graph.compile()

result = graph.invoke({"messages": [{"role": "user", "content": "hi!"}]})
print(result["messages"][-1].content)   # hello world