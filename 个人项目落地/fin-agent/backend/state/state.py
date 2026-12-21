# -*- coding: utf-8 -*-
"""多智能体共享状态定义。对应 docs/多智能体系统设计文档.md 第五节。
新增 Harness/Loop 控制字段（对应第六份）：retrieve_query / top_score /
retrieve_retry_count / max_retrieve_retry / qc_route。"""
from typing import TypedDict, List, Dict, Any, Optional


class AgentState(TypedDict, total=False):
    # —— 输入 ——
    file_id: str
    user_question: str

    # —— 提取 Agent ——
    raw_text: str
    tables: Dict[str, Any]          # 资产负债表/利润表/现金流量表
    extraction_ok: bool
    missing_keys: List[str]

    # —— 检索 Agent（含 Harness/Loop 控制，对应第六份）——
    retrieve_query: str              # 当前检索查询（被 quality_check 改写后更新）
    retrieval_chunks: List[Dict]    # [{content, source, score}]
    retrieval_empty: bool
    top_score: float                # 召回最高相似度（Harness 判断用）
    retrieve_retry_count: int       # 已重新检索次数
    max_retrieve_retry: int         # 最多重新检索 2 次（第六份）
    qc_route: str                   # quality_check 路由：ok / retry / reject

    # —— 计算 Agent ——
    metrics: Dict[str, Any]
    metric_anomalies: List[str]
    calc_check: bool

    # —— 预警 Agent ——
    warnings: List[str]
    final_report: str

    # —— 反思与控制 ——
    reflect_count: int
    max_reflect: int               # 默认 3
    pass_: bool
    retry_target: str
    route: str                     # local / llm / reject

    # —— 知识库改进建议 ——
    kb_improve_suggestions: List[str]

    # —— 可观测性 ——
    trace: List[Dict]              # [{node, input, output, error, ts}]


def new_state(file_id: str, user_question: str = "", max_reflect: int = 3) -> AgentState:
    return {
        "file_id": file_id,
        "user_question": user_question,
        "tables": {},
        "extraction_ok": False,
        "missing_keys": [],
        "retrieve_query": "",
        "retrieval_chunks": [],
        "retrieval_empty": False,
        "top_score": 0.0,
        "retrieve_retry_count": 0,
        "max_retrieve_retry": 2,
        "qc_route": "",
        "metrics": {},
        "metric_anomalies": [],
        "calc_check": False,
        "warnings": [],
        "final_report": "",
        "reflect_count": 0,
        "max_reflect": max_reflect,
        "pass_": False,
        "retry_target": "",
        "route": "",
        "kb_improve_suggestions": [],
        "trace": [],
    }
