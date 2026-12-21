# -*- coding: utf-8 -*-
"""生成检索用清洗版 markdown：清洗文字(删噪声)+来源标签+表格保留内联+图片占位。"""
import re
from pathlib import Path

NOISE = [
    re.compile(r"^\s*\d{1,4}\s*$"),
    re.compile(r"^\s*第\s*\d+\s*页.*$"),
    re.compile(r"^\s*贵州茅台酒股份有限公司\s*$"),
    re.compile(r"^[=\-_~*\s]{3,}$"),
]

def is_noise(l):
    return any(p.match(l) for p in NOISE)

src = "茅台_2023_年报"
in_dir = Path("data/cleaned/_mineru")
out = Path("data/cleaned") / f"{src}_检索版.md"
md = (in_dir / f"{src}.md").read_text(encoding="utf-8")
out_lines = []
cur_no = None
for ln in md.splitlines():
    m = re.match(r"<!-- PAGE: (\d+) -->", ln)
    if m:
        cur_no = int(m.group(1))
        out_lines.append(f"\n## 来源：{src} 第{cur_no}页")
        continue
    if is_noise(ln):
        continue
    cl = re.sub(r"\s+", " ", ln).strip()
    if cl:
        out_lines.append(cl)
out.write_text("\n".join(out_lines), encoding="utf-8")
print("检索版写入:", out, "size", out.stat().st_size)