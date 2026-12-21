# -*- coding: utf-8 -*-
"""提取 Agent：从财报解析三表数据。权限：只读。
模式（环境变量 EXTRACT_MODE）：
  - excel（默认）：从已生成的结构化 Excel 读取三表（绕开 OCR/RAGFlow）
  - ocr：图片走 OCR / PDF 走 MinerU（待接入）
Excel 由 scripts 从茅台年报提取生成：data/processed/茅台_2023_合并三大报表.xlsx
"""
import os
import re
from state.state import AgentState

EXCEL_PATH = os.getenv("FIN_EXCEL_PATH", "data/processed/茅台_2023_合并三大报表.xlsx")
SHEET_MAP = {"合并资产负债表": "balance", "合并利润表": "income", "合并现金流量表": "cashflow"}
REQUIRED = ["balance", "income", "cashflow"]


def _norm(name):
    """规范化项目名：去前缀编号/其中：、去括号备注、去空格，便于指标计算按名取数。"""
    if not name:
        return ""
    s = str(name).strip()
    s = re.sub(r"^[一二三四五六七八九十百]+、", "", s)   # 一、 二、 …
    s = re.sub(r"^\d+[\.、]\s*", "", s)                  # 1. 2、 …
    s = re.sub(r"^其中[：:]\s*", "", s)                  # 其中：/其中:
    s = re.sub(r"（[^（）]*）", "", s)                    # 全角括号备注
    s = re.sub(r"\([^()]*\)", "", s)                     # 半角括号备注
    s = s.replace(" ", "").replace("\u3000", "")         # 去半角/全角空格
    return s.strip()


def _load_excel(path):
    import openpyxl
    wb = openpyxl.load_workbook(path, data_only=True)
    tables = {}
    for sn, key in SHEET_MAP.items():
        d = {}
        if sn in wb.sheetnames:
            ws = wb[sn]
            for row in ws.iter_rows(min_row=2, values_only=True):
                name = row[0] if len(row) > 0 else None
                val = row[2] if len(row) > 2 else None   # 2023 列
                if name is None or val is None:
                    continue
                k = _norm(name)
                if k:
                    d[k] = val
        tables[key] = d
    return tables


def extract_agent(state: AgentState) -> dict:
    # Plan A: prefer human-corrected tables (from correction step)
    corrected = state.get("corrected_tables")
    if corrected and isinstance(corrected, dict) and any(corrected.get(k) for k in ("balance", "income")):
        tables = corrected
        missing = [k for k in REQUIRED if not tables.get(k)]
        ok = all(len(tables.get(k, {})) > 0 for k in ("balance", "income"))
        return {"tables": tables, "raw_text": "corrected (human-in-the-loop)",
                "extraction_ok": ok, "missing_keys": missing,
                "trace": state.get("trace", []) + [{"node": "extract", "ok": ok, "mode": "corrected"}]}

    mode = state.get("extract_mode") or os.getenv("EXTRACT_MODE", "excel")
    raw_text = ""
    tables = {}
    if mode == "ocr":
        up = state.get("upload_path")
        if up and os.path.exists(up):
            try:
                from tools.vision_extract import extract_tables as vextract
                tables, vinfo = vextract(up)
                raw_text = "vision OCR ok: " + str(vinfo.get("elapsed", "?")) + "s"
            except Exception as e:
                raw_text = "vision OCR error: " + str(e)
        else:
            raw_text = "ocr mode: no upload, fallback excel"
            try:
                tables = _load_excel(EXCEL_PATH)
            except Exception as e:
                raw_text = "excel load error: " + str(e)
    else:
        try:
            tables = _load_excel(EXCEL_PATH)
        except Exception as e:
            raw_text = "excel load error: " + str(e)
    missing = [k for k in REQUIRED if not tables.get(k)]
    ok = all(len(tables.get(k, {})) > 0 for k in ("balance", "income"))
    return {"raw_text": raw_text, "tables": tables,
            "extraction_ok": ok, "missing_keys": missing,
            "trace": state.get("trace", []) + [{"node": "extract", "ok": ok, "mode": mode}]}
