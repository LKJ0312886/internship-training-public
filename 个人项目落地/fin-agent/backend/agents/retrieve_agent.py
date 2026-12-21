# -*- coding: utf-8 -*-
"""检索 Agent：从年报知识库检索文字佐证。权限：只读检索。
模式（环境变量 RETRIEVE_MODE）：
  - disabled（方案①）：embedding 未通时暂返空，warn 凭指标兜底
  - text（方案②）：从年报全文 JSON 做关键词检索，带页码溯源，不依赖 embedding/RAGFlow
  - ragflow：调 RAGFlow top-k 检索（embedding 通后启用）
Harness/Loop（第六份）：本 Agent 只能调用白名单工具(RAGFlow/text_retriever)，
检索质量由后续 quality_check 节点按 top_score 判断并决定回跳/拒答。"""
import os
from state.state import AgentState

# 工具白名单（第六份：检索 Agent 只能调用 RAGFlow；text_retriever 为本地等价实现）
ALLOWED_TOOLS = {"tools.ragflow_client.retrieve", "tools.text_retriever.retrieve_text"}


def _build_query(state):
    q = state.get("user_question") or ""
    if not q:
        q = "财务指标 年报 解释 " + ",".join(k for k in state.get("metrics", {}).keys())
    return q


def _score_threshold():
    """Harness 检索质量阈值。text 模式 TF-IDF 余弦分偏低，ragflow 模式按第六份 0.6。"""
    mode = os.getenv("RETRIEVE_MODE", "disabled")
    return float(os.getenv("RETRIEVE_SCORE_THRESHOLD", "0.15" if mode == "text" else "0.6"))


def score_threshold():
    """暴露给 graph.quality_check 使用。"""
    return _score_threshold()


def retrieve_agent(state: AgentState) -> dict:
    mode = os.getenv("RETRIEVE_MODE", "disabled")
    q = state.get("retrieve_query") or _build_query(state)
    if mode == "ragflow":
        from tools.ragflow_client import retrieve          # 白名单工具
        res = retrieve(q)
        chunks = res["chunks"]
        top = max([c.get("score", 0.0) for c in chunks] + [0.0])
        return {"retrieve_query": q, "retrieval_chunks": chunks, "retrieval_empty": res["empty"],
                "top_score": float(top),
                "trace": state.get("trace", []) + [{"node": "retrieve", "mode": "ragflow",
                    "empty": res["empty"], "top_score": round(top, 3), "hits": len(chunks)}]}
    if mode == "text":
        from tools.text_retriever import retrieve_text       # 白名单工具（本地等价）
        chunks = retrieve_text(q, top_k=int(os.getenv("RETRIEVE_TOP_K", "5")))
        top = max([c.get("score", 0.0) for c in chunks] + [0.0])
        empty = len(chunks) == 0
        return {"retrieve_query": q, "retrieval_chunks": chunks, "retrieval_empty": empty,
                "top_score": float(top),
                "trace": state.get("trace", []) + [{"node": "retrieve", "mode": "text",
                    "empty": empty, "top_score": round(top, 3), "hits": len(chunks)}]}
    # 方案①：embedding 未通，暂返空，warn 兜底
    return {"retrieve_query": q, "retrieval_chunks": [], "retrieval_empty": True, "top_score": 0.0,
            "trace": state.get("trace", []) + [{"node": "retrieve", "mode": "disabled", "empty": True}]}
