# -*- coding: utf-8 -*-
"""年报全文文本检索（方案②，不依赖 embedding / RAGFlow）。
jieba 分词 + TF-IDF + 余弦相似度；按段落切分、高频通用词降权、查询扩展、同页去重。"""
import os
import json
import re

REPORT_JSON = os.getenv("ANNUAL_REPORT_JSON", "data/processed/茅台_2023_年报全文.json")

# 高频通用词（降权），jieba 切分后按词过滤
STOP_WORDS = {"贵州", "茅台", "公司", "有限", "股份", "集团", "报告", "年度",
              "适用", "不适用", "本期", "上期", "增减", "同比", "说明", "情况", "数据"}

# 指标同义词
SYN = {
    "毛利率": ["毛利率", "营业收入", "营业成本", "毛利"],
    "资产负债率": ["资产负债率", "负债", "资产", "负债合计", "资产总计"],
    "流动比率": ["流动比率", "流动资产", "流动负债"],
    "销售净利率": ["销售净利率", "净利润", "净利率"],
}

# 章节/问题关键词扩展（提升对应章节召回）
SECTION_KW = {
    "营业收入": ["营业收入", "营业总收入", "主要会计数据", "经营情况"],
    "净利润": ["净利润", "归属于上市公司股东", "主要会计数据"],
    "毛利率": ["毛利率", "主要财务指标", "利润表"],
    "现金流": ["经营活动", "现金流量", "现金流量净额", "现金流量表"],
    "资产负债率": ["资产负债表", "资产总计", "负债合计"],
    "风险": ["风险", "信用风险", "流动性风险", "市场风险", "可能面对"],
    "行业": ["行业", "行业情况", "管理层讨论", "经营情况"],
    "研发": ["研发", "研发投入", "研发费用"],
    "分红": ["利润分配", "分红", "股利", "分配方案"],
    "股东": ["股东", "前十名股东", "股东情况", "前十大股东"],
}

_vec = None
_X = None
_chunks = None


def _split_paragraphs(text, page):
    """按空行/长换行把一页切成多段，每段带页码。"""
    paras = re.split(r"\n\s*\n", text)
    out = []
    for p in paras:
        p = re.sub(r"\s+", " ", p).strip()
        if len(p) >= 20:
            out.append({"page": page, "content": p})
    return out


def _build_index():
    global _vec, _X, _chunks
    if _vec is None:
        import jieba
        from sklearn.feature_extraction.text import TfidfVectorizer
        with open(REPORT_JSON, encoding="utf-8") as f:
            pages = json.load(f)
        _chunks = []
        for p in pages:
            _chunks.extend(_split_paragraphs(p["text"], p["page"]))
        docs = [" ".join(jieba.cut(c["content"])) for c in _chunks]
        _vec = TfidfVectorizer(max_df=0.3, min_df=1, stop_words=list(STOP_WORDS),
                               tokenizer=lambda x: x.split(), token_pattern=None)
        _X = _vec.fit_transform(docs)
    return _vec, _X, _chunks


def _expand_query(query):
    """指标同义词 + 章节关键词扩展。"""
    kws = set()
    for k, syns in SYN.items():
        if k in query:
            kws.update(syns)
    for k, syns in SECTION_KW.items():
        if k in query:
            kws.update(syns)
    return kws


def retrieve_text(query, top_k=5):
    import jieba
    from sklearn.metrics.pairwise import cosine_similarity
    vec, X, chunks = _build_index()
    extra = _expand_query(query or "")
    q_text = (query or "") + " " + " ".join(extra)
    q = " ".join(jieba.cut(q_text))
    qvec = vec.transform([q])
    scores = cosine_similarity(qvec, X)[0]
    idx = scores.argsort()[::-1][:top_k * 3]
    out = []
    seen_pages = set()
    for i in idx:
        if scores[i] <= 0:
            continue
        c = chunks[i]
        if c["page"] in seen_pages and len(out) >= 3:
            continue
        out.append({"content": c["content"][:600],
                    "source": f"茅台2023年报第{c['page']}页", "score": float(scores[i])})
        seen_pages.add(c["page"])
        if len(out) >= top_k:
            break
    return out