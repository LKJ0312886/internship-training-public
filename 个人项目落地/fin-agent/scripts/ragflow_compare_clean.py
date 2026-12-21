# -*- coding: utf-8 -*-
"""Compare retrieval: fin_C (before-clean, original PDF) vs fin_D (after-clean, cleaned md).
Reuses QUESTIONS/retrieve/hit_at/top_score from ragflow_experiment.py (Chinese lives in
that already-UTF-8 file, so no console-encoding issues here)."""
import os, sys, json, httpx
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ragflow_experiment as exp

FIN_C = "27803d04840911f1b7f6e97ba72fdc8b"   # before clean (original PDF, chunk1200)
FIN_D = "dae7411685cc11f1a7693157a1435469"   # after clean (cleaned md, chunk1200)
params = {"similarity_threshold": 0.2, "vector_similarity_weight": 0.3}
qs = exp.QUESTIONS
nq = len(qs)

def run(dsid):
    rows = []
    for label, q, kws in qs:
        ch = exp.retrieve(dsid, q, params)
        rows.append({"label": label, "q": q, "kws": kws,
                     "top": round(exp.top_score(ch), 3),
                     "hit1": exp.hit_at(ch, kws, 1),
                     "hit3": exp.hit_at(ch, kws, 3),
                     "rec6": exp.hit_at(ch, kws, 6),
                     "rec12": exp.hit_at(ch, kws, 12),
                     "n": len(ch)})
    return rows

rc = run(FIN_C)
rd = run(FIN_D)
sc = {"hit1": sum(r["hit1"] for r in rc), "hit3": sum(r["hit3"] for r in rc),
      "rec6": sum(r["rec6"] for r in rc), "rec12": sum(r["rec12"] for r in rc),
      "avg_top": round(sum(r["top"] for r in rc)/nq, 3)}
sd = {"hit1": sum(r["hit1"] for r in rd), "hit3": sum(r["hit3"] for r in rd),
      "rec6": sum(r["rec6"] for r in rd), "rec12": sum(r["rec12"] for r in rd),
      "avg_top": round(sum(r["top"] for r in rd)/nq, 3)}

print("=== fin_C(before-clean) vs fin_D(after-clean)  N=%d ===" % nq)
print("fin_C: hit@1=%d hit@3=%d rec@6=%d rec@12=%d avg_top=%s" % (sc["hit1"],sc["hit3"],sc["rec6"],sc["rec12"],sc["avg_top"]))
print("fin_D: hit@1=%d hit@3=%d rec@6=%d rec@12=%d avg_top=%s" % (sd["hit1"],sd["hit3"],sd["rec6"],sd["rec12"],sd["avg_top"]))
print("\nper-question (idx label: C top/hit3/rec6 | D top/hit3/rec6):")
for i in range(nq):
    print("%2d %s : C %.3f/%d/%d | D %.3f/%d/%d" % (
        i+1, rc[i]["label"], rc[i]["top"], rc[i]["hit3"], rc[i]["rec6"],
        rd[i]["top"], rd[i]["hit3"], rd[i]["rec6"]))

# write JSON for the doc step
out = {"nq": nq, "fin_C": {"summary": sc, "per": rc}, "fin_D": {"summary": sd, "per": rd},
       "ids": {"fin_C": FIN_C, "fin_D": FIN_D},
       "chunk_count": {"fin_C": 280, "fin_D": 255},
       "params": params}
jp = os.path.join(HERE, "ragflow_config", "clean_compare.json")
os.makedirs(os.path.dirname(jp), exist_ok=True)
open(jp, "w", encoding="utf-8").write(json.dumps(out, ensure_ascii=False, indent=2))
print("\njson ->", jp)