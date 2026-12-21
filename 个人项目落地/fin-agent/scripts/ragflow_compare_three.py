# -*- coding: utf-8 -*-
"""3-way retrieval comparison: fin_C (raw PDF) vs fin_D (cleaned md) vs fin_E (cleaned md + 三大报表 structured).
Reuses QUESTIONS/retrieve/hit_at/top_score from ragflow_experiment.py."""
import os, sys, json
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ragflow_experiment as exp

KBS = [
    ("fin_C", "27803d04840911f1b7f6e97ba72fdc8b", 280),  # raw PDF chunk1200
    ("fin_D", "dae7411685cc11f1a7693157a1435469", 255),  # cleaned md
    ("fin_E", "0c71274a85d411f1a7693157a1435469", 259),  # cleaned md + 三大报表 structured
]
params = {"similarity_threshold": 0.2, "vector_similarity_weight": 0.3}
qs = exp.QUESTIONS
nq = len(qs)

def run(dsid):
    out = []
    for label, q, kws in qs:
        ch = exp.retrieve(dsid, q, params)
        out.append({"label": label, "top": round(exp.top_score(ch), 3),
                    "hit1": exp.hit_at(ch, kws, 1), "hit3": exp.hit_at(ch, kws, 3),
                    "rec6": exp.hit_at(ch, kws, 6), "rec12": exp.hit_at(ch, kws, 12)})
    return out

res = {name: run(did) for name, did, _ in KBS}
summ = {}
for name, rows in res.items():
    summ[name] = {"hit1": sum(r["hit1"] for r in rows), "hit3": sum(r["hit3"] for r in rows),
                  "rec6": sum(r["rec6"] for r in rows), "rec12": sum(r["rec12"] for r in rows),
                  "avg_top": round(sum(r["top"] for r in rows)/nq, 3)}

print("=== 3-way comparison N=%d (thr=0.2, top_k=12) ===" % nq)
print("%-7s %5s %5s %5s %5s %7s" % ("KB", "hit@1", "hit@3", "rec@6", "rec@12", "avg_top"))
for name, _, cc in KBS:
    s = summ[name]
    print("%-7s %4d/%d %4d/%d %4d/%d %4d/%d %7s  (chunks=%d)" % (
        name, s["hit1"], nq, s["hit3"], nq, s["rec6"], nq, s["rec12"], nq, s["avg_top"], cc))

print("\nper-question (label): C hit3/rec6 | D hit3/rec6 | E hit3/rec6")
for i in range(nq):
    lab = res["fin_C"][i]["label"]
    print("%2d %-14s : C %d/%d | D %d/%d | E %d/%d" % (
        i+1, lab, res["fin_C"][i]["hit3"], res["fin_C"][i]["rec6"],
        res["fin_D"][i]["hit3"], res["fin_D"][i]["rec6"],
        res["fin_E"][i]["hit3"], res["fin_E"][i]["rec6"]))

json.dump({"nq": nq, "summ": summ, "per": res}, open(os.path.join(HERE, "ragflow_config", "three_way_compare.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)
print("\njson -> scripts/ragflow_config/three_way_compare.json")