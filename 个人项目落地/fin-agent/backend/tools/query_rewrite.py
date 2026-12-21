# -*- coding: utf-8 -*-
"""查询改写（对应第六份「LLM 辅助改写检索问题」，受重试次数限制）。
优先用 DeepSeek 官方改写，失败则回退关键词扩展。LLM 不放飞：只产出查询词。"""
import os
import re

DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY", "")
DEEPSEEK_BASE_URL = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1")
DEEPSEEK_CHAT_MODEL = os.getenv("DEEPSEEK_CHAT_MODEL", "deepseek-v4-pro")

# 关键词扩展兜底（与 text_retriever 的同义词保持一致）
SYN = {
    "毛利率": ["毛利率", "营业收入", "营业成本", "毛利"],
    "资产负债率": ["资产负债率", "负债合计", "资产总计"],
    "流动比率": ["流动比率", "流动资产", "流动负债"],
    "销售净利率": ["销售净利率", "净利润", "净利率"],
    "现金流": ["经营活动", "现金流量净额", "现金流量表"],
    "风险": ["风险", "信用风险", "流动性风险", "市场风险"],
}


def _llm_rewrite(query: str) -> str:
    if not DEEPSEEK_API_KEY or DEEPSEEK_API_KEY.startswith("sk-xxx"):
        return ""
    try:
        from openai import OpenAI
        client = OpenAI(api_key=DEEPSEEK_API_KEY, base_url=DEEPSEEK_BASE_URL)
        r = client.chat.completions.create(
            model=DEEPSEEK_CHAT_MODEL,
            messages=[{"role": "user", "content":
                "把下面检索查询改写得更适合关键词检索，只输出改写后的查询词（中文，空格分隔关键词），不要解释、不要标点：\n" + query}],
            temperature=0.3, max_tokens=80)
        t = (r.choices[0].message.content or "").strip()
        t = re.sub(r"[\n。；;，,]+", " ", t)
        return t[:200]
    except Exception:
        return ""


def rewrite_query(state) -> str:
    """Harness 调用：改写检索查询。LLM 优先，失败回退关键词扩展。"""
    base = state.get("retrieve_query") or state.get("user_question") or ""
    if not base:
        metrics = state.get("metrics", {})
        base = "财务指标 年报 解释 " + " ".join(metrics.keys())
    # 1) LLM 改写
    t = _llm_rewrite(base)
    if t and len(t) >= 4:
        return t
    # 2) 兜底：同义词扩展
    extra = set()
    for k, syns in SYN.items():
        if k in base:
            extra.update(syns)
    expansion = " ".join(sorted(extra))
    return (base + " " + expansion).strip()
