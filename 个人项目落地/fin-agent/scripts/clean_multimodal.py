# -*- coding: utf-8 -*-
"""多模态清洗（第三份：图、表、文字的清洗与关联）。
两步清洗：
  第一步 parse_pdf（MinerU 替代，因本机未装 MinerU）：用 pdfplumber 把 PDF 解析成
       结构化中间 Markdown（文字 + Markdown 表格 + 图片占位）+ 图片元数据。
  第二步 clean：按规则清洗——删噪声、表格转 JSON、图片标注来源、加来源标签、
       建立文字/表格/图片占位关联、逐页清洗记录（供管理员人工确认）。
输出：
  data/cleaned/_mineru/<name>.md / <name>.images.json   （第一步产物）
  data/cleaned/<name>.md / <name>.tables.json / <name>.images.json / <name>.cleaning_record.json （第二步产物）
用法：python scripts/clean_multimodal.py <pdf> [source_name]
"""
import sys, re, json, logging
from pathlib import Path

logging.getLogger("pdfplumber").setLevel(logging.ERROR)
logging.getLogger("pdfminer").setLevel(logging.ERROR)

NOISE = [
    re.compile(r"^\s*\d{1,4}\s*$"),        # 单独行页码
    re.compile(r"^\s*第\s*\d+\s*页.*$"),   # 第X页
    re.compile(r"^\s*贵州茅台酒股份有限公司\s*$"),  # 页眉公司名
    re.compile(r"^[=\-_~*\s]{3,}$"),       # 装饰线
]


def is_noise(line):
    return any(p.match(line) for p in NOISE)


def md_table(rows):
    """rows: list[list[str]] -> markdown 表格字符串。"""
    if not rows:
        return ""
    rows = [[("" if c is None else str(c).replace("|", "/").strip()) for c in r] for r in rows]
    rows = [r for r in rows if any(x for x in r)]
    if not rows:
        return ""
    head = rows[0]
    body = rows[1:]
    w = max(len(r) for r in rows)
    def pad(r): return r + [""] * (w - len(r))
    head = pad(head)
    out = ["| " + " | ".join(head) + " |", "|" + "|".join(["---"] * w) + "|"]
    for r in body:
        out.append("| " + " | ".join(pad(r)) + " |")
    return "\n".join(out)


def step1_parse(pdf_path, src):
    import pdfplumber
    out_dir = Path("data/cleaned/_mineru")
    out_dir.mkdir(parents=True, exist_ok=True)
    md, images, n_pages = [], [], 0
    with pdfplumber.open(pdf_path) as pdf:
        n_pages = len(pdf.pages)
        for pi, page in enumerate(pdf.pages):
            pno = pi + 1
            md.append(f"<!-- PAGE: {pno} -->")
            # 文字
            raw = page.extract_text() or ""
            for ln in raw.splitlines():
                ln = re.sub(r"\s+", " ", ln).strip()
                if ln:
                    md.append(ln)
            # 表格
            try:
                tbls = page.extract_tables() or []
            except Exception:
                tbls = []
            for t in tbls:
                mt = md_table(t)
                if mt:
                    md.append(mt)
            # 图片
            try:
                imgs = page.images or []
            except Exception:
                imgs = []
            for ii, im in enumerate(imgs):
                iid = f"img_p{pno}_{ii+1}"
                images.append({"id": iid, "page": pno,
                               "bbox": [round(float(im.get(k, 0) or 0), 1) for k in ("x0", "top", "x1", "bottom")],
                               "width": round(float(im.get("width", 0) or 0), 1),
                               "height": round(float(im.get("height", 0) or 0), 1),
                               "note": "图表/插图（语义描述需人工或视觉模型确认）"})
                md.append(f"[[IMAGE:{iid}]]")
            if (pi + 1) % 20 == 0:
                print(f"  第一步解析 {pno}/{n_pages} 页...", flush=True)
    (out_dir / f"{src}.md").write_text("\n".join(md), encoding="utf-8")
    (out_dir / f"{src}.images.json").write_text(json.dumps(images, ensure_ascii=False, indent=2), encoding="utf-8")
    return n_pages, len(images)


def split_pages(md_text):
    """按 <!-- PAGE: N --> 切块。"""
    pages, cur, cur_no = [], [], None
    for ln in md_text.splitlines():
        m = re.match(r"<!-- PAGE: (\d+) -->", ln)
        if m:
            if cur_no is not None:
                pages.append((cur_no, cur))
            cur_no, cur = int(m.group(1)), []
        else:
            cur.append(ln)
    if cur_no is not None:
        pages.append((cur_no, cur))
    return pages


def extract_md_tables(lines):
    """从行里识别 markdown 表格 -> {id: {header,rows}}, 并在原文用占位替换。"""
    tables, out, i, idx = {}, [], 0, 0
    while i < len(lines):
        if (i + 1 < len(lines) and re.match(r"\s*\|.*\|\s*$", lines[i])
                and re.match(r"\s*\|[-:\s|]+\|\s*$", lines[i+1])):
            block = []
            while i < len(lines) and re.match(r"\s*\|.*\|\s*$", lines[i]):
                block.append(lines[i]); i += 1
            idx += 1
            tid = f"table_{idx}"
            cells = [r.strip().strip("|").split("|") for r in block]
            cells = [[c.strip() for c in r] for r in cells]
            tables[tid] = {"header": cells[0], "rows": cells[2:]}
            out.append(f"[[TABLE:{tid}]]")
        else:
            out.append(lines[i]); i += 1
    return out, tables


def step2_clean(src):
    in_dir = Path("data/cleaned/_mineru")
    out_dir = Path("data/cleaned")
    out_dir.mkdir(parents=True, exist_ok=True)
    md_text = (in_dir / f"{src}.md").read_text(encoding="utf-8")
    images = json.loads((in_dir / f"{src}.images.json").read_text(encoding="utf-8"))
    pages = split_pages(md_text)
    md_out, tables_all, record = [], {}, []
    for pno, lines in pages:
        # 删噪声
        kept, useless = [], []
        for ln in lines:
            if is_noise(ln):
                useless.append(ln.strip())
                continue
            ln = re.sub(r"\s+", " ", ln).strip()
            if ln:
                kept.append(ln)
        # 表格转 JSON
        kept, tables = extract_md_tables(kept)
        for tid, tj in tables.items():
            tables_all[tid] = {"page": pno, **tj}
        md_out.append(f"\n## 来源：{src} 第{pno}页")
        if kept:
            md_out.append("\n".join(kept))
        record.append({
            "page": pno,
            "要清洗什么": f"第{pno}页：文字+表格{len(tables)}个+图片" + str(sum(1 for im in images if im["page"] == pno)) + "个",
            "无用信息": useless[:8],
            "有用信息": [l[:40] for l in kept[:6] if not l.startswith("[[")],
            "清洗后内容摘要": f"保留文字{len([l for l in kept if not l.startswith('[[')])}行，表格转JSON {len(tables)}个，图片占位{sum(1 for l in kept if l.startswith('[[IMAGE'))}个",
            "清洗结论": ("纯文字页" if not tables and not any(im['page'] == pno for im in images)
                        else "含表格与图表" if tables and any(im['page'] == pno for im in images)
                        else "含表格" if tables else "含图表")
        })
    (out_dir / f"{src}.md").write_text("\n".join(md_out), encoding="utf-8")
    (out_dir / f"{src}.tables.json").write_text(json.dumps(tables_all, ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / f"{src}.images.json").write_text(json.dumps(images, ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / f"{src}.cleaning_record.json").write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    return len(pages), len(tables_all), len(images)


def main():
    if len(sys.argv) < 2:
        print(__doc__); sys.exit(1)
    pdf_path, src = sys.argv[1], (sys.argv[2] if len(sys.argv) > 2 else Path(sys.argv[1]).stem)
    print(f"[第一步] 解析 PDF（MinerU 替代）: {pdf_path}")
    n_pages, n_imgs = step1_parse(pdf_path, src)
    print(f"  第一步完成: {n_pages} 页, {n_imgs} 个图片元数据")
    print(f"[第二步] python 清洗...")
    n_pages2, n_tbls, n_imgs2 = step2_clean(src)
    print(f"  第二步完成: {n_pages2} 页, 表格 {n_tbls} 个, 图片 {n_imgs2} 个")
    print("产物目录: data/cleaned/")
    print(f"  {src}.md / {src}.tables.json / {src}.images.json / {src}.cleaning_record.json")


if __name__ == "__main__":
    main()