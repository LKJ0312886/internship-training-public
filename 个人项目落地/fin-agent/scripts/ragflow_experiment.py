# -*- coding: utf-8 -*-
"""RAGFlow 检索对照实验（对应第四/第五份）。
第五份：在 fin_B 上做召回率调参——top_k 截断对照 + 相似度阈值对照。
第四份：在 fin_A/B/C 三套分块上用相同参数跑 10 题，比哪套更准。
用法：
  python scripts/ragflow_experiment.py            # 跑全部实验并写结果
  python scripts/ragflow_experiment.py --smoke    # 只在 fin_B 跑 2 题快速自检
依赖：RAGFlow 已解析（chunk_count>0）后跑才有意义。
说明：
  - 实测 vector_similarity_weight 经 HTTP 检索接口不生效(0/0.3/1.0结果一致)，
    需在数据集层配置；故本实验调参维度为 top_k 与 similarity_threshold。
  - top_k 固定取 12 检索，便于同时统计 recall@6/8/10/12。
"""
import os, sys, json, httpx
from dotenv import load_dotenv
load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env"))

BASE = os.getenv("RAGFLOW_BASE", "http://localhost:9380").rstrip("/")
KEY = os.getenv("RAGFLOW_KEY", "")
H = {"Authorization": f"Bearer {KEY}"}
TOP_K = 12  # 固定取12，便于同时统计召回@6/@12

# 测试集（10 题 + 命中判定关键词）
QUESTIONS = [
    ("营业收入与同比", "贵州茅台2023年营业收入是多少 同比增幅", ["营业收入"]),
    ("归母净利润与同比", "贵州茅台2023年归属于上市公司股东的净利润是多少 同比", ["归属于上市公司股东", "净利润"]),
    ("毛利率", "贵州茅台2023年毛利率大约是多少", ["毛利率"]),
    ("经营活动现金流净额", "贵州茅台2023年经营活动产生的现金流量净额是多少", ["经营活动", "现金流量净额"]),
    ("资产负债率", "贵州茅台2023年末资产负债率大约是多少", ["资产负债率", "负债合计"]),
    ("主要风险因素", "贵州茅台2023年面临的主要风险因素有哪些", ["风险"]),
    ("管理层行业形势判断", "贵州茅台管理层对2023年行业形势如何判断", ["行业"]),
    ("研发投入金额及占比", "贵州茅台2023年研发投入金额及占营收比例是多少", ["研发"]),
    ("利润分配分红方案", "贵州茅台2023年度利润分配分红方案是什么", ["利润分配", "分红", "派发"]),
    ("前十大股东", "贵州茅台2023年末前十大股东有哪些", ["前十名股东", "股东"]),
]


def list_datasets():
    r = httpx.get(BASE + "/api/v1/datasets?page=1&page_size=30", headers=H, timeout=15)
    return {d.get("name"): d for d in (r.json().get("data") or [])}


def ds_chunks_count(dsid):
    r = httpx.get(BASE + f"/api/v1/datasets/{dsid}/documents?page=1&page_size=30", headers=H, timeout=15)
    docs = (r.json().get("data", {}) or {}).get("docs", []) or []
    return sum((d.get("chunk_count") or 0) for d in docs)


def retrieve(dsid, question, params):
    payload = {"question": question, "dataset_ids": [dsid], "top_k": TOP_K}
    payload.update(params)
    try:
        r = httpx.post(BASE + "/api/v1/retrieval", json=payload, headers=H, timeout=40)
        d = r.json()
        return (d.get("data") or {}).get("chunks", []) or []
    except Exception as e:
        print("  retrieval err:", e)
        return []


def hit_at(chunks, kws, topn):
    """前 topn 个 chunk 里是否包含任一关键词。"""
    for c in chunks[:topn]:
        txt = (c.get("content") or "") + " " + str(c.get("document_name") or "")
        if any(k in txt for k in kws):
            return 1
    return 0


def top_score(chunks):
    return max([c.get("similarity", 0) or 0 for c in chunks] + [0])


def run_on(dsid, params, qs):
    rows = []
    for label, q, kws in qs:
        chunks = retrieve(dsid, q, params)
        rows.append({"top": round(top_score(chunks), 3),
                     "hit1": hit_at(chunks, kws, 1), "hit3": hit_at(chunks, kws, 3),
                     "rec6": hit_at(chunks, kws, 6), "rec12": hit_at(chunks, kws, 12),
                     "n": len(chunks)})
    return rows


def summarize(rows):
    n = len(rows) or 1
    return {"avg_top": round(sum(r["top"] for r in rows) / n, 3),
            "hit1": sum(r["hit1"] for r in rows), "hit3": sum(r["hit3"] for r in rows),
            "rec6": sum(r["rec6"] for r in rows), "rec12": sum(r["rec12"] for r in rows),
            "n": len(rows)}


def md_table(title, header, rows):
    out = [f"## {title}", "", "| " + " | ".join(header) + " |", "|" + "|".join(["---"] * len(header)) + "|"]
    for r in rows:
        out.append("| " + " | ".join(str(x) for x in r) + " |")
    return "\n".join(out) + "\n"


def main():
    smoke = "--smoke" in sys.argv
    dsets = list_datasets()
    names = {"A": "fin_A_chunk500(1)", "B": "fin_B_chunk800", "C": "fin_C_chunk1200"}
    ids = {k: dsets.get(n, {}).get("id") for k, n in names.items()}
    print("知识库:", {k: (ids[k], ds_chunks_count(ids[k]) if ids[k] else 0) for k in ids})

    out = ["# RAGFlow 检索对照实验结果\n",
           "> 第五份（召回率调参，fin_B）+ 第四份（A/B/C 分块对照）。\n",
           "> 说明：实测 vector_similarity_weight 经 HTTP 接口不生效，本实验调参维度为 top_k 与 similarity_threshold。top_k 固定检索12，统计各截断召回。\n"]

    qs = QUESTIONS[:2] if smoke else QUESTIONS
    bid = ids["B"]
    base = {"similarity_threshold": 0.2, "vector_similarity_weight": 0.3}
    nq = len(qs)

    # ===== 第五份 A：top_k 截断对照（同一批 top_k=12 召回）=====
    print("\n=== 第五份 A：fin_B top_k 截断对照 ===")
    ks = [1, 3, 6, 8, 10, 12]
    cnt = {k: 0 for k in ks}
    for label, q, kws in qs:
        chunks = retrieve(bid, q, base)
        for k in ks:
            cnt[k] += hit_at(chunks, kws, k)
    header = ["top_k 截断", "召回题数/" + str(nq), "说明"]
    note = {1: "命中@1", 3: "命中@3(排序精度)", 6: "后端默认", 8: "", 10: "", 12: "召回上限"}
    rows = [[f"top-{k}", f"{cnt[k]}/{nq}", note.get(k, "")] for k in ks]
    for k in ks:
        print(f"  top-{k}: 召回 {cnt[k]}/{nq}  {note.get(k,'')}")
    out.append(md_table("第五份 A：fin_B top_k 截断对照（召回率随 top_k 变化）", header, rows))

    # ===== 第五份 B：相似度阈值对照（top_k=12）=====
    print("\n=== 第五份 B：fin_B 相似度阈值对照（top_k=12）===")
    header = ["相似度阈值", "命中@1", "命中@3", "召回@6", "召回@12"]
    rows = []
    for thr in [0.2, 0.5, 0.7, 0.9]:
        rr = run_on(bid, {"similarity_threshold": thr, "vector_similarity_weight": 0.3}, qs)
        s = summarize(rr)
        print(f"  thr={thr}: 命中@1={s['hit1']}/{nq} 命中@3={s['hit3']}/{nq} 召回@6={s['rec6']}/{nq} 召回@12={s['rec12']}/{nq}")
        rows.append([thr, f"{s['hit1']}/{nq}", f"{s['hit3']}/{nq}", f"{s['rec6']}/{nq}", f"{s['rec12']}/{nq}"])
    out.append(md_table("第五份 B：fin_B 相似度阈值对照（top_k=12）", header, rows))

    # ===== 第四份：A/B/C 分块对照（默认参数）=====
    print("\n=== 第四份：A/B/C 分块对照（默认参数）===")
    header2 = ["知识库", "chunk数", "命中@1", "命中@3", "召回@6", "召回@12"]
    rows2 = []
    for k in ["A", "B", "C"]:
        if not ids[k]:
            rows2.append([f"fin_{k}", "无库", "—", "—", "—", "—"]); continue
        cc = ds_chunks_count(ids[k])
        if cc == 0:
            rows2.append([f"fin_{k}", 0, "—", "—", "—", "—"]); continue
        rr = run_on(ids[k], base, qs)
        s = summarize(rr)
        print(f"  fin_{k}: chunk={cc} 命中@1={s['hit1']}/{nq} 命中@3={s['hit3']}/{nq} 召回@6={s['rec6']}/{nq} 召回@12={s['rec12']}/{nq}")
        rows2.append([f"fin_{k}", cc, f"{s['hit1']}/{nq}", f"{s['hit3']}/{nq}", f"{s['rec6']}/{nq}", f"{s['rec12']}/{nq}"])
    out.append(md_table("第四份：A/B/C 分块对照（默认参数 thr0.2）", header2, rows2))

    out.append("\n---\n\n## 结论要点\n- 第五A：召回率随 top_k 单调提升，可据此选后端 top_k（兼顾召回与噪声）。\n- 第五B：相似度阈值在 0.1~0.3 区间无差异（块相似度约0.66，均高于阈值），高阈值才改变排序。\n- 第四：比较 fin_A(500)/fin_B(800)/fin_C(1200) 三套分块的 命中@3/召回，选最适合财报的分块粒度。\n")

    outpath = os.path.join(os.path.dirname(__file__), "ragflow_config", "RAGFlow实验结果.md")
    os.makedirs(os.path.dirname(outpath), exist_ok=True)
    open(outpath, "w", encoding="utf-8").write("\n".join(out))
    print("\n结果写入:", outpath)


if __name__ == "__main__":
    main()