"""Login switched on, end to end through the API."""

import pytest

from app.core.config import settings
from app.database.database import SessionLocal
from app.services import auth_service
from app.services.auth_service import AuthService
from tests.helpers import make_pdf

pytestmark = pytest.mark.db

PAGES = [
    "Section 1. Attendance\nEvery student shall maintain a minimum attendance of seventy five percent.",
    "Section 2. Leave\nA student may apply to the Dean for leave of absence for medical reasons.",
]


@pytest.fixture()
def auth_on(client, monkeypatch):
    monkeypatch.setattr(settings, "AUTH_ENABLED", True)
    monkeypatch.setattr(settings, "SECRET_KEY", "k" * 48)
    monkeypatch.setattr(auth_service, "throttle", auth_service.LoginThrottle())

    db = SessionLocal()
    try:
        service = AuthService()
        service.create_user(db, "dean", "dean-password", "admin", "Dean")
        service.create_user(db, "clerk", "clerk-password", "viewer")
        service.create_user(db, "tutor", "tutor-password", "viewer")
    finally:
        db.close()

    yield client
    client.cookies.clear()


def login(client, username, password):
    client.cookies.clear()
    return client.post("/api/auth/login", json={"username": username, "password": password})


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def test_session_reports_login_off_by_default(client):
    body = client.get("/api/auth/session").json()

    assert body == {"auth_enabled": False, "user": None}
    assert client.post("/api/auth/login", json={"username": "a", "password": "b"}).status_code == 404


def test_everything_but_health_needs_a_login(auth_on):
    client = auth_on

    assert client.get("/api/health").status_code == 200
    assert client.get("/api/auth/session").json() == {"auth_enabled": True, "user": None}

    for path in ("/api/documents", "/api/conversations", "/api/feedback"):
        assert client.get(path).status_code == 401, path

    assert client.post("/api/chat", json={"query": "attendance?"}).status_code == 401
    assert client.post("/api/search", json={"query": "attendance"}).status_code == 401


def test_login_sets_cookie_and_logout_clears_it(auth_on):
    client = auth_on
    response = login(client, "Dean", "dean-password")  # usernames ignore case

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["user"]["username"] == "dean"
    assert body["user"]["role"] == "admin"
    assert "password_hash" not in body["user"]
    assert "httponly" in response.headers["set-cookie"].lower()

    assert client.get("/api/auth/session").json()["user"]["username"] == "dean"
    assert client.get("/api/documents").status_code == 200

    client.post("/api/auth/logout")
    client.cookies.clear()
    assert client.get("/api/documents").status_code == 401


def test_wrong_password_and_throttle(auth_on):
    client = auth_on

    assert login(client, "dean", "nope").status_code == 401
    assert login(client, "nobody", "nope").status_code == 401

    for _ in range(auth_service.MAX_FAILURES):
        login(client, "clerk", "wrong")

    blocked = login(client, "clerk", "clerk-password")
    assert blocked.status_code == 401
    assert "Too many" in blocked.json()["detail"]


def test_bearer_token_works_for_scripts(auth_on):
    client = auth_on
    token = login(client, "clerk", "clerk-password").json()["token"]
    client.cookies.clear()

    assert client.get("/api/documents", headers=bearer(token)).status_code == 200
    assert client.get("/api/documents", headers=bearer(token + "x")).status_code == 401


def test_viewers_cannot_change_documents_or_read_feedback(auth_on, tmp_path):
    client = auth_on
    pdf = make_pdf(tmp_path / "rules.pdf", PAGES)

    login(client, "clerk", "clerk-password")

    with open(pdf, "rb") as handle:
        refused = client.post("/api/documents/upload", files=[("files", ("rules.pdf", handle, "application/pdf"))])
    assert refused.status_code == 403
    assert client.get("/api/feedback").status_code == 403
    assert client.get("/api/users").status_code == 403

    login(client, "dean", "dean-password")

    with open(pdf, "rb") as handle:
        uploaded = client.post("/api/documents/upload", files=[("files", ("rules.pdf", handle, "application/pdf"))])
    assert uploaded.status_code == 200, uploaded.text
    document_id = uploaded.json()[0]["id"]

    login(client, "clerk", "clerk-password")
    assert client.get(f"/api/documents/{document_id}").status_code == 200
    assert client.delete(f"/api/documents/{document_id}").status_code == 403
    assert client.patch(f"/api/documents/{document_id}", json={"original_filename": "x.pdf"}).status_code == 403

    answer = client.post("/api/chat", json={"query": "What attendance must students maintain?"})
    assert answer.status_code == 200, answer.text


def test_each_user_sees_only_their_own_conversations(auth_on, tmp_path):
    client = auth_on
    pdf = make_pdf(tmp_path / "rules.pdf", PAGES)

    login(client, "dean", "dean-password")
    with open(pdf, "rb") as handle:
        client.post("/api/documents/upload", files=[("files", ("rules.pdf", handle, "application/pdf"))])

    login(client, "clerk", "clerk-password")
    saved = client.post("/api/chat", json={"query": "What attendance must students maintain?"}).json()
    conversation_id = saved["conversation_id"]
    assert [c["id"] for c in client.get("/api/conversations").json()] == [conversation_id]

    login(client, "tutor", "tutor-password")
    assert client.get("/api/conversations").json() == []
    assert client.get(f"/api/conversations/{conversation_id}").status_code == 404
    assert client.delete(f"/api/conversations/{conversation_id}").status_code == 404
    assert client.post(
        f"/api/messages/{saved['message_id']}/feedback", json={"rating": -1}
    ).status_code == 404


def test_admin_manages_users_and_users_change_password(auth_on):
    client = auth_on

    login(client, "dean", "dean-password")
    created = client.post("/api/users", json={"username": "hod", "password": "hod-password", "role": "viewer"})
    assert created.status_code == 201, created.text
    assert client.post("/api/users", json={"username": "hod", "password": "hod-password"}).status_code == 400
    assert {u["username"] for u in client.get("/api/users").json()} == {"dean", "clerk", "tutor", "hod"}

    me = client.get("/api/auth/session").json()["user"]["id"]
    assert client.delete(f"/api/users/{me}").status_code == 400

    login(client, "hod", "hod-password")
    assert client.post(
        "/api/auth/password", json={"current_password": "wrong", "new_password": "new-password"}
    ).status_code == 400
    assert client.post(
        "/api/auth/password", json={"current_password": "hod-password", "new_password": "new-password"}
    ).status_code == 204

    assert login(client, "hod", "hod-password").status_code == 401
    assert login(client, "hod", "new-password").status_code == 200


def test_admin_is_created_from_settings_on_start(migrated_database, fake_models, monkeypatch):
    """Hosts without a shell (Vercel) set ADMIN_PASSWORD instead of running
    scripts.create_user."""

    from fastapi.testclient import TestClient
    from sqlalchemy import text

    from app.core.config import settings

    with migrated_database.begin() as connection:
        connection.execute(text("TRUNCATE TABLE users CASCADE"))

    monkeypatch.setattr(settings, "AUTH_ENABLED", True)
    monkeypatch.setattr(settings, "SECRET_KEY", "k" * 48)
    monkeypatch.setattr(settings, "ADMIN_USERNAME", "dean")
    monkeypatch.setattr(settings, "ADMIN_PASSWORD", "a-long-password")
    monkeypatch.setattr(settings, "RUN_MIGRATIONS_ON_START", True)

    import main

    with TestClient(main.app) as client:
        response = client.post("/api/auth/login", json={"username": "dean", "password": "a-long-password"})
        assert response.status_code == 200, response.text
        assert response.json()["user"]["role"] == "admin"

    # A second start leaves the existing admin alone.
    with TestClient(main.app):
        pass

    with migrated_database.begin() as connection:
        assert connection.execute(text("SELECT count(*) FROM users")).scalar() == 1


def test_bootstrap_hides_lists_until_signed_in(auth_on):
    client = auth_on
    client.cookies.clear()

    body = client.get("/api/bootstrap").json()
    assert body["session"] == {"auth_enabled": True, "user": None}
    assert body["conversations"] is None and body["documents"] is None
    assert body["info"]["auth_enabled"] is True

    login(client, "dean", "dean-password")
    response = client.get("/api/bootstrap")
    body = response.json()
    assert body["session"]["user"]["username"] == "dean"
    assert isinstance(body["conversations"], list)
    assert isinstance(body["documents"], list)
    assert response.headers["cache-control"] == "no-store"


def test_half_used_session_gets_a_fresh_cookie(auth_on, monkeypatch):
    client = auth_on
    login(client, "dean", "dean-password")

    # A fresh session is left alone.
    assert "set-cookie" not in client.get("/api/auth/session").headers

    dean = client.get("/api/auth/session").json()["user"]["id"]
    client.cookies.clear()
    client.cookies.set("kh_session", auth_service.make_token(dean, hours=1))

    renewed = client.get("/api/bootstrap")
    assert "kh_session=" in renewed.headers["set-cookie"]
