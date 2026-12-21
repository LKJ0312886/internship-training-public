# -*- coding: utf-8 -*-
"""LangGraph 编排：节点 + 边 + 条件边 + 停止条件。
对应 docs/多智能体系统设计文档.md 第六节，并落实第六份 Harness/Loop 限制：
  - retrieve 后接 quality_check（Harness）按 top_score 判断：低于阈值且可重试→改写查询回跳检索(Loop)；超过重试上限→拒答/教师审核
  - reflect 检测「答案无引用」→回跳检索；calc 不通过→回跳 calc；超过 max_reflect→拒答兜底
一句话：LangGraph 搭路，Harness 判断，Loop 回跳，LLM 辅助。"""
from dotenv import load_dotenv, find_dotenv
load_dotenv(find_dotenv())

from langgraph.graph import StateGraph, START, END
from state.state import AgentState
from agents.extract_agent import extract_agent
from agents.retrieve_agent import retrieve_agent, score_threshold
from agents.calc_agent import calc_agent
from agents.warn_agent import warn_agent
from agents.reflect_agent import reflect_agent
from agents.kb_improve_agent import kb_improve_agent


def reject_node(state: AgentState) -> dict:
    """失败兜底：多次检索/反思失败后拒答或教师审核（第六份）。"""
    reason = "检索质量不足或数据缺失，无法给出可靠结论（建议教师审核）"
    return {"final_report": reason, "warnings": [], "route": "reject",
            "trace": state.get("trace", []) + [{"node": "reject", "reason": reason}]}


def quality_check(state: AgentState) -> dict:
    """Harness 控制点（第六份）：按 top_score 判断检索质量，决定 ok / retry(Loop) / reject。
    - top_score < 阈值 且 已重试 < 2 → 改写查询，回跳检索（Loop）
    - top_score < 阈值 且 已重试 >= 2 → 兜底拒答/教师审核
    - top_score >= 阈值 → 通过，进入计算"""
    threshold = score_threshold()
    top = state.get("top_score", 0.0)
    retry = state.get("retrieve_retry_count", 0)
    max_retry = state.get("max_retrieve_retry", 2)
    if top < threshold:
        if retry < max_retry:
            # Loop：改写查询后回跳检索
            from tools.query_rewrite import rewrite_query
            new_q = rewrite_query(state)
            return {"retrieve_retry_count": retry + 1, "retrieve_query": new_q, "qc_route": "retry",
                    "trace": state.get("trace", []) + [{"node": "quality_check", "top_score": round(top, 3),
                        "threshold": threshold, "route": "retry", "retry": retry + 1}]}
        # 兜底
        return {"qc_route": "reject",
                "trace": state.get("trace", []) + [{"node": "quality_check", "top_score": round(top, 3),
                    "threshold": threshold, "route": "reject", "retry": retry}]}
    return {"qc_route": "ok",
            "trace": state.get("trace", []) + [{"node": "quality_check", "top_score": round(top, 3),
                "threshold": threshold, "route": "ok"}]}


def after_extract(state: AgentState) -> str:
    if not state.get("extraction_ok") or state.get("missing_keys"):
        return "reject"
    return "retrieve"


def after_quality_check(state: AgentState) -> str:
    return state.get("qc_route", "ok")   # ok / retry / reject


def after_reflect(state: AgentState) -> str:
    if state.get("pass_"):
        return "kb_improve"
    if state.get("reflect_count", 0) >= state.get("max_reflect", 3):
        return "reject"   # 超过反思上限 → 兜底拒答/教师审核
    rt = state.get("retry_target", "calc")
    return "retrieve" if rt == "retrieve" else "calc"


def build_graph():
    g = StateGraph(AgentState)
    g.add_node("extract", extract_agent)
    g.add_node("retrieve", retrieve_agent)
    g.add_node("quality_check", quality_check)     # Harness
    g.add_node("calc", calc_agent)
    g.add_node("warn", warn_agent)
    g.add_node("reflect", reflect_agent)
    g.add_node("kb_improve", kb_improve_agent)
    g.add_node("reject", reject_node)
    g.add_edge(START, "extract")
    g.add_conditional_edges("extract", after_extract, {"reject": "reject", "retrieve": "retrieve"})
    g.add_edge("retrieve", "quality_check")
    # Harness 后三分支：retry→回跳 retrieve(Loop) / ok→calc / reject→兜底
    g.add_conditional_edges("quality_check", after_quality_check,
                            {"retry": "retrieve", "ok": "calc", "reject": "reject"})
    g.add_edge("calc", "warn")
    g.add_edge("warn", "reflect")
    # reflect 后四分支：通过→kb_improve / 无引用→retrieve / calc不通过→calc / 超上限→reject
    g.add_conditional_edges("reflect", after_reflect,
                            {"kb_improve": "kb_improve", "retrieve": "retrieve",
                             "calc": "calc", "reject": "reject"})
    g.add_edge("kb_improve", END)
    g.add_edge("reject", END)
    return g.compile()


if __name__ == "__main__":
    import os
    from state.state import new_state
    app = build_graph()
    cfg = {"recursion_limit": 60}
    # 自测1：提取失败路径(应走 reject)，不触发大模型
    os.environ["FIN_EXCEL_PATH"] = "data/processed/__not_exist__.xlsx"
    r = app.invoke(new_state("test_reject"), config=cfg)
    print("[reject-path] route:", r.get("route"), "| report:", (r.get("final_report") or "")[:60])
    print("[reject-path] nodes:", [t.get("node") for t in r.get("trace", [])])
