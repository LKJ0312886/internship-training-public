# -*- coding: utf-8 -*-
"""视觉识别工具（方案A）：用硅基流动 Qwen3-VL 从用户上传的财报 PDF/截图中
提取三大报表关键项目与数字，返回与 extract_agent._load_excel 同构的 tables。

策略：按报表分次调用（每次1-2页），避免多图超时；默认 Qwen3-VL-8B（快+准）。
对应需求第3点（材料识别/OCR）。
"""
import os, re, base64, json, time, httpx

SF_API_KEY = os.getenv("SF_API_KEY", "")
MODEL = os.getenv("VISION_MODEL", "Qwen/Qwen3-VL-8B-Instruct")
API = "https://api.siliconflow.cn/v1/chat/completions"
TIMEOUT = 150

# (tables_key, 关键词, 报表全称) —— calc 需要 balance+income；cashflow 为完整性
STMTS = [
    ("balance",  "\u8d44\u4ea7\u8d1f\u503a\u8868", "\u5408\u5e76\u8d44\u4ea7\u8d1f\u503a\u8868"),
    ("income",   "\u5229\u6da6\u8868",           "\u5408\u5e76\u5229\u6da6\u8868"),
    ("cashflow", "\u73b0\u91d1\u6d41\u91cf\u8868", "\u5408\u5e76\u73b0\u91d1\u6d41\u91cf\u8868"),
]


def _norm(name):
    if not name:
        return ""
    s = str(name).strip()
    s = re.sub(r"^[一二三四五六七八九十百]+、", "", s)
    s = re.sub(r"^\d+[\.、]\s*", "", s)
    s = re.sub(r"^其中[：:]\s*", "", s)
    s = re.sub(r"\uff08[^\uff08\uff09]*\uff09", "", s)
    s = re.sub(r"\([^()]*\)", "", s)
    s = s.replace(" ", "").replace("\u3000", "")
    return s.strip()


def _clean_val(v):
    if v is None:
        return ""
    s = str(v).strip()
    if s in ("", "-", "—", "－"):
        return ""
    s = s.replace(",", "").replace(" ", "")
    if s.endswith("%"):
        s = s[:-1]
    return s


def _localize_and_render(pdf_path, heading, max_pages=3, dpi=140):
    """定位标题行精确匹配的页(合并资产负债表等)，取该页+后续页，渲染PNG。"""
    import fitz
    doc = fitz.open(pdf_path)
    n = len(doc)
    start = None
    for i in range(n):
        for line in doc[i].get_text().splitlines():
            if line.strip() == heading:
                start = i; break
        if start is not None:
            break
    if start is None:  # fallback: 子串
        for i in range(n):
            if heading in doc[i].get_text():
                start = i; break
    if start is None:
        start = 0
    pages = list(range(start, min(start + max_pages, n)))
    imgs = [doc[p].get_pixmap(dpi=dpi).tobytes("png") for p in pages]
    doc.close()
    return imgs, [p + 1 for p in pages]


def _load_images(file_path):
    ext = os.path.splitext(file_path)[1].lower()
    if ext in (".png", ".jpg", ".jpeg", ".bmp", ".webp"):
        with open(file_path, "rb") as f:
            return [f.read()], [0]
    return None, None  # PDF 走分报表渲染


def _call_vision(imgs_bytes, prompt):
    content = []
    for b in imgs_bytes:
        b64 = base64.b64encode(b).decode()
        content.append({"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}})
    content.append({"type": "text", "text": prompt})
    payload = {"model": MODEL, "messages": [{"role": "user", "content": content}],
               "max_tokens": 3000, "temperature": 0.1}
    r = httpx.post(API, headers={"Authorization": f"Bearer {SF_API_KEY}"}, json=payload, timeout=TIMEOUT)
    r.raise_for_status()
    return r.json()["choices"][0]["message"]["content"]


def _parse_one(text, key):
    # strip markdown code blocks
    t = re.sub(r"`json\s*", "", text)
    t = re.sub(r"`\s*", "", t)
    m = re.search(r"\{.*\}", t, re.S)
    if not m:
        return {}
    try:
        obj = json.loads(m.group(0))
    except Exception:
        return {}
    items = obj.get(key) or obj.get("items") or []
    if not isinstance(items, list):
        # maybe wrapped differently
        for v in obj.values():
            if isinstance(v, list):
                items = v; break
    out = {}
    for it in items:
        if not isinstance(it, dict):
            continue
        name = it.get("item") or it.get("name") or ""
        val = it.get("value") or it.get("amount") or ""
        nk = _norm(name)
        if nk:
            out[nk] = _clean_val(val)
    return out


def _stmt_prompt(full_name):
    return (
        f"\u8fd9\u662f\u4e0a\u5e02\u516c\u53f8\u8d22\u62a5\u3002\u8bf7\u63d0\u53d6\u9875\u9762\u4e2d"
        f"\u300c{full_name}\u300d\u7684\u9879\u76ee\u53ca2023\u5e74\u672b/\u5e74\u5ea6\u91d1\u989d\u3002"
        f"\u8f93\u51faJSON\uff1a{{\"items\":[{{\"item\":\"\u9879\u76ee\u540d\",\"value\":\"\u6570\u5b57\"}}]}}\u3002"
        f"\u9879\u76ee\u540d\u4fdd\u7559\u539f\u59cb\u6587\u5b57\uff08\u5982\u201c\u8d27\u5e01\u8d44\u91d1\u201d\u201c\u8d44\u4ea7\u603b\u8ba1\u201d"
        f"\u201c\u8425\u4e1a\u6536\u5165\u201d\u201c\u51c0\u5229\u6da6\u201d\u201c\u8d1f\u503a\u5408\u8ba1\u201d\u7b49\uff09\uff0c"
        f"\u6570\u5b57\u5e26\u5343\u5206\u4f4d\u9017\u53f7\u3002\u53ea\u8f93\u51faJSON\u3002"
    )


def extract_tables(file_path):
    """主入口：从文件提取三大报表 → (tables, info)。"""
    if not SF_API_KEY:
        raise RuntimeError("SF_API_KEY not set")
    tables = {"balance": {}, "income": {}, "cashflow": {}}
    info = {"model": MODEL, "calls": [], "elapsed": 0}
    ext = os.path.splitext(file_path)[1].lower()

    if ext not in (".pdf",):
        # 单张图片：一次调用，提取可见的所有报表
        with open(file_path, "rb") as f:
            imgs = [f.read()]
        t0 = time.time()
        prompt = ("\u8fd9\u662f\u4e0a\u5e02\u516c\u53f8\u8d22\u62a5\u9875\u9762\u3002"
                  "\u8bf7\u63d0\u53d6\u9875\u9762\u4e2d\u80fd\u770b\u5230\u7684\u8d44\u4ea7\u8d1f\u503a\u8868/\u5229\u6da6\u8868/"
                  "\u73b0\u91d1\u6d41\u91cf\u8868\u9879\u76ee\u53ca2023\u91d1\u989d\u3002"
                  "\u8f93\u51faJSON: {\"balance\":[{\"item\",\"value\"}],\"income\":[...],\"cashflow\":[...]}\u3002"
                  "\u53ea\u8f93JSON\u3002")
        text = _call_vision(imgs, prompt)
        dt = round(time.time() - t0, 1)
        t2 = re.sub(r"`json\s*", "", text)
        t2 = re.sub(r"`\s*", "", t2)
        m = re.search(r"\{.*\}", t2, re.S)
        if m:
            try:
                obj = json.loads(m.group(0))
            except Exception:
                obj = {}
            for k in ("balance", "income", "cashflow"):
                for it in (obj.get(k) or []):
                    if isinstance(it, dict):
                        nk = _norm(it.get("item", ""))
                        if nk:
                            tables[k][nk] = _clean_val(it.get("value", ""))
        info["calls"].append({"type": "image", "elapsed": dt})
        info["elapsed"] = dt
        return tables, info

    # PDF：按报表分次调用
    total_t = 0
    for key, kw, full in STMTS:
        t0 = time.time()
        try:
            imgs, pages = _localize_and_render(file_path, full, max_pages=3)
            text = _call_vision(imgs, _stmt_prompt(full))
            dt = round(time.time() - t0, 1)
            total_t += dt
            parsed = _parse_one(text, "items")
            tables[key] = parsed
            info["calls"].append({"stmt": key, "pages": pages, "items": len(parsed), "elapsed": dt})
        except Exception as e:
            dt = round(time.time() - t0, 1)
            total_t += dt
            info["calls"].append({"stmt": key, "error": str(e), "elapsed": dt})
    info["elapsed"] = round(total_t, 1)
    return tables, info