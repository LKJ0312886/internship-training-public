# -*- coding: utf-8 -*-
"""生成分析概览标题：直切报告内容（从问题提炼主题），简短、无多余符号。"""
import re


def _clean(s):
    s = s.replace("？", "").replace("?", "").replace("*", "").replace("`", "")
    s = re.sub(r"\s+", "", s)
    return s.strip("，。、, . ")


def build_title(question, report, metrics):
    topic = (question or "").strip()
    topic = re.sub(r"贵州茅台|茅台", "", topic)
    topic = re.sub(r"20\d{2}\s*年(度)?", "", topic)
    topic = re.sub(r"(是多少|是什么|有哪些|怎么样|如何|呢|大概|大约|请问|分析|财务报表|的风险|给出风险预警与建议|风险预警与建议|请|帮)", "", topic)
    topic = _clean(topic)
    if not topic:
        if report:
            for ln in report.splitlines():
                ln = ln.strip().lstrip("#").strip()
                ln = re.sub(r"贵州茅台|茅台|20\d{2}\s*年(度)?", "", ln)
                ln = _clean(ln)
                if ln:
                    topic = ln
                    break
        if not topic:
            topic = "综合财报分析"
    if len(topic) > 14:
        first = re.split(r"[，。；,;]", topic)[0]
        topic = first if first else topic
        if len(topic) > 14:
            topic = topic[:14]
        topic = topic.rstrip("，。、, . ")
    return topic


if __name__ == "__main__":
    for q in [
        "贵州茅台2023年营业收入是多少？同比增幅是多少？",
        "贵州茅台2023年度利润分配分红方案是什么",
        "分析贵州茅台2023年财务报表的风险，给出风险预警与建议",
        "贵州茅台2023年毛利率大约是多少",
    ]:
        print(repr(build_title(q, "## 贵州茅台2023年度财报风险预警与分析报告\n\n### 一、核心指标", {"毛利率": 0.92})))