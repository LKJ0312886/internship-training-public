# -*- coding: utf-8 -*-
"""反思 Agent：校验一致性 + 引用完整性，决定通过/重试。控制流（第六份 Loop）。
  - calc 不通过 → 回跳 calc
  - 答案无引用(有检索内容却无来源标注) → 回跳 retrieve
  - 超过 max_reflect → 交 graph 兜底拒答/教师审核"""
import re
from state.state import AgentState


def _has_citation(report: str) -> bool:
    if not report:
        return False
    if "来源" in report:
        return True
    if re.search(r"第\s*\d+\s*页", report):
        return True
    return False


def reflect_agent(state: AgentState) -> dict:
    count = state.get("reflect_count", 0) + 1
    max_reflect = state.get("max_reflect", 3)
    calc_ok = state.get("calc_check", False) and bool(state.get("metrics"))
    report = state.get("final_report", "")
    empty = state.get("retrieval_empty", False)
    has_cite = _has_citation(report)

    if count >= max_reflect:
        # 超上限，交 graph 兜底
        return {"reflect_count": count, "pass_": False, "retry_target": "",
                "trace": state.get("trace", []) + [{"node": "reflect", "pass": False,
                    "count": count, "calc_ok": calc_ok, "has_cite": has_cite, "retry": "over_limit"}]}
    if not calc_ok:
        return {"reflect_count": count, "pass_": False, "retry_target": "calc",
                "trace": state.get("trace", []) + [{"node": "reflect", "pass": False,
                    "count": count, "calc_ok": calc_ok, "has_cite": has_cite, "retry": "calc"}]}
    if (not empty) and (not has_cite):
        # 答案无引用：确有检索内容却无来源标注 → 回跳 retrieve
        return {"reflect_count": count, "pass_": False, "retry_target": "retrieve",
                "trace": state.get("trace", []) + [{"node": "reflect", "pass": False,
                    "count": count, "calc_ok": calc_ok, "has_cite": has_cite, "retry": "retrieve"}]}
    # calc 自洽 + (检索为空或已带引用) → 通过
    return {"reflect_count": count, "pass_": True, "retry_target": "",
            "trace": state.get("trace", []) + [{"node": "reflect", "pass": True,
                "count": count, "calc_ok": calc_ok, "has_cite": has_cite, "retry": ""}]}
