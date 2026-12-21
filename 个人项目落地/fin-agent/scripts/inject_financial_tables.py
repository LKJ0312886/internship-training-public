# -*- coding: utf-8 -*-
"""② 方案B 落地：把三大报表结构化注入清洗产物。

背景：clean_multimodal.py 用 pdfplumber 默认(lines)策略只抓到 4 个带边框小表，
漏掉三大报表。纯 text 策略在茅台双栏并排版报表上拼不回去（左半只抓项目名、
右半只抓数字，行不对齐，见 _exp_tables.py 验证）。而已有的
data/processed/<name>_合并三大报表.xlsx 是干净完整的精确结构化产物
（项目/附注/2023/2022）。故方案B 采用：定位报表页码 + 以 xlsx 为结构化来源，
注入 tables.json / <src>.md / <src>_检索版.md，使知识库含三大报表结构化表。

幂等：重复运行会先剔除已有"## 附：三大报表结构化"段再重写，不重复堆积。
"""
import os, json, glob, re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = "\u8305\u53f0_2023_\u5e74\u62a5"                       # 茅台_2023_年报
XLSX = ROOT / "data" / "processed" / "\u8305\u53f0_2023_\u5408\u5e76\u4e09\u5927\u62a5\u8868.xlsx"  # 茅台_2023_合并三大报表.xlsx
PDF_GLOB = str(ROOT / "data" / "raw" / "**" / "*.pdf")
CLEANED = ROOT / "data" / "cleaned"
MD = CLEANED / f"{SRC}.md"
RET = CLEANED / f"{SRC}_\u68c0\u7d22\u7248.md"               # _检索版.md
TBL = CLEANED / f"{SRC}.tables.json"
MARK = "## \u9644\uff1a\u4e09\u5927\u62a5\u8868\u7ed3\u6784\u5316"   # ## 附：三大报表结构化

# (key, sheet-name substring, page-localization signals)
STMTS = [
  ("BAL",  "\u8d44\u4ea7\u8d1f\u503a\u8868", ["\u8d27\u5e01\u8d44\u91d1", "\u8d44\u4ea7\u603b\u8ba1", "\u6d41\u52a8\u8d44\u4ea7"]),      # 资产负债表 / 货币资金/资产总计/流动资产
  ("INC",  "\u5229\u6da6\u8868",           ["\u8425\u4e1a\u603b\u6536\u5165", "\u8425\u4e1a\u5229\u6da6", "\u5229\u6da6\u603b\u989d"]),   # 利润表 / 营业总收入/营业利润/利润总额
  ("CASH", "\u73b0\u91d1\u6d41\u91cf\u8868", ["\u7ecf\u8425\u6d3b\u52a8\u4ea7\u751f\u7684\u73b0\u91d1\u6d41\u91cf", "\u9500\u552e\u5546\u54c1"]),  # 现金流量表 / 经营活动产生的现金流量/销售商品
]

def cell_str(c):
    if c is None: return ""
    if isinstance(c, float):
        return ("%.2f" % c) if c == int(c) or abs(c) < 1e15 else repr(c)
    return str(c)

def md_table(rows):
    if not rows: return ""
    w = max(len(r) for r in rows)
    rows = [["" if c is None else str(c).replace("|", "/") for c in (r + [""] * (w - len(r)))] for r in rows]
    head, body = rows[0], rows[1:]
    out = ["| " + " | ".join(head) + " |", "|" + "|".join(["---"] * w) + "|"]
    for r in body:
        out.append("| " + " | ".join(r) + " |")
    return "\n".join(out)

def load_xlsx():
    import openpyxl
    wb = openpyxl.load_workbook(str(XLSX), data_only=True)
    return {ws.title: [[cell_str(c) for c in r] for r in ws.iter_rows(values_only=True)] for ws in wb.worksheets}

# heading lines for localization (合并 start; next 母公司 as end boundary)
HEAD_START = {"BAL": "合并资产负债表", "INC": "合并利润表", "CASH": "合并现金流量表"}
HEAD_NEXT  = {"BAL": "母公司资产负债表", "INC": "母公司利润表", "CASH": "母公司现金流量表"}

def localize_pages():
    import pdfplumber
    pdfs = [p for p in glob.glob(PDF_GLOB, recursive=True) if os.path.exists(p) and "茅台" in p]
    rng = {}
    with pdfplumber.open(pdfs[0]) as pdf:
        page_lines = [(pi + 1, set(l.strip() for l in (page.extract_text() or "").splitlines())) for pi, page in enumerate(pdf.pages)]
    for key in ("BAL", "INC", "CASH"):
        starts = [p for p, ls in page_lines if HEAD_START[key] in ls]
        nexts  = [p for p, ls in page_lines if HEAD_NEXT[key] in ls]
        s = starts[0] if starts else None
        e = (nexts[0] - 1) if nexts else (starts[-1] if starts else None)
        rng[key] = (s, e)
    return rng

def strip_old(text):
    idx = text.find("\n" + MARK)
    return text[:idx] if idx >= 0 else text

def main():
    if not XLSX.exists():
        sys_exit("xlsx not found: " + str(XLSX))
    sheets = load_xlsx()
    rng = localize_pages()
    print("xlsx sheets:", list(sheets.keys()))
    print("page ranges:", rng)

    tables = {}
    for key, substr, _ in STMTS:
        title = next((t for t in sheets if substr in t), None)
        if not title:
            print("[warn] sheet not found for", key); continue
        rows = [r for r in sheets[title] if any(c.strip() for c in r)]
        a, b = rng.get(key, (None, None))
        tables[key] = {"title": title, "rows": rows, "md": md_table(rows), "start": a, "end": b}
        print(f"  {key}: sheet={title} rows={len(rows)} pages={a}-{b}")

    # 1) tables.json
    tj = json.loads(TBL.read_text(encoding="utf-8")) if TBL.exists() else {}
    for key, t in tables.items():
        rows = t["rows"]
        tj[f"fin_{key}"] = {"page": t["start"], "page_end": t["end"],
                            "type": "\u4e09\u5927\u62a5\u8868\u7ed3\u6784\u5316", "name": t["title"],
                            "source": str(XLSX.name), "header": rows[0], "rows": rows[1:]}
    TBL.write_text(json.dumps(tj, ensure_ascii=False, indent=2), encoding="utf-8")
    print("tables.json updated; total tables:", len(tj))

    # 2) structured section
    section = ["", MARK + "（来源：贵州茅台2023年年度报告；由 data/processed/" + XLSX.name + " 注入）"]
    for key in ("BAL", "INC", "CASH"):
        if key not in tables: continue
        t = tables[key]
        a, b = t["start"], t["end"]
        pr = (f"\u7b2c{a}\u9875" if a == b else f"\u7b2c{a}-{b}\u9875") if a else "\u672a\u5b9a\u4f4d"
        section.append(f"\n### \u6765\u6e90\uff1a{SRC} {pr}\uff08{t['title']}\u00b7\u7ed3\u6784\u5316\uff09")
        section.append(t["md"])
    block = "\n".join(section) + "\n"

    # 3) append to 检索版.md (idempotent)
    ret = strip_old(RET.read_text(encoding="utf-8")).rstrip() + "\n"
    RET.write_text(ret + block, encoding="utf-8")
    print("\u68c0\u7d22\u7248.md new size:", RET.stat().st_size)

    # 4) append to cleaned <src>.md (idempotent)
    md = strip_old(MD.read_text(encoding="utf-8")).rstrip() + "\n"
    MD.write_text(md + block, encoding="utf-8")
    print("<src>.md new size:", MD.stat().st_size)

def sys_exit(msg):
    import sys; print(msg); sys.exit(1)

if __name__ == "__main__":
    main()