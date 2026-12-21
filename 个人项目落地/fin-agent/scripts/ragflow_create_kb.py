# -*- coding: utf-8 -*-
"""Push cleaned md into RAGFlow: create dataset fin_D_clean, upload, parse, wait."""
import os, sys, time, httpx
from dotenv import load_dotenv

HERE = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(HERE, "..", ".env"))
BASE = os.getenv("RAGFLOW_BASE", "http://localhost:9380").rstrip("/")
KEY = os.getenv("RAGFLOW_KEY", "")
H = {"Authorization": f"Bearer {KEY}"}
NAME = sys.argv[1] if len(sys.argv) > 1 else "fin_D_clean"
# cleaned retrieval-version md (Chinese filename via unicode escapes to stay console-safe)
MD = os.path.join(HERE, "..", "data", "cleaned",
                  "\u8305\u53f0_2023_\u5e74\u62a5_\u68c0\u7d22\u7248.md")
MD = os.path.abspath(MD)
assert os.path.exists(MD), f"MD not found: {MD}"
print("MD:", MD, "size:", os.path.getsize(MD))

# 1) create dataset (chunk_token_num=1200 to align with fin_C)
r = httpx.post(BASE + "/api/v1/datasets", json={
    "name": NAME, "chunk_method": "naive",
    "parser_config": {"chunk_token_num": 1200}}, headers=H, timeout=60)
print("create:", r.status_code)
cj = r.json()
print("create resp:", cj)
did = (cj.get("data") or {}).get("id")
if not did:
    sys.exit("create failed")
print("dataset id:", did)

# 2) upload
with open(MD, "rb") as f:
    u = httpx.post(BASE + f"/api/v1/datasets/{did}/documents",
                   files={"file": ("maotai_2023_clean.md", f, "text/markdown")},
                   headers=H, timeout=300)
print("upload:", u.status_code)
uj = u.json()
print("upload resp:", uj)
docid = None
docs = uj.get("data") or []
if isinstance(docs, list) and docs:
    docid = docs[0].get("id") or docs[0].get("document_id")
if not docid:
    L = httpx.get(BASE + f"/api/v1/datasets/{did}/documents?page=1&page_size=10", headers=H, timeout=60)
    dl = (L.json().get("data", {}) or {}).get("docs", []) or []
    if dl:
        docid = dl[0].get("id")
print("document id:", docid)

# 3) trigger parse
if docid:
    p = httpx.post(BASE + f"/api/v1/datasets/{did}/chunks", json={"document_ids": [docid]}, headers=H, timeout=60)
    print("parse trigger:", p.status_code, p.json())

# 4) wait for progress >= 1.0
for i in range(120):
    L = httpx.get(BASE + f"/api/v1/datasets/{did}/documents?page=1&page_size=10", headers=H, timeout=60)
    docs = (L.json().get("data", {}) or {}).get("docs", []) or []
    prog = docs[0].get("progress") if docs else None
    run = docs[0].get("run") if docs else None
    print(f"wait[{i}] progress={prog} run={run}")
    if prog is not None and float(prog) >= 1.0:
        print("PARSE DONE")
        break
    time.sleep(15)
print("DONE dataset=", did, "doc=", docid)