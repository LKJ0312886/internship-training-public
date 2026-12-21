# -*- coding: utf-8 -*-
"""预警 Agent：综合指标+检索，生成风险预警与可读报告（二次包装）。权限：生成文本。"""
import os
import json
import re
from state.state import AgentState
from openai import OpenAI

client = OpenAI(api_key=os.getenv("DEEPSEEK_API_KEY", "sk-xxx"),
                base_url=os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1"))
# Default chat model: DeepSeek official deepseek-v4-pro (override via DEEPSEEK_CHAT_MODEL)
MODEL = os.getenv("DEEPSEEK_CHAT_MODEL", "deepseek-v4-pro")


def _extract_json(text):
    """从大模型输出中稳健提取 JSON 对象：处理 ```json 代码块、前后多余文字等。"""
    if not text:
        return None
    s = text.strip()
    if s.startswith("```"):
        s = re.sub(r"^```(?:json)?\s*", "", s)
        s = re.sub(r"\s*```$", "", s)
        s = s.strip()
    try:
        return json.loads(s)
    except Exception:
        pass
    start = s.find("{")
    if start == -1:
        return None
    depth = 0
    for i in range(start, len(s)):
        if s[i] == "{":
            depth += 1
        elif s[i] == "}":
            depth -= 1
            if depth == 0:
                try:
                    return json.loads(s[start:i + 1])
                except Exception:
                    return None
    return None


def _extract_summary(report):
    """模型未填 warnings 时，从报告正文提取要点作为兜底。"""
    if not report:
        return []
    pts = re.findall(r'(?:^|\n)\s*(?:#{1,4}\s*)?(?:\d+[\.、]|[一二三四五六七八九十]+、)\s*([^\n]{4,80})', report)
    if pts:
        return [p.strip().rstrip('。') for p in pts[:6]]
    sents = re.split(r'[。！？\n]', report)
    sents = [s.strip() for s in sents if len(s.strip()) > 8]
    return sents[:5]


def warn_agent(state: AgentState) -> dict:
    metrics = state.get("metrics", {})
    anomalies = state.get("metric_anomalies", [])
    chunks = state.get("retrieval_chunks", [])
    empty = state.get("retrieval_empty", False)
    sources = "\n".join(f"- {c['source']}: {c['content'][:120]}" for c in chunks[:5])
    prompt = (
        "你是财报分析助手。根据以下指标与检索到的年报佐证，生成面向普通用户的风险预警与分析报告。\n"
        f"指标：{metrics}\n异常：{anomalies}\n检索佐证：{sources or '（无，未找到年报佐证）'}\n\n"
        "严格按 JSON 输出（不要输出 JSON 以外的任何文字）：\n"
        '{"warnings":["风险预警要点1","风险预警要点2","风险预警要点3"],"final_report":"详细分析报告正文"}\n'
        "要求：warnings 为 3-6 条风险预警，每条一句话概括关键风险点，必须非空且至少 3 条；"
        "final_report 为详细分析报告，含指标解读、风险分析、结论建议。"
        + ("检索为空，不得编造来源。" if empty else "每条结论标注来源（如：来源：年报第X页）。")
    )
    try:
        r = client.chat.completions.create(model=MODEL, messages=[{"role": "user", "content": prompt}],
                                            temperature=0.2)
        content = r.choices[0].message.content or ""
        data = _extract_json(content)
        if data is not None:
            warnings = data.get("warnings", []) or []
            final_report = data.get("final_report", "") or ""
            if not warnings:
                warnings = _extract_summary(final_report) or anomalies
            return {"warnings": warnings, "final_report": final_report,
                    "trace": state.get("trace", []) + [{"node": "warn", "empty": empty, "warns": len(warnings)}]}
        # 模型可用但未输出标准 JSON：用原文兜底
        warnings = _extract_summary(content) or anomalies
        return {"warnings": warnings, "final_report": content or f"指标：{metrics}",
                "trace": state.get("trace", []) + [{"node": "warn", "empty": empty, "note": "raw_text_fallback"}]}
    except Exception as e:
        return {"warnings": anomalies, "final_report": f"指标：{metrics}（模型不可用）",
                "trace": state.get("trace", []) + [{"node": "warn", "error": str(e)}]}