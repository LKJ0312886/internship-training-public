# -*- coding: utf-8 -*-
"""知识库改进建议 Agent：评估检索质量，给优化建议（不改库）。"""
from state.state import AgentState


def kb_improve_agent(state: AgentState) -> dict:
    empty = state.get("retrieval_empty", False)
    chunks = state.get("retrieval_chunks", [])
    suggestions = []
    if empty:
        suggestions.append("检索为空：考虑补充年报资料或调整分块参数(Chunk 800)")
    if len(chunks) < 3:
        suggestions.append("命中数偏少：可尝试开启自动关键词提取(3-5)或增大 top_k")
    if not suggestions:
        suggestions.append("检索质量良好，维持当前知识库版本")
    return {"kb_improve_suggestions": suggestions,
            "trace": state.get("trace", []) + [{"node": "kb_improve"}]}