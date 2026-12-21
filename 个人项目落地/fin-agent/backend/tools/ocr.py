# -*- coding: utf-8 -*-
"""百度 OCR / MinerU 识别工具。对应需求第3点。
真实调用需填入百度 OCR 的 api_key/secret_key。此处先提供接口与降级。"""
import os
import base64
import httpx

BAIDU_API_KEY = os.getenv("BAIDU_API_KEY", "")
BAIDU_SECRET = os.getenv("BAIDU_SECRET", "")
OCR_ENDPOINT = "https://aip.baidubce.com/rest/2.0/ocr/v1/general_basic"


def _baidu_token():
    url = "https://aip.baidubce.com/oauth/2.0/token"
    params = {"grant_type": "client_credentials",
              "client_id": BAIDU_API_KEY, "client_secret": BAIDU_SECRET}
    r = httpx.post(url, params=params, timeout=15)
    return r.json().get("access_token", "")


def ocr_image(image_bytes: bytes) -> str:
    """对图片做 OCR，返回识别文字。失败返回空串。"""
    if not BAIDU_API_KEY:
        return ""  # 未配置，调用方应降级到 MinerU
    try:
        token = _baidu_token()
        img_b64 = base64.b64encode(image_bytes).decode()
        r = httpx.post(OCR_ENDPOINT, params={"access_token": token},
                       data={"image": img_b64}, timeout=30)
        words = r.json().get("words_result", [])
        return "\n".join(w.get("words", "") for w in words)
    except Exception:
        return ""


def mineru_parse(pdf_path: str) -> dict:
    """调用 MinerU 解析 PDF 为结构化 Markdown+表格（第一步清洗）。
    部署 MinerU 后实现；先返回占位。"""
    return {"markdown": "", "tables": {}}