from pathlib import Path
import pytest
from fastapi.testclient import TestClient

from api import main
from db import db


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    monkeypatch.setattr(main, "BALANCE_SETTINGS_PATH", str(tmp_path / "runtime_settings.json"))
    db.init_db()
    with TestClient(main.app) as test_client:
        yield test_client


def login(client, username, password):
    response = client.post("/login", data={"username": username, "password": password})
    assert response.status_code == 200
    return {"Authorization": "Bearer " + response.json()["token"]}


def test_login_and_admin_role(client):
    assert client.post("/login", data={"username": "admin", "password": "bad"}).status_code == 401
    user_headers = login(client, "user", "user")
    admin_headers = login(client, "admin", "admin")
    assert client.get("/admin/stats", headers=user_headers).status_code == 403
    assert client.post("/admin/balance-threshold", data={"threshold": "12"}, headers=admin_headers).status_code == 200


def test_analysis_routes_require_login(client):
    requests = [
        ("get", "/history"),
        ("get", "/result/missing"),
        ("get", "/trace/missing"),
        ("post", "/analyze"),
        ("post", "/analyze_stream"),
        ("post", "/extract_preview"),
    ]
    for method, path in requests:
        response = getattr(client, method)(path)
        assert response.status_code == 401, (method, path, response.text)


def test_history_and_result_are_isolated_by_user(client):
    db.save_result("user-file", "user report", {}, [], [{"node": "extract"}], username="user")
    db.save_result("admin-file", "admin report", {}, [], [{"node": "extract"}], username="admin")
    user_headers = login(client, "user", "user")
    admin_headers = login(client, "admin", "admin")

    user_history = client.get("/history", headers=user_headers)
    assert user_history.status_code == 200
    assert [item["file_id"] for item in user_history.json()] == ["user-file"]
    assert "username" not in user_history.json()[0]

    admin_history = client.get("/history", headers=admin_headers)
    assert admin_history.status_code == 200
    assert {item["file_id"] for item in admin_history.json()} == {"user-file", "admin-file"}
    assert {item["username"] for item in admin_history.json()} == {"user", "admin"}

    assert client.get("/result/admin-file", headers=user_headers).status_code == 403
    assert client.get("/trace/admin-file", headers=user_headers).status_code == 403
    assert client.get("/result/admin-file", headers=admin_headers).status_code == 200
    assert client.get("/trace/admin-file", headers=admin_headers).status_code == 200



def test_passwords_are_hashed_and_session_can_logout(client):
    connection = db.get_conn()
    stored = connection.execute("SELECT password_hash FROM users WHERE username='user'").fetchone()[0]
    connection.close()
    assert stored != "user"
    assert stored.startswith("pbkdf2_sha256$")

    headers = login(client, "user", "user")
    assert client.get("/session", headers=headers).status_code == 200
    assert client.post("/logout", headers=headers).status_code == 200
    assert client.get("/session", headers=headers).status_code == 401


def test_upload_validation_and_preview_cleanup(client, tmp_path, monkeypatch):
    headers = login(client, "user", "user")
    monkeypatch.setattr(main, "UPLOAD_DIR", str(tmp_path / "uploads"))
    Path(main.UPLOAD_DIR).mkdir(parents=True, exist_ok=True)

    unsupported = client.post("/extract_preview", headers=headers,
                              files={"file": ("report.txt", b"text", "text/plain")})
    assert unsupported.status_code == 400

    wrong_signature = client.post("/extract_preview", headers=headers,
                                  files={"file": ("report.pdf", b"not a pdf", "application/pdf")})
    assert wrong_signature.status_code == 400

    monkeypatch.setattr(main, "MAX_UPLOAD_BYTES", 8)
    too_large = client.post("/extract_preview", headers=headers,
                            files={"file": ("report.pdf", b"%PDF-12345", "application/pdf")})
    assert too_large.status_code == 413

    monkeypatch.setattr(main, "MAX_UPLOAD_BYTES", 1024)
    monkeypatch.setattr(main, "extract_agent", lambda state: {
        "tables": {"balance": {"????": "1"}, "income": {"????": "1"}, "cashflow": {}},
        "extraction_ok": True, "raw_text": "mock OCR", "trace": []
    })
    valid = client.post("/extract_preview", headers=headers,
                        files={"file": ("report.pdf", b"%PDF-1.4 mock", "application/pdf")})
    assert valid.status_code == 200
    assert valid.json()["extraction_ok"] is True
    assert list(Path(main.UPLOAD_DIR).iterdir()) == []



def test_public_registration_is_always_normal_user(client):
    weak = client.post("/register", data={"username": "guest_1", "password": "123"})
    assert weak.status_code == 400

    registered = client.post("/register", data={"username": "guest_1", "password": "guest123", "role": "admin"})
    assert registered.status_code == 200
    assert registered.json()["role"] == "user"
    assert client.post("/register", data={"username": "guest_1", "password": "guest123"}).status_code == 409
    assert client.post("/register", data={"username": "admin", "password": "changed123"}).status_code == 409

    login_response = client.post("/login", data={"username": "guest_1", "password": "guest123"})
    assert login_response.status_code == 200
    assert login_response.json()["role"] == "user"
    headers = {"Authorization": "Bearer " + login_response.json()["token"]}
    assert client.get("/admin/users", headers=headers).status_code == 403


def test_admin_can_create_another_admin(client):
    admin_headers = login(client, "admin", "admin")
    invalid = client.post("/admin/users", headers=admin_headers,
                          data={"username": "manager_1", "password": "manager123", "role": "owner"})
    assert invalid.status_code == 400

    created = client.post("/admin/users", headers=admin_headers,
                          data={"username": "manager_1", "password": "manager123", "role": "admin"})
    assert created.status_code == 200
    assert created.json()["role"] == "admin"

    manager_login = client.post("/login", data={"username": "manager_1", "password": "manager123"})
    assert manager_login.status_code == 200
    assert manager_login.json()["role"] == "admin"
    manager_headers = {"Authorization": "Bearer " + manager_login.json()["token"]}
    assert client.get("/admin/users", headers=manager_headers).status_code == 200
    assert client.post("/admin/users/manager_1/status", headers=manager_headers,
                       data={"active": "false"}).status_code == 400
    assert client.post("/admin/users/manager_1/reset-password", headers=manager_headers,
                       data={"password": "newmanager123"}).status_code == 400

def test_admin_user_management(client):
    user_headers = login(client, "user", "user")
    admin_headers = login(client, "admin", "admin")
    assert client.get("/admin/users", headers=user_headers).status_code == 403

    initial = client.get("/admin/users", headers=admin_headers)
    assert initial.status_code == 200
    initial_users = {item["username"]: item for item in initial.json()}
    assert initial_users["admin"]["protected"] is True
    assert initial_users["user"]["protected"] is True
    assert initial_users["admin"]["role"] == "admin"
    assert initial_users["user"]["role"] == "user"

    created = client.post("/admin/users", headers=admin_headers,
                          data={"username": "analyst_1", "password": "secret123"})
    assert created.status_code == 200
    assert created.json()["role"] == "user"
    assert client.post("/admin/users", headers=admin_headers,
                       data={"username": "analyst_1", "password": "secret123"}).status_code == 409

    analyst_headers = login(client, "analyst_1", "secret123")
    db.save_result("analyst-file", "report", {}, [], [], username="analyst_1")
    users = {item["username"]: item for item in client.get("/admin/users", headers=admin_headers).json()}
    assert users["analyst_1"]["analysis_count"] == 1
    assert users["analyst_1"]["last_login_at"]
    assert users["analyst_1"]["active"] is True
    assert users["analyst_1"]["protected"] is False

    reset = client.post("/admin/users/analyst_1/reset-password", headers=admin_headers,
                        data={"password": "newsecret456"})
    assert reset.status_code == 200
    assert client.get("/session", headers=analyst_headers).status_code == 401
    assert client.post("/login", data={"username": "analyst_1", "password": "secret123"}).status_code == 401
    analyst_headers = login(client, "analyst_1", "newsecret456")

    disabled = client.post("/admin/users/analyst_1/status", headers=admin_headers, data={"active": "false"})
    assert disabled.status_code == 200
    assert client.get("/session", headers=analyst_headers).status_code == 401
    assert client.post("/login", data={"username": "analyst_1", "password": "newsecret456"}).status_code == 401

    enabled = client.post("/admin/users/analyst_1/status", headers=admin_headers, data={"active": "true"})
    assert enabled.status_code == 200
    assert client.post("/login", data={"username": "analyst_1", "password": "newsecret456"}).status_code == 200

    for protected in ["admin", "user"]:
        assert client.post(f"/admin/users/{protected}/status", headers=admin_headers,
                           data={"active": "false"}).status_code == 400
        assert client.post(f"/admin/users/{protected}/reset-password", headers=admin_headers,
                           data={"password": "changed123"}).status_code == 400

def test_balance_status_hides_amounts(client, monkeypatch):
    monkeypatch.setattr(main, "_query_balances", lambda: {
        "deepseek": {"total": "8.50", "topped_up": "5"},
        "siliconflow": {"total": "20", "charge": "10"},
        "alert_threshold": 10,
        "alerts": [{"provider": "DeepSeek", "balance": "8.50", "threshold": 10}],
    })
    headers = login(client, "user", "user")
    response = client.get("/balance-status", headers=headers)
    assert response.status_code == 200
    assert response.json() == {
        "overall": "low",
        "services": [
            {"name": "DeepSeek", "status": "low"},
            {"name": "SiliconFlow", "status": "normal"},
        ],
    }
    serialized = response.text.lower()
    for sensitive in ["8.50", "20", "threshold", "topped_up", "charge", "balance"]:
        assert sensitive not in serialized


class _FakeChatChunk:
    def __init__(self, text):
        self.choices = [type("Choice", (), {"delta": type("Delta", (), {"content": text})()})()]


class _FakeDeepSeekClient:
    def __init__(self, *args, **kwargs):
        self.chat = type("Chat", (), {})()
        self.chat.completions = type("Completions", (), {
            "create": lambda _self, **kwargs: iter([_FakeChatChunk("mock "), _FakeChatChunk("answer")])
        })()


def test_embedded_chat_permissions_and_stream(client, monkeypatch):
    assert client.get("/chat/usage").status_code == 401
    user_headers = login(client, "user", "user")
    admin_headers = login(client, "admin", "admin")
    assert client.post("/chat/stream", headers=user_headers,
                       data={"message": "status", "context_type": "system"}).status_code == 403

    monkeypatch.setattr(main, "_query_balances", lambda: {
        "deepseek": {"total": "100"}, "alert_threshold": 10
    })
    monkeypatch.setattr(main, "OpenAI", _FakeDeepSeekClient)
    response = client.post("/chat/stream", headers=user_headers,
                           data={"message": "explain liquidity", "context_type": "general", "history": "[]"})
    assert response.status_code == 200
    assert "event: meta" in response.text
    assert "event: delta" in response.text
    assert "event: done" in response.text
    assert "mock answer" in response.text
    usage = client.get("/chat/usage", headers=user_headers).json()
    assert usage["today"]["count"] == 1
    assert usage["remaining"] == main.CHAT_DAILY_LIMIT - 1
    admin_usage = client.get("/chat/usage", headers=admin_headers).json()
    assert admin_usage["remaining"] is None
    assert any(row["username"] == "user" for row in admin_usage["users"])


def test_embedded_chat_balance_guard(client, monkeypatch):
    user_headers = login(client, "user", "user")
    monkeypatch.setattr(main, "_query_balances", lambda: {
        "deepseek": {"total": "1"}, "alert_threshold": 10
    })
    response = client.post("/chat/stream", headers=user_headers,
                           data={"message": "hello", "context_type": "general"})
    assert response.status_code == 503
    assert "DeepSeek" in response.json()["detail"]



def test_chat_quota_request_and_admin_review(client):
    user_headers = login(client, "user", "user")
    admin_headers = login(client, "admin", "admin")
    for _ in range(main.CHAT_DAILY_LIMIT):
        db.record_chat_usage("user", "user", 1, 1, "ok")

    usage = client.get("/chat/usage", headers=user_headers).json()
    assert usage["base_limit"] == 10
    assert usage["remaining"] == 0
    assert usage["pending_request"] is None

    requested = client.post("/chat/quota-request", headers=user_headers,
                            data={"requested_extra": "5", "reason": "continue report review"})
    assert requested.status_code == 200
    assert requested.json()["status"] == "pending"
    assert client.post("/chat/quota-request", headers=user_headers,
                       data={"requested_extra": "5"}).status_code == 409

    pending_usage = client.get("/chat/usage", headers=user_headers).json()
    assert pending_usage["pending_request"]["requested_extra"] == 5

    requests = client.get("/admin/chat/quota-requests", headers=admin_headers)
    assert requests.status_code == 200
    request_id = requests.json()[0]["id"]
    assert requests.json()[0]["status"] == "pending"

    reviewed = client.post(f"/admin/chat/quota-requests/{request_id}/review",
                           headers=admin_headers, data={"approved": "true"})
    assert reviewed.status_code == 200
    approved_usage = client.get("/chat/usage", headers=user_headers).json()
    assert approved_usage["approved_extra"] == 5
    assert approved_usage["effective_limit"] == 15
    assert approved_usage["remaining"] == 5

    admin_usage = client.get("/chat/usage", headers=admin_headers).json()
    assert admin_usage["remaining"] is None
    assert admin_usage["effective_limit"] is None



def test_chat_usage_is_scoped_and_resets_by_beijing_day(client):
    user_headers = login(client, "user", "user")
    admin_headers = login(client, "admin", "admin")
    connection = db.get_conn()
    connection.execute("""INSERT INTO chat_usage(username,role,input_chars,output_chars,status,created_at)
                          VALUES(?,?,?,?,?,datetime('now','-1 day'))""",
                      ("user", "user", 1, 1, "ok"))
    connection.commit()
    connection.close()
    db.record_chat_usage("user", "user", 2, 2, "ok")
    db.record_chat_usage("admin", "admin", 3, 3, "ok")

    user_usage = client.get("/chat/usage", headers=user_headers).json()
    admin_usage = client.get("/chat/usage", headers=admin_headers).json()
    assert user_usage["role"] == "user"
    assert user_usage["base_limit"] == 10
    assert user_usage["today"]["count"] == 1
    assert admin_usage["role"] == "admin"
    assert admin_usage["today"]["count"] == 1
    assert user_usage["scope_username"] == "user"
    assert admin_usage["scope_username"] == "admin"
    assert user_usage["day"] == main._beijing_date()
