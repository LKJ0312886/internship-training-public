# -*- coding: utf-8 -*-
"""RAGFlow 检索客户端。对应 docs/05 + 第六份检索参数：
top_k=10, similarity_threshold=0.3, vector_similarity_weight=0.65。"""
import os
import httpx

RAGFLOW_BASE = os.getenv("RAGFLOW_BASE", "http://localhost:9380")
RAGFLOW_KEY = os.getenv("RAGFLOW_KEY", "")
DEFAULT_KB = os.getenv("RAGFLOW_DEFAULT_KB", "")
TOP_K = int(os.getenv("RAGFLOW_TOP_K", "6"))
SIM_THRESHOLD = float(os.getenv("RAGFLOW_SIM_THRESHOLD", "0.3"))
VEC_WEIGHT = float(os.getenv("RAGFLOW_VEC_WEIGHT", "0.65"))


def retrieve(question: str, kb_id: str = "", top_k: int = TOP_K) -> dict:
    """调用 RAGFlow 检索接口，返回 {chunks, empty}。
    chunks: [{content, source, score}]"""
    kb = kb_id or DEFAULT_KB
    if not kb:
        return {"chunks": [], "empty": True}
    url = f"{RAGFLOW_BASE}/api/v1/retrieval"
    headers = {"Authorization": f"Bearer {RAGFLOW_KEY}"}
    payload = {"question": question, "dataset_ids": [kb], "top_k": top_k,
               "similarity_threshold": SIM_THRESHOLD, "vector_similarity_weight": VEC_WEIGHT}
    try:
        r = httpx.post(url, json=payload, headers=headers, timeout=30)
        data = r.json()
        chunks = [
            {"content": c.get("content", ""),
             "source": c.get("document_name") or c.get("document_keyword") or c.get("docnm_kwd") or "",
             "score": c.get("similarity", 0.0)}
            for c in data.get("data", {}).get("chunks", [])
        ]
        return {"chunks": chunks, "empty": len(chunks) == 0}
    except Exception as e:
        # 降级：检索失败视为空
        return {"chunks": [], "empty": True, "error": str(e)}
