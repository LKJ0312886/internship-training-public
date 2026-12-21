# -*- coding: utf-8 -*-
"""本地财务指标计算器（纯函数，不调用大模型，规避数字幻觉）。
对应需求第4点(快速核验)与第5点(严格校验)。"""
from typing import Dict, Any, Tuple, List


def _num(v) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return float("nan")


def gross_margin(tables: Dict[str, Any]) -> float:
    """毛利率 = (营业收入 - 营业成本) / 营业收入"""
    inc = tables.get("income", {})
    rev = _num(inc.get("营业收入"))
    cost = _num(inc.get("营业成本"))
    if rev == 0:
        return float("nan")
    return (rev - cost) / rev


def asset_liability_ratio(tables: Dict[str, Any]) -> float:
    """资产负债率 = 负债总额 / 资产总额"""
    bs = tables.get("balance", {})
    liab = _num(bs.get("负债合计"))
    asset = _num(bs.get("资产总计"))
    if asset == 0:
        return float("nan")
    return liab / asset


def current_ratio(tables: Dict[str, Any]) -> float:
    """流动比率 = 流动资产 / 流动负债"""
    bs = tables.get("balance", {})
    ca = _num(bs.get("流动资产合计"))
    cl = _num(bs.get("流动负债合计"))
    if cl == 0:
        return float("nan")
    return ca / cl


def net_profit_margin(tables: Dict[str, Any]) -> float:
    """销售净利率 = 净利润 / 营业收入"""
    inc = tables.get("income", {})
    net = _num(inc.get("净利润"))
    rev = _num(inc.get("营业收入"))
    if rev == 0:
        return float("nan")
    return net / rev


def compute_metrics(tables: Dict[str, Any]) -> Dict[str, Any]:
    """一次性计算所有指标。缺失数据返回 NaN。"""
    return {
        "毛利率": gross_margin(tables),
        "资产负债率": asset_liability_ratio(tables),
        "流动比率": current_ratio(tables),
        "销售净利率": net_profit_margin(tables),
    }


# 勾稽关系校验：资产总计 ≈ 负债合计 + 所有者权益合计
def cross_check(tables: Dict[str, Any]) -> Tuple[bool, List[str]]:
    bs = tables.get("balance", {})
    asset = _num(bs.get("资产总计"))
    liab = _num(bs.get("负债合计"))
    eq = _num(bs.get("所有者权益合计"))
    if any(map(lambda x: x != x, [asset, liab, eq])):  # 任一 NaN
        return False, ["勾稽校验数据缺失，无法核对"]
    diff = abs(asset - (liab + eq))
    tol = max(1.0, abs(asset) * 0.01)  # 1% 容差
    ok = diff <= tol
    return ok, ([] if ok else [f"勾稽不平: 资产{asset} ≠ 负债{liab}+权益{eq}，差{diff}"])


# 指标异常判定（可由配置注入阈值）
ANOMALY_RULES = {
    "资产负债率": (0.70, "资产负债率 > 70%，偿债风险偏高"),
    "流动比率": (1.0, "流动比率 < 1，短期偿债能力不足"),
}


def detect_anomalies(metrics: Dict[str, Any]) -> List[str]:
    out = []
    for k, (thr, msg) in ANOMALY_RULES.items():
        v = metrics.get(k)
        if v != v:  # NaN
            continue
        if k == "流动比率" and v < thr:
            out.append(msg)
        elif k == "资产负债率" and v > thr:
            out.append(msg)
    return out