# -*- coding: utf-8 -*-
"""FastAPI 接口：上传分析(同步 + SSE 流式) + trace/历史/统计查询 + 前端首页。"""
from dotenv import load_dotenv, find_dotenv
load_dotenv(find_dotenv())
import os
import time
import uuid
import json
import re
from fastapi import FastAPI, UploadFile, File, Form, Depends, HTTPException, Header
from fastapi.responses import HTMLResponse, StreamingResponse
from state.state import new_state
from agents.graph import build_graph
from agents.extract_agent import extract_agent
from db.db import (init_db, save_result, get_trace, get_conn, authenticate_user,
                   create_session, get_session_user, revoke_session, get_user_role,
                   create_managed_user, reset_user_password, set_user_active, list_user_stats,
                   record_chat_usage, get_chat_usage_today, get_chat_usage_summary,
                   get_chat_quota_status, create_chat_quota_request,
                   list_chat_quota_requests, review_chat_quota_request)
from tools.title_gen import build_title
import httpx
import threading
from openai import OpenAI
from datetime import datetime, timedelta, timezone


def _to_bj(ts):
    """UTC 时间串转北京时间(+8)。"""
    if not ts:
        return ""
    try:
        return (datetime.strptime(ts[:19], "%Y-%m-%d %H:%M:%S") + timedelta(hours=8)).strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        return ts

app = FastAPI(title="财报智能分析多智能体系统")
graph = build_graph()
init_db()


# Database-backed login and role authorization.
@app.post("/login")
async def login(username: str = Form(...), password: str = Form(...)):
    user = authenticate_user(username, password)
    if not user:
        raise HTTPException(status_code=401, detail="username or password wrong")
    token = create_session(username)
    return {"token": token, "role": user["role"], "username": username}


def _read_bearer_token(authorization):
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="not logged in")
    return authorization[7:]


def require_login(authorization: str = Header(None)):
    token = _read_bearer_token(authorization)
    user = get_session_user(token)
    if not user:
        raise HTTPException(status_code=401, detail="login expired")
    return user["username"]


def require_admin(username: str = Depends(require_login)):
    if get_user_role(username) != "admin":
        raise HTTPException(status_code=403, detail="admin only")
    return username


def _is_admin(username):
    return get_user_role(username) == "admin"


@app.post("/logout")
def logout(authorization: str = Header(None)):
    token = _read_bearer_token(authorization)
    revoke_session(token)
    return {"ok": True}


@app.get("/session")
def session_info(username: str = Depends(require_login)):
    return {"username": username, "role": get_user_role(username)}

UPLOAD_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "cleaned", "_uploads")
os.makedirs(UPLOAD_DIR, exist_ok=True)
MAX_UPLOAD_BYTES = int(float(os.getenv("MAX_UPLOAD_MB", "30")) * 1024 * 1024)
ALLOWED_UPLOAD_EXTENSIONS = {".pdf", ".png", ".jpg", ".jpeg", ".bmp", ".webp"}


def _matches_file_signature(data, suffix):
    signatures = {
        ".pdf": lambda value: value.startswith(b"%PDF"),
        ".png": lambda value: value.startswith(b"\x89PNG\r\n\x1a\n"),
        ".jpg": lambda value: value.startswith(b"\xff\xd8\xff"),
        ".jpeg": lambda value: value.startswith(b"\xff\xd8\xff"),
        ".bmp": lambda value: value.startswith(b"BM"),
        ".webp": lambda value: len(value) >= 12 and value[:4] == b"RIFF" and value[8:12] == b"WEBP",
    }
    return signatures[suffix](data)


def save_upload(data: bytes, filename: str) -> str:
    suffix = os.path.splitext(filename or "")[1].lower()
    if suffix not in ALLOWED_UPLOAD_EXTENSIONS:
        raise HTTPException(status_code=400, detail="仅支持 PDF、PNG、JPG、JPEG、BMP、WEBP 文件")
    if not data:
        raise HTTPException(status_code=400, detail="上传文件为空")
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail=f"上传文件不能超过 {MAX_UPLOAD_BYTES // 1024 // 1024} MB")
    if not _matches_file_signature(data, suffix):
        raise HTTPException(status_code=400, detail="文件内容与扩展名不匹配")
    path = os.path.join(UPLOAD_DIR, str(uuid.uuid4()) + suffix)
    with open(path, "wb") as file:
        file.write(data)
    return path


def remove_upload(path):
    if not path:
        return
    try:
        absolute = os.path.abspath(path)
        if os.path.commonpath([absolute, os.path.abspath(UPLOAD_DIR)]) == os.path.abspath(UPLOAD_DIR):
            os.remove(absolute)
    except (OSError, ValueError):
        pass


def cleanup_stale_uploads(max_age_hours=24):
    cutoff = time.time() - max_age_hours * 3600
    for name in os.listdir(UPLOAD_DIR):
        path = os.path.join(UPLOAD_DIR, name)
        try:
            if os.path.isfile(path) and os.path.getmtime(path) < cutoff:
                os.remove(path)
        except OSError:
            pass


cleanup_stale_uploads()

# Standard stages used by the progress UI.
STAGES = ["extract", "retrieve", "quality_check", "calc", "warn", "reflect", "kb_improve"]
STAGE_LABEL = {"extract": "提取", "retrieve": "检索", "quality_check": "质量判断",
                "calc": "计算", "warn": "预警", "reflect": "反思",
                "kb_improve": "改进建议", "reject": "兜底拒答"}


def _public_fields(node, upd):
    """从节点返回中抽取面向用户的少量字段（不含 trace 等大对象）。"""
    f = {}
    if node == "extract":
        f["ok"] = upd.get("extraction_ok")
    elif node == "retrieve":
        f["empty"] = upd.get("retrieval_empty"); f["top_score"] = upd.get("top_score")
        f["hits"] = len(upd.get("retrieval_chunks") or [])
    elif node == "quality_check":
        f["route"] = upd.get("qc_route"); f["retry"] = upd.get("retrieve_retry_count")
    elif node == "calc":
        f["ok"] = upd.get("calc_check"); f["route"] = upd.get("route")
    elif node == "warn":
        f["warns"] = len(upd.get("warnings") or [])
    elif node == "reflect":
        f["pass"] = upd.get("pass_"); f["count"] = upd.get("reflect_count"); f["retry"] = upd.get("retry_target")
    elif node == "reject":
        f["reason"] = "兜底拒答/教师审核"
    return f


@app.post("/analyze_stream")
async def analyze_stream(file: UploadFile = File(None), question: str = Form(""),
                         tables: str = Form(None), username: str = Depends(require_login)):
    """SSE stream: corrected tables / upload OCR / default excel."""
    file_id = str(uuid.uuid4())
    state = new_state(file_id, question)
    if tables:
        try:
            state["corrected_tables"] = json.loads(tables)
        except Exception:
            state["corrected_tables"] = None
    elif file is not None:
        data = await file.read()
        state["upload_path"] = save_upload(data, file.filename)
        state["extract_mode"] = "ocr"

    def generate():
        merged = dict(state)
        steps = []
        try:
            try:
                for chunk in graph.stream(state, config={"recursion_limit": 60}, stream_mode="updates"):
                    for node, update in chunk.items():
                        if not isinstance(update, dict):
                            continue
                        merged.update(update)
                        steps.append(node)
                        event = {"node": node, "label": STAGE_LABEL.get(node, node),
                                 "steps": steps, "fields": _public_fields(node, update)}
                        yield "event: step\ndata: " + json.dumps(event, ensure_ascii=False) + "\n\n"
            except Exception as error:
                yield "event: error\ndata: " + json.dumps({"msg": str(error)}, ensure_ascii=False) + "\n\n"
                return
            report = merged.get("final_report", "")
            metrics = merged.get("metrics", {})
            title = build_title(question, report, metrics)
            save_result(file_id, report, metrics, merged.get("warnings", []),
                        merged.get("trace", []), title, question, username)
            result = {"file_id": file_id, "title": title, "report": report,
                      "warnings": merged.get("warnings"), "metrics": metrics,
                      "kb_improve_suggestions": merged.get("kb_improve_suggestions"), "steps": steps}
            yield "event: done\ndata: " + json.dumps(result, ensure_ascii=False) + "\n\n"
        finally:
            remove_upload(state.get("upload_path"))

    return StreamingResponse(generate(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.post("/analyze")
async def analyze(file: UploadFile = File(None), question: str = Form(""),
                  tables: str = Form(None), username: str = Depends(require_login)):
    file_id = str(uuid.uuid4())
    state = new_state(file_id, question)
    if tables:
        try:
            state["corrected_tables"] = json.loads(tables)
        except Exception:
            state["corrected_tables"] = None
    elif file is not None:
        data = await file.read()
        state["upload_path"] = save_upload(data, file.filename)
        state["extract_mode"] = "ocr"
    try:
        result = graph.invoke(state, config={"recursion_limit": 60})
    finally:
        remove_upload(state.get("upload_path"))
    report = result.get("final_report", "")
    metrics = result.get("metrics", {})
    title = build_title(question, report, metrics)
    save_result(file_id, report, metrics, result.get("warnings", []),
                result.get("trace", []), title, question, username)
    return {"file_id": file_id, "title": title, "report": report,
            "warnings": result.get("warnings"), "metrics": metrics,
            "kb_improve_suggestions": result.get("kb_improve_suggestions")}


@app.post("/extract_preview")
async def extract_preview(file: UploadFile = File(...), username: str = Depends(require_login)):
    """OCR the uploaded report and return tables for human correction."""
    data = await file.read()
    path = save_upload(data, file.filename)
    state = new_state("preview", "")
    state["upload_path"] = path
    state["extract_mode"] = "ocr"
    try:
        result = extract_agent(state)
    finally:
        remove_upload(path)
    return {"tables": result.get("tables", {}), "extraction_ok": result.get("extraction_ok", False),
            "raw": result.get("raw_text", ""), "trace": result.get("trace", [])}

BALANCE_SETTINGS_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "config", "runtime_settings.json"
)


def _get_balance_alert_threshold():
    default = float(os.getenv("BALANCE_ALERT_THRESHOLD", "10"))
    try:
        with open(BALANCE_SETTINGS_PATH, "r", encoding="utf-8") as file:
            value = json.load(file).get("balance_alert_threshold", default)
        return float(value)
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        return default


def _save_balance_alert_threshold(threshold):
    os.makedirs(os.path.dirname(BALANCE_SETTINGS_PATH), exist_ok=True)
    data = {}
    try:
        with open(BALANCE_SETTINGS_PATH, "r", encoding="utf-8") as file:
            data = json.load(file)
    except (OSError, json.JSONDecodeError):
        pass
    data["balance_alert_threshold"] = threshold
    temp_path = BALANCE_SETTINGS_PATH + ".tmp"
    with open(temp_path, "w", encoding="utf-8") as file:
        json.dump(data, file, ensure_ascii=False, indent=2)
    os.replace(temp_path, BALANCE_SETTINGS_PATH)


PROTECTED_SYSTEM_USERS = {"admin", "user"}
USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9_]{3,32}$")


def _validate_managed_credentials(username, password):
    if not USERNAME_PATTERN.fullmatch(username or ""):
        raise HTTPException(status_code=400, detail="????????????????????3?32?")
    if len(password or "") < 6 or len(password) > 64:
        raise HTTPException(status_code=400, detail="???????6?64?")


@app.post("/register")
def register_user(username: str = Form(...), password: str = Form(...)):
    _validate_managed_credentials(username, password)
    if not create_managed_user(username, password, "user"):
        raise HTTPException(status_code=409, detail="??????")
    return {"ok": True, "username": username, "role": "user"}


@app.get("/admin/users")
def admin_users(admin: str = Depends(require_admin)):
    users = list_user_stats()
    for user in users:
        user["created_at"] = _to_bj(user.get("created_at"))
        user["last_login_at"] = _to_bj(user.get("last_login_at"))
        user["protected"] = user["username"] in PROTECTED_SYSTEM_USERS
    return users


@app.post("/admin/users")
def admin_create_user(username: str = Form(...), password: str = Form(...),
                      role: str = Form("user"), admin: str = Depends(require_admin)):
    _validate_managed_credentials(username, password)
    if role not in {"user", "admin"}:
        raise HTTPException(status_code=400, detail="?????????????")
    if not create_managed_user(username, password, role):
        raise HTTPException(status_code=409, detail="??????")
    return {"ok": True, "username": username, "role": role}


@app.post("/admin/users/{username}/reset-password")
def admin_reset_password(username: str, password: str = Form(...),
                         admin: str = Depends(require_admin)):
    if username in PROTECTED_SYSTEM_USERS:
        raise HTTPException(status_code=400, detail="????????????")
    if username == admin:
        raise HTTPException(status_code=400, detail="???????????????")
    _validate_managed_credentials(username, password)
    if not reset_user_password(username, password):
        raise HTTPException(status_code=404, detail="?????")
    return {"ok": True, "username": username}


@app.post("/admin/users/{username}/status")
def admin_set_user_status(username: str, active: bool = Form(...),
                          admin: str = Depends(require_admin)):
    if username in PROTECTED_SYSTEM_USERS:
        raise HTTPException(status_code=400, detail="?????????????")
    if username == admin:
        raise HTTPException(status_code=400, detail="??????????????")
    if not set_user_active(username, active):
        raise HTTPException(status_code=404, detail="?????")
    return {"ok": True, "username": username, "active": active}


@app.post("/admin/balance-threshold")
async def set_balance_alert_threshold(
    threshold: float = Form(...), admin: str = Depends(require_admin)
):
    if threshold < 0 or threshold > 1000000:
        raise HTTPException(status_code=400, detail="threshold must be between 0 and 1000000")
    threshold = round(threshold, 2)
    _save_balance_alert_threshold(threshold)
    return {"ok": True, "alert_threshold": threshold}


def _query_balances():
    """查询 DeepSeek / 硅基流动 官方余额接口（数字与官网一致）。best-effort，超时不阻塞。"""
    out = {}
    ds = os.getenv("DEEPSEEK_API_KEY", "")
    if ds:
        try:
            r = httpx.get("https://api.deepseek.com/user/balance",
                          headers={"Authorization": f"Bearer {ds}"}, timeout=5)
            j = r.json(); infos = j.get("balance_infos", [])
            cny = next((b for b in infos if b.get("currency") == "CNY"), {})
            out["deepseek"] = {"available": j.get("is_available"), "total": cny.get("total_balance"),
                              "granted": cny.get("granted_balance"), "topped_up": cny.get("topped_up_balance")}
        except Exception as e:
            out["deepseek"] = {"error": str(e)[:80]}
    else:
        out["deepseek"] = {"error": "未配置 DEEPSEEK_API_KEY"}
    sf = os.getenv("SF_API_KEY", "")
    if sf:
        try:
            r = httpx.get("https://api.siliconflow.cn/v1/user/info",
                          headers={"Authorization": f"Bearer {sf}"}, timeout=5)
            j = r.json().get("data", {})
            out["siliconflow"] = {"total": j.get("totalBalance"), "charge": j.get("chargeBalance"),
                                  "free": j.get("balance"), "status": j.get("status")}
        except Exception as e:
            out["siliconflow"] = {"error": str(e)[:80]}
    else:
        out["siliconflow"] = {"error": "未配置 SF_API_KEY"}
    # 余额告警：低于阈值则标记
    ALERT_THRESHOLD = _get_balance_alert_threshold()
    alerts = []
    ds_b = out.get("deepseek", {})
    if ds_b.get("total") is not None:
        try:
            if float(ds_b["total"]) < ALERT_THRESHOLD:
                alerts.append({"provider": "DeepSeek", "balance": ds_b["total"], "threshold": ALERT_THRESHOLD})
        except Exception:
            pass
    sf_b = out.get("siliconflow", {})
    if sf_b.get("total") is not None:
        try:
            if float(sf_b["total"]) < ALERT_THRESHOLD:
                alerts.append({"provider": "硅基流动", "balance": sf_b["total"], "threshold": ALERT_THRESHOLD})
        except Exception:
            pass
    out["alerts"] = alerts
    out["alert_threshold"] = ALERT_THRESHOLD
    return out


@app.get("/balance-status")
def get_balance_status(username: str = Depends(require_login)):
    balances = _query_balances()
    threshold = balances.get("alert_threshold", 10)
    services = []
    for key, name in (("deepseek", "DeepSeek"), ("siliconflow", "SiliconFlow")):
        item = balances.get(key, {})
        total = item.get("total")
        if total is None:
            status = "unavailable"
        else:
            try:
                status = "low" if float(total) < float(threshold) else "normal"
            except (TypeError, ValueError):
                status = "unavailable"
        services.append({"name": name, "status": status})
    if any(item["status"] == "low" for item in services):
        overall = "low"
    elif all(item["status"] == "unavailable" for item in services):
        overall = "unavailable"
    elif any(item["status"] == "unavailable" for item in services):
        overall = "partial"
    else:
        overall = "normal"
    return {"overall": overall, "services": services}


def compute_stats():
    c = get_conn()
    total = c.execute("SELECT COUNT(*) FROM analysis").fetchone()[0]
    last = c.execute("SELECT MAX(created_at) FROM analysis").fetchone()[0] or "—"
    rows = c.execute("SELECT node, COUNT(*) FROM trace GROUP BY node").fetchall()
    agent_counts = {r[0]: int(r[1]) for r in rows}
    # 检索命中率
    rrows = c.execute("SELECT payload FROM trace WHERE node='retrieve'").fetchall()
    r_total = len(rrows); r_empty = 0
    for r in rrows:
        try:
            if json.loads(r[0]).get("empty"):
                r_empty += 1
        except Exception:
            pass
    # 质检路由
    qrows = c.execute("SELECT payload FROM trace WHERE node='quality_check'").fetchall()
    qc_routes = {}
    for r in qrows:
        try:
            p = json.loads(r[0]); rt = p.get("route", "ok")
            qc_routes[rt] = qc_routes.get(rt, 0) + 1
        except Exception:
            pass
    # 反思通过率
    frows = c.execute("SELECT payload FROM trace WHERE node='reflect'").fetchall()
    f_total = len(frows); f_pass = 0
    for r in frows:
        try:
            if json.loads(r[0]).get("pass"):
                f_pass += 1
        except Exception:
            pass
    reject_count = c.execute("SELECT COUNT(*) FROM trace WHERE node='reject'").fetchone()[0]
    # 指标使用分布
    mrows = c.execute("SELECT metrics FROM analysis").fetchall()
    metric_usage = {}
    for r in mrows:
        try:
            m = json.loads(r[0]) or {}
        except Exception:
            m = {}
        for k in m:
            metric_usage[k] = metric_usage.get(k, 0) + 1
    c.close()
    # 数据源文件
    base = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    sources = []
    for name, rel in [("茅台三大报表Excel", "data/processed/茅台_2023_合并三大报表.xlsx"),
                      ("茅台年报全文JSON", "data/processed/茅台_2023_年报全文.json")]:
        p = os.path.join(base, rel)
        if os.path.exists(p):
            sources.append({"name": name, "exists": True, "size": os.path.getsize(p),
                            "mtime": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(os.path.getmtime(p)))})
        else:
            sources.append({"name": name, "exists": False})
    # RAGFlow
    ragflow = {"configured": bool(os.getenv("RAGFLOW_DEFAULT_KB", ""))}
    if ragflow["configured"]:
        try:
            rb = os.getenv("RAGFLOW_BASE", "http://localhost:9380")
            rk = os.getenv("RAGFLOW_KEY", "")
            resp = httpx.get(rb + "/api/v1/datasets",
                            headers={"Authorization": f"Bearer {rk}"}, timeout=5)
            ragflow["reachable"] = (resp.status_code == 200)
            if ragflow["reachable"]:
                payload = resp.json()
                datasets = payload.get("data") or []
                selected_id = os.getenv("RAGFLOW_DEFAULT_KB", "").split()[0]
                selected = next((item for item in datasets if item.get("id") == selected_id), None)
                ragflow["status"] = "已接通"
                ragflow["dataset_id"] = selected_id
                if selected:
                    ragflow["dataset_name"] = selected.get("name", "")
                    ragflow["document_count"] = selected.get("document_count", 0)
                    ragflow["chunk_count"] = selected.get("chunk_count", 0)
                else:
                    ragflow["status"] = "已接通，但默认知识库不存在"
            else:
                ragflow["status"] = f"HTTP {resp.status_code}"
        except Exception as e:
            ragflow["reachable"] = False
            ragflow["status"] = "未连通：" + str(e)[:60]
    else:
        ragflow["reachable"] = False
        ragflow["status"] = "未配置知识库ID（RETRIEVE_MODE=text 本地检索）"
    ocr = {
        "enabled": bool(os.getenv("SF_API_KEY", "")),
        "provider": "SiliconFlow",
        "model": os.getenv("VISION_MODEL", "Qwen/Qwen3-VL-8B-Instruct"),
        "supported_formats": ["PDF", "PNG", "JPG", "JPEG", "BMP", "WEBP"],
        "preview_endpoint": "/extract_preview",
        "workflow": ["upload", "vision_ocr", "manual_correction", "confirm_analysis"],
        "timeout_seconds": 150,
    }
    config = {
        "retrieve_mode": os.getenv("RETRIEVE_MODE", "disabled"),
        "extract_mode": os.getenv("EXTRACT_MODE", "excel"),
        "ragflow_top_k": os.getenv("RAGFLOW_TOP_K", "6"),
        "ragflow_sim_threshold": os.getenv("RAGFLOW_SIM_THRESHOLD", "0.3"),
        "ragflow_vec_weight": os.getenv("RAGFLOW_VEC_WEIGHT", "0.65"),
        "retrieve_score_threshold": os.getenv("RETRIEVE_SCORE_THRESHOLD", "0.15"),
        "chat_model": os.getenv("DEEPSEEK_CHAT_MODEL", "deepseek-v4-pro"),
    }
    return {
        "total_analyses": total, "last_analysis_time": last,
        "agent_call_counts": agent_counts,
        "retrieval": {"total": r_total, "empty": r_empty,
                      "hit_rate": round((r_total - r_empty) / r_total, 2) if r_total else None},
        "quality_check": {"routes": qc_routes},
        "reflect": {"total": f_total, "pass": f_pass,
                    "pass_rate": round(f_pass / f_total, 2) if f_total else None},
        "reject_count": reject_count,
        "metric_usage": metric_usage,
        "data_sources": sources,
        "ragflow": ragflow,
        "config": config,
        "ocr": ocr,
        "stages": [{"key": s, "label": STAGE_LABEL.get(s, s)} for s in STAGES],
        "api_balance": _query_balances(),
    }


@app.get("/admin/stats")
def admin_stats(admin: str = Depends(require_admin)):
    return compute_stats()


@app.get("/trace/{file_id}")
def trace(file_id: str, username: str = Depends(require_login)):
    _require_analysis_access(file_id, username)
    return {"file_id": file_id, "trace": get_trace(file_id)}


def _require_analysis_access(file_id, username):
    c = get_conn()
    row = c.execute("SELECT username FROM analysis WHERE file_id=?", (file_id,)).fetchone()
    c.close()
    if not row:
        raise HTTPException(status_code=404, detail="analysis not found")
    if not _is_admin(username) and row[0] != username:
        raise HTTPException(status_code=403, detail="analysis belongs to another user")


@app.get("/history")
def history(username: str = Depends(require_login)):
    c = get_conn()
    fields = "file_id, substr(report,1,120), metrics, warnings, created_at, title, question, username"
    if _is_admin(username):
        rows = c.execute(f"SELECT {fields} FROM analysis ORDER BY id DESC LIMIT 20").fetchall()
    else:
        rows = c.execute(f"SELECT {fields} FROM analysis WHERE username=? ORDER BY id DESC LIMIT 20", (username,)).fetchall()
    c.close()
    out = []
    for row in rows:
        try:
            metrics = json.loads(row[2]) if row[2] else {}
        except Exception:
            metrics = {}
        try:
            warnings = json.loads(row[3]) if row[3] else []
        except Exception:
            warnings = []
        item = {"file_id": row[0], "title": row[5] or row[1] or "", "question": row[6] or "",
                "report_head": row[1], "metrics": metrics, "warnings_count": len(warnings),
                "created_at": _to_bj(row[4])}
        if _is_admin(username):
            item["username"] = row[7]
        out.append(item)
    return out


@app.get("/result/{file_id}")
def result(file_id: str, username: str = Depends(require_login)):
    _require_analysis_access(file_id, username)
    c = get_conn()
    row = c.execute("SELECT file_id, report, metrics, warnings, created_at, title FROM analysis WHERE file_id=?", (file_id,)).fetchone()
    c.close()
    try:
        metrics = json.loads(row[2]) if row[2] else {}
    except Exception:
        metrics = {}
    try:
        warnings = json.loads(row[3]) if row[3] else []
    except Exception:
        warnings = []
    return {"file_id": row[0], "title": row[5] or "", "report": row[1] or "",
            "metrics": metrics, "warnings": warnings, "created_at": _to_bj(row[4])}



# === DeepSeek role-aware embedded chat ===
CHAT_DAILY_LIMIT = int(os.getenv("CHAT_DAILY_LIMIT", "10"))
CHAT_MAX_INPUT_CHARS = int(os.getenv("CHAT_MAX_INPUT_CHARS", "2000"))
CHAT_MAX_HISTORY_MESSAGES = int(os.getenv("CHAT_MAX_HISTORY_MESSAGES", "10"))
_chat_active_users = set()
_chat_active_lock = threading.Lock()


def _chat_sse(event, data):
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def _chat_report_context(file_id, username):
    if not file_id:
        raise HTTPException(status_code=400, detail="请选择需要关联的分析报告")
    _require_analysis_access(file_id, username)
    c = get_conn()
    row = c.execute("""SELECT title,question,report,metrics,warnings,created_at,username
                       FROM analysis WHERE file_id=?""", (file_id,)).fetchone()
    c.close()
    if not row:
        raise HTTPException(status_code=404, detail="分析报告不存在")
    return (
        f"Report title: {row[0] or 'Financial analysis report'}\n"
        f"Original question: {row[1] or '-'}\n"
        f"Metrics: {row[3] or '{}'}\n"
        f"Warnings: {row[4] or '[]'}\n"
        f"Report body: {(row[2] or '')[:7000]}"
    )


def _chat_history_context(username):
    c = get_conn()
    if _is_admin(username):
        rows = c.execute("""SELECT title,question,substr(report,1,1200),metrics,warnings,username
                            FROM analysis ORDER BY id DESC LIMIT 5""").fetchall()
    else:
        rows = c.execute("""SELECT title,question,substr(report,1,1200),metrics,warnings,username
                            FROM analysis WHERE username=? ORDER BY id DESC LIMIT 5""", (username,)).fetchall()
    c.close()
    if not rows:
        return "No analysis history is available."
    parts = []
    for i, row in enumerate(rows, 1):
        owner = f", owner: {row[5]}" if _is_admin(username) else ""
        parts.append(
            f"Report {i}: {row[0] or 'Untitled'}{owner}\n"
            f"Question: {row[1] or '-'}\nMetrics: {row[3] or '{}'}\n"
            f"Warnings: {row[4] or '[]'}\nSummary: {row[2] or '-'}"
        )
    return "\n\n".join(parts)


def _admin_system_context():
    stats = compute_stats()
    usage = get_chat_usage_summary()
    rag = stats.get("ragflow", {})
    ocr = stats.get("ocr", {})
    return (
        f"Total analyses: {stats.get('total_analyses', 0)}\n"
        f"Last analysis: {_to_bj(stats.get('last_analysis_time'))}\n"
        f"Retrieval: {json.dumps(stats.get('retrieval', {}), ensure_ascii=False)}\n"
        f"RAGFlow status: {rag.get('status', 'unknown')}\n"
        f"OCR enabled: {ocr.get('enabled', False)}, model: {ocr.get('model', 'unknown')}\n"
        f"Agent calls: {json.dumps(stats.get('agent_call_counts', {}), ensure_ascii=False)}\n"
        f"Chat usage summary: {json.dumps(usage[:20], ensure_ascii=False)}"
    )


def _chat_system_prompt(role, context_type):
    if role == "admin" and context_type == "system":
        return (
            "You are the administrator assistant for a financial report multi-agent system. "
            "Answer in Chinese using only the supplied system summary. Explain service health, analysis tasks, "
            "knowledge-base retrieval, OCR, agent traces and user usage. Never claim an operation was executed. "
            "For destructive or sensitive operations, provide advice and require human confirmation. "
            "Never request or reveal API keys, passwords or tokens. Give concise actionable steps."
        )
    return (
        "You are an embedded financial-report assistant. Answer in Chinese. Explain financial indicators, "
        "risk warnings, report content and terminology. Prefer the supplied report/history context. "
        "If evidence is missing, say so and never invent company data or sources. Start with a direct conclusion, "
        "then evidence and suggestions. State that the answer is not investment advice when relevant. "
        "Never request or reveal API keys, passwords or tokens."
    )


def _beijing_date():
    return datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d")


def _chat_limit_status(username):
    today = get_chat_usage_today(username)
    if _is_admin(username):
        return {"today": today, "role": "admin", "scope_username": username,
                "base_limit": CHAT_DAILY_LIMIT, "approved_extra": 0,
                "effective_limit": None, "remaining": None, "pending_request": None}
    quota = get_chat_quota_status(username, _beijing_date())
    effective = CHAT_DAILY_LIMIT + quota["approved_extra"]
    return {"today": today, "role": "user", "scope_username": username,
            "base_limit": CHAT_DAILY_LIMIT, "approved_extra": quota["approved_extra"], "effective_limit": effective,
            "remaining": max(0, effective - today["count"]),
            "pending_request": quota["pending"]}


@app.get("/chat/usage")
def chat_usage(username: str = Depends(require_login)):
    result = _chat_limit_status(username)
    result["day"] = _beijing_date()
    result["daily_limit"] = result["effective_limit"]
    if _is_admin(username):
        result["users"] = get_chat_usage_summary()
    return result


@app.post("/chat/quota-request")
def request_chat_quota(requested_extra: int = Form(10), reason: str = Form(""),
                       username: str = Depends(require_login)):
    if _is_admin(username):
        raise HTTPException(status_code=400, detail="管理员问答次数不受限制，无需申请")
    if requested_extra < 1 or requested_extra > 50:
        raise HTTPException(status_code=400, detail="单次只能申请 1 到 50 次额外问答")
    status = _chat_limit_status(username)
    if status["remaining"] > 0:
        raise HTTPException(status_code=400, detail=f"当前仍可使用 {status['remaining']} 次，使用完后再申请")
    if status["pending_request"]:
        raise HTTPException(status_code=409, detail="已有待审批申请，请等待管理员处理")
    request_id = create_chat_quota_request(username, _beijing_date(), requested_extra, reason.strip()[:300])
    if not request_id:
        raise HTTPException(status_code=409, detail="已有待审批申请，请等待管理员处理")
    return {"ok": True, "request_id": request_id, "requested_extra": requested_extra,
            "status": "pending"}


@app.get("/admin/chat/quota-requests")
def admin_chat_quota_requests(admin: str = Depends(require_admin)):
    rows = list_chat_quota_requests()
    for row in rows:
        row["created_at"] = _to_bj(row.get("created_at"))
        row["reviewed_at"] = _to_bj(row.get("reviewed_at"))
    return rows


@app.post("/admin/chat/quota-requests/{request_id}/review")
def admin_review_chat_quota(request_id: int, approved: bool = Form(...),
                            admin: str = Depends(require_admin)):
    if not review_chat_quota_request(request_id, admin, approved):
        raise HTTPException(status_code=404, detail="申请不存在或已经处理")
    return {"ok": True, "request_id": request_id,
            "status": "approved" if approved else "rejected"}


@app.post("/chat/stream")
def chat_stream(message: str = Form(...), context_type: str = Form("general"),
                file_id: str = Form(""), history: str = Form("[]"),
                username: str = Depends(require_login)):
    message = (message or "").strip()
    if not message:
        raise HTTPException(status_code=400, detail="请输入问题")
    if len(message) > CHAT_MAX_INPUT_CHARS:
        raise HTTPException(status_code=400, detail=f"问题最多 {CHAT_MAX_INPUT_CHARS} 个字符")
    role = get_user_role(username) or "user"
    if context_type not in {"general", "report", "history", "system"}:
        raise HTTPException(status_code=400, detail="不支持的上下文类型")
    if role != "admin" and context_type == "system":
        raise HTTPException(status_code=403, detail="普通用户不能访问管理员系统上下文")

    key = os.getenv("DEEPSEEK_API_KEY", "").strip()
    if not key:
        raise HTTPException(status_code=503, detail="DeepSeek API 尚未配置")
    limit_status = _chat_limit_status(username)
    if role != "admin" and limit_status["remaining"] <= 0:
        if limit_status["pending_request"]:
            detail = "今日基础问答次数已用完，额度申请正在等待管理员审批"
        else:
            detail = "今日问答次数已用完，请提交额外额度申请并等待管理员审批"
        raise HTTPException(status_code=429, detail=detail)
    if role != "admin":
        balances = _query_balances()
        deepseek_balance = balances.get("deepseek", {})
        try:
            if deepseek_balance.get("total") is not None and float(deepseek_balance["total"]) < float(balances.get("alert_threshold", 10)):
                raise HTTPException(status_code=503, detail="DeepSeek 余额偏低，普通用户问答已暂时停用，请联系管理员")
        except (TypeError, ValueError):
            pass

    if context_type == "report":
        context = _chat_report_context(file_id, username)
    elif context_type == "history":
        context = _chat_history_context(username)
    elif context_type == "system":
        context = _admin_system_context()
    else:
        context = "No report is attached. Answer from general financial knowledge and do not invent company-specific data."

    try:
        parsed_history = json.loads(history or "[]")
    except Exception:
        parsed_history = []
    safe_history = []
    if isinstance(parsed_history, list):
        for item in parsed_history[-CHAT_MAX_HISTORY_MESSAGES:]:
            if isinstance(item, dict) and item.get("role") in {"user", "assistant"}:
                content = str(item.get("content", ""))[:4000]
                if content:
                    safe_history.append({"role": item["role"], "content": content})

    messages = [{"role": "system", "content": _chat_system_prompt(role, context_type)},
                {"role": "system", "content": "Available context:\n" + context}]
    messages.extend(safe_history)
    messages.append({"role": "user", "content": message})

    with _chat_active_lock:
        if username in _chat_active_users:
            raise HTTPException(status_code=409, detail="当前账号已有一个问答正在生成，请先停止或等待完成")
        _chat_active_users.add(username)

    def generate():
        output = []
        status = "ok"
        try:
            yield _chat_sse("meta", {"model": os.getenv("DEEPSEEK_CHAT_MODEL", "deepseek-v4-pro"),
                                      "role": role, "context_type": context_type})
            client = OpenAI(api_key=key, base_url=os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1"))
            stream = client.chat.completions.create(
                model=os.getenv("DEEPSEEK_CHAT_MODEL", "deepseek-v4-pro"), messages=messages,
                temperature=0.3, max_tokens=int(os.getenv("CHAT_MAX_OUTPUT_TOKENS", "1800")), stream=True)
            for chunk in stream:
                delta = chunk.choices[0].delta.content or ""
                if delta:
                    output.append(delta)
                    yield _chat_sse("delta", {"text": delta})
            answer = "".join(output)
            yield _chat_sse("done", {"answer": answer})
        except GeneratorExit:
            status = "cancelled"
            raise
        except Exception as exc:
            status = "error"
            yield _chat_sse("error", {"message": str(exc)[:300]})
        finally:
            record_chat_usage(username, role, len(message), len("".join(output)), status)
            with _chat_active_lock:
                _chat_active_users.discard(username)

    return StreamingResponse(generate(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/", response_class=HTMLResponse)
def index():
    p = os.path.join(os.path.dirname(__file__), "..", "..", "frontend", "index.html")
    with open(p, encoding="utf-8") as f:
        return f.read()
