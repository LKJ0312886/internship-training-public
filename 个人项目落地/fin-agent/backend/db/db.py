# -*- coding: utf-8 -*-
"""SQLite 持久化：分析记录 + trace（可视测试）+ 本地离线存储。"""
import os
import sqlite3
import json
import hashlib
import hmac
import secrets

DB_PATH = os.getenv("SQLITE_PATH", os.path.join(os.path.dirname(__file__), "fin_agent.db"))


PASSWORD_ITERATIONS = 200_000


def hash_password(password, salt=None):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("ascii"), PASSWORD_ITERATIONS)
    return f"pbkdf2_sha256${PASSWORD_ITERATIONS}${salt}${digest.hex()}"


def verify_password(password, encoded):
    try:
        algorithm, iterations, salt, expected = encoded.split("$", 3)
        if algorithm != "pbkdf2_sha256":
            return False
        digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("ascii"), int(iterations))
        return hmac.compare_digest(digest.hex(), expected)
    except (AttributeError, TypeError, ValueError):
        return False


def get_conn():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    return sqlite3.connect(DB_PATH)


def _ensure_col(c, table, col, decl):
    cols = [r[1] for r in c.execute(f"PRAGMA table_info({table})").fetchall()]
    if col not in cols:
        c.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")


def init_db():
    c = get_conn()
    c.execute("""CREATE TABLE IF NOT EXISTS analysis(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        file_id TEXT, report TEXT, metrics TEXT, warnings TEXT,
        title TEXT, question TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)""")
    c.execute("""CREATE TABLE IF NOT EXISTS trace(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        file_id TEXT, node TEXT, payload TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)""")
    c.execute("""CREATE TABLE IF NOT EXISTS users(
        username TEXT PRIMARY KEY,
        password_hash TEXT NOT NULL,
        role TEXT NOT NULL,
        active INTEGER NOT NULL DEFAULT 1,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)""")
    c.execute("""CREATE TABLE IF NOT EXISTS sessions(
        token TEXT PRIMARY KEY,
        username TEXT NOT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY(username) REFERENCES users(username))""")
    c.execute("""CREATE TABLE IF NOT EXISTS chat_usage(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT NOT NULL,
        role TEXT NOT NULL,
        input_chars INTEGER NOT NULL DEFAULT 0,
        output_chars INTEGER NOT NULL DEFAULT 0,
        status TEXT NOT NULL DEFAULT 'ok',
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY(username) REFERENCES users(username))""")
    c.execute("""CREATE TABLE IF NOT EXISTS chat_quota_requests(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT NOT NULL,
        request_date TEXT NOT NULL,
        requested_extra INTEGER NOT NULL DEFAULT 10,
        reason TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL DEFAULT 'pending',
        reviewed_by TEXT,
        reviewed_at TIMESTAMP,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY(username) REFERENCES users(username))""")
    _ensure_col(c, "users", "last_login_at", "TIMESTAMP")
    c.execute("INSERT OR IGNORE INTO users(username,password_hash,role) VALUES(?,?,?)",
              ("admin", hash_password("admin"), "admin"))
    c.execute("INSERT OR IGNORE INTO users(username,password_hash,role) VALUES(?,?,?)",
              ("user", hash_password("user"), "user"))
    c.execute("DELETE FROM sessions WHERE created_at < datetime('now', '-7 days')")
    _ensure_col(c, "analysis", "title", "TEXT")
    _ensure_col(c, "analysis", "question", "TEXT")
    _ensure_col(c, "analysis", "username", "TEXT")
    c.execute("UPDATE analysis SET username='user' WHERE username IS NULL OR username='' ")
    c.commit()
    c.close()


def authenticate_user(username, password):
    c = get_conn()
    row = c.execute("SELECT password_hash,role,active FROM users WHERE username=?", (username,)).fetchone()
    if not row or not row[2] or not verify_password(password, row[0]):
        c.close()
        return None
    c.execute("UPDATE users SET last_login_at=CURRENT_TIMESTAMP WHERE username=?", (username,))
    c.commit()
    c.close()
    return {"username": username, "role": row[1]}


def create_session(username):
    token = secrets.token_urlsafe(32)
    c = get_conn()
    c.execute("INSERT INTO sessions(token,username) VALUES(?,?)", (token, username))
    c.commit()
    c.close()
    return token


def get_session_user(token):
    c = get_conn()
    row = c.execute("""SELECT u.username,u.role FROM sessions s
                     JOIN users u ON u.username=s.username
                     WHERE s.token=? AND u.active=1
                       AND s.created_at >= datetime('now', '-7 days')""", (token,)).fetchone()
    c.close()
    return {"username": row[0], "role": row[1]} if row else None


def revoke_session(token):
    c = get_conn()
    c.execute("DELETE FROM sessions WHERE token=?", (token,))
    c.commit()
    c.close()


def get_user_role(username):
    c = get_conn()
    row = c.execute("SELECT role FROM users WHERE username=? AND active=1", (username,)).fetchone()
    c.close()
    return row[0] if row else None


def create_managed_user(username, password, role="user"):
    c = get_conn()
    try:
        c.execute("INSERT INTO users(username,password_hash,role,active) VALUES(?,?,?,1)",
                  (username, hash_password(password), role))
        c.commit()
        return True
    except sqlite3.IntegrityError:
        return False
    finally:
        c.close()


def reset_user_password(username, password):
    c = get_conn()
    result = c.execute("UPDATE users SET password_hash=? WHERE username=?", (hash_password(password), username))
    if result.rowcount:
        c.execute("DELETE FROM sessions WHERE username=?", (username,))
    c.commit()
    c.close()
    return bool(result.rowcount)


def set_user_active(username, active):
    c = get_conn()
    result = c.execute("UPDATE users SET active=? WHERE username=?", (1 if active else 0, username))
    if result.rowcount and not active:
        c.execute("DELETE FROM sessions WHERE username=?", (username,))
    c.commit()
    c.close()
    return bool(result.rowcount)


def list_user_stats():
    c = get_conn()
    rows = c.execute("""SELECT u.username,u.role,u.active,u.created_at,u.last_login_at,COUNT(a.id)
                      FROM users u LEFT JOIN analysis a ON a.username=u.username
                      GROUP BY u.username,u.role,u.active,u.created_at,u.last_login_at
                      ORDER BY CASE WHEN u.role='admin' THEN 0 ELSE 1 END,u.username""").fetchall()
    c.close()
    return [{"username": row[0], "role": row[1], "active": bool(row[2]),
             "created_at": row[3], "last_login_at": row[4], "analysis_count": int(row[5])}
            for row in rows]


def record_chat_usage(username, role, input_chars=0, output_chars=0, status="ok"):
    c = get_conn()
    c.execute("""INSERT INTO chat_usage(username,role,input_chars,output_chars,status)
                 VALUES(?,?,?,?,?)""",
              (username, role, int(input_chars or 0), int(output_chars or 0), status))
    c.commit()
    c.close()


def get_chat_usage_today(username):
    c = get_conn()
    row = c.execute("""SELECT COUNT(*),COALESCE(SUM(input_chars),0),COALESCE(SUM(output_chars),0)
                       FROM chat_usage
                       WHERE username=? AND status='ok'
                         AND date(datetime(created_at,'+8 hours'))=date('now','+8 hours')""",
                    (username,)).fetchone()
    c.close()
    return {"count": int(row[0]), "input_chars": int(row[1]), "output_chars": int(row[2])}


def get_chat_usage_summary():
    c = get_conn()
    rows = c.execute("""SELECT username,COUNT(*),COALESCE(SUM(input_chars),0),
                               COALESCE(SUM(output_chars),0),MAX(created_at)
                        FROM chat_usage WHERE status='ok' GROUP BY username
                        ORDER BY COUNT(*) DESC""").fetchall()
    c.close()
    return [{"username": row[0], "chat_count": int(row[1]),
             "input_chars": int(row[2]), "output_chars": int(row[3]),
             "last_chat_at": row[4]} for row in rows]


def get_chat_quota_status(username, request_date):
    c = get_conn()
    approved = c.execute("""SELECT COALESCE(SUM(requested_extra),0)
                            FROM chat_quota_requests
                            WHERE username=? AND request_date=? AND status='approved'""",
                         (username, request_date)).fetchone()[0]
    pending = c.execute("""SELECT id,requested_extra,reason,created_at
                           FROM chat_quota_requests
                           WHERE username=? AND request_date=? AND status='pending'
                           ORDER BY id DESC LIMIT 1""", (username, request_date)).fetchone()
    c.close()
    return {
        "approved_extra": int(approved or 0),
        "pending": ({"id": pending[0], "requested_extra": int(pending[1]),
                     "reason": pending[2] or "", "created_at": pending[3]} if pending else None),
    }


def create_chat_quota_request(username, request_date, requested_extra, reason=""):
    c = get_conn()
    pending = c.execute("""SELECT id FROM chat_quota_requests
                           WHERE username=? AND request_date=? AND status='pending'
                           ORDER BY id DESC LIMIT 1""", (username, request_date)).fetchone()
    if pending:
        c.close()
        return None
    cur = c.execute("""INSERT INTO chat_quota_requests
                       (username,request_date,requested_extra,reason,status)
                       VALUES(?,?,?,?, 'pending')""",
                    (username, request_date, int(requested_extra), reason or ""))
    c.commit()
    request_id = cur.lastrowid
    c.close()
    return request_id


def list_chat_quota_requests(limit=100):
    c = get_conn()
    rows = c.execute("""SELECT id,username,request_date,requested_extra,reason,status,
                               reviewed_by,reviewed_at,created_at
                        FROM chat_quota_requests
                        ORDER BY CASE status WHEN 'pending' THEN 0 ELSE 1 END,id DESC
                        LIMIT ?""", (int(limit),)).fetchall()
    c.close()
    return [{"id": row[0], "username": row[1], "request_date": row[2],
             "requested_extra": int(row[3]), "reason": row[4] or "", "status": row[5],
             "reviewed_by": row[6], "reviewed_at": row[7], "created_at": row[8]}
            for row in rows]


def review_chat_quota_request(request_id, admin, approved):
    status = "approved" if approved else "rejected"
    c = get_conn()
    cur = c.execute("""UPDATE chat_quota_requests
                       SET status=?,reviewed_by=?,reviewed_at=CURRENT_TIMESTAMP
                       WHERE id=? AND status='pending'""", (status, admin, int(request_id)))
    c.commit()
    changed = bool(cur.rowcount)
    c.close()
    return changed


def save_result(file_id, report, metrics, warnings, trace_list, title="", question="", username="user"):
    c = get_conn()
    c.execute("INSERT INTO analysis(file_id,report,metrics,warnings,title,question,username) VALUES(?,?,?,?,?,?,?)",
              (file_id, report, json.dumps(metrics, ensure_ascii=False),
               json.dumps(warnings, ensure_ascii=False), title, question, username))
    for t in trace_list:
        c.execute("INSERT INTO trace(file_id,node,payload) VALUES(?,?,?)",
                  (file_id, t.get("node", ""), json.dumps(t, ensure_ascii=False)))
    c.commit()
    c.close()


def get_trace(file_id):
    c = get_conn()
    rows = c.execute("SELECT node,payload FROM trace WHERE file_id=? ORDER BY id", (file_id,)).fetchall()
    c.close()
    return [{"node": r[0], **json.loads(r[1])} for r in rows]


if __name__ == "__main__":
    init_db()
    print("db ok:", DB_PATH)