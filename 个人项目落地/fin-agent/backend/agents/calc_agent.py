# -*- coding: utf-8 -*-
"""计算 Agent：本地公式计算 + 勾稽校验 + 异常判定。禁止调用大模型算数字。"""
from state.state import AgentState
from tools.calculator import compute_metrics, cross_check, detect_anomalies


def calc_agent(state: AgentState) -> dict:
    tables = state.get("tables", {})
    metrics = compute_metrics(tables)
    ok, errs = cross_check(tables)
    anomalies = detect_anomalies(metrics)
    route = "local" if ok else "llm"  # 勾稽不平则标记走大模型复核
    return {"metrics": metrics, "calc_check": ok,
            "metric_anomalies": anomalies, "route": route,
            "trace": state.get("trace", []) + [{"node": "calc", "ok": ok}]}