"""Password login toggle (change disable-password-login-by-default). No network, fake client files only."""

import json
import re
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
from werkzeug.security import generate_password_hash

from guided_notes import create_app, google_login
from guided_notes.config import load_config
from guided_notes.db import get_db, init_db


HOST = "localhost:5000"
BASE = f"http://{HOST}"
CLIENT_ID = "toggle-client-id.apps.googleusercontent.com"
FAKE_SECRET = "FAKE-TOGGLE-SECRET-never-shown-71c2"
REPO_ROOT = Path(__file__).resolve().parents[1]
ENV = google_login.CLIENT_SECRETS_ENV
DISABLED_CODE = "PASSWORD_LOGIN_DISABLED"
PASSWORD_FORM = 'action="/login"'
HINT = "GUIDED_NOTES_PASSWORD_LOGIN=1"
REQUIRED = {"GUIDED_NOTES_SECRET_KEY": "pytest-toggle-key", "GUIDED_NOTES_DATABASE": "unused.sqlite3"}


@pytest.fixture
def disabled_app(tmp_path, monkeypatch):
    """App built exactly like production with the toggle unset."""
    monkeypatch.setenv("GUIDED_NOTES_SECRET_KEY", "pytest-toggle-key")
    monkeypatch.setenv("GUIDED_NOTES_DATABASE", str(tmp_path / "toggle.sqlite3"))
    monkeypatch.delenv("GUIDED_NOTES_PASSWORD_LOGIN", raising=False)
    monkeypatch.delenv("GUIDED_NOTES_DEMO_CATALOG", raising=False)
    monkeypatch.delenv(ENV, raising=False)
    application = create_app({"TESTING": True})
    with application.app_context():
        init_db()
    return application


def write_client_file(tmp_path, monkeypatch):
    path = tmp_path / "toggle-web-client.json"
    path.write_text(json.dumps({"web": {
        "client_id": CLIENT_ID,
        "client_secret": FAKE_SECRET,
        "auth_uri": "https://accounts.google.com/o/oauth2/auth",
        "token_uri": "https://oauth2.googleapis.com/token",
        "redirect_uris": [f"http://{host}/auth/google/callback" for host in google_login.ALLOWED_HOSTS],
    }}), encoding="utf-8")
    monkeypatch.setenv(ENV, str(path))
    return path


class FakeGoogle:
    def __init__(self, app, sub="toggle-sub-1"):
        self.sub = sub
        self.nonce = None
        app.config["GOOGLE_LOGIN_TOKEN_EXCHANGE"] = lambda token_uri, form: {"id_token": f"fake-{form['code']}"}
        app.config["GOOGLE_LOGIN_ID_TOKEN_VERIFIER"] = self.verify

    def verify(self, token, client_id):
        return {"iss": "https://accounts.google.com", "aud": client_id, "sub": self.sub,
                "email": "toggle@example.com", "nonce": self.nonce}


def csrf(client, path="/login"):
    page = client.get(path, base_url=BASE)
    match = re.search(rb'name="csrf_token" value="([^"]+)"', page.data)
    assert match, page.data
    return match.group(1).decode()


def add_password_teacher(app, username="pw-teacher", password="pw-secret"):
    with app.app_context():
        db = get_db()
        db.execute("INSERT INTO teachers(username, password_hash) VALUES (?, ?)",
                   (username, generate_password_hash(password)))
        db.commit()


def password_login(client, username, password):
    return client.post("/login", data={"csrf_token": csrf(client), "username": username, "password": password},
                       base_url=BASE)


def begin_google(client):
    response = client.post("/auth/google/start", data={"csrf_token": csrf(client)}, base_url=BASE)
    assert response.status_code == 302, response.data.decode()
    return {key: values[0] for key, values in parse_qs(urlparse(response.headers["Location"]).query).items()}


def teacher_count(app):
    with app.app_context():
        return get_db().execute("SELECT COUNT(*) FROM teachers").fetchone()[0]


# ---------------------------------------------------------------- configuration


@pytest.mark.parametrize("value, expected", [
    (None, False), ("true", False), ("0", False), ("", False), (" 1", False), ("1", True),
])
def test_toggle_is_enabled_only_for_exact_one(value, expected):
    environ = dict(REQUIRED)
    if value is not None:
        environ["GUIDED_NOTES_PASSWORD_LOGIN"] = value
    assert load_config(environ)["PASSWORD_LOGIN_ENABLED"] is expected


def test_override_config_wins_over_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("GUIDED_NOTES_SECRET_KEY", "pytest-toggle-key")
    monkeypatch.setenv("GUIDED_NOTES_DATABASE", str(tmp_path / "override.sqlite3"))
    monkeypatch.setenv("GUIDED_NOTES_PASSWORD_LOGIN", "1")
    off = create_app({"TESTING": True, "PASSWORD_LOGIN_ENABLED": False})
    with off.app_context():
        init_db()
    assert PASSWORD_FORM not in off.test_client().get("/login", base_url=BASE).data.decode()

    monkeypatch.delenv("GUIDED_NOTES_PASSWORD_LOGIN")
    on = create_app({"TESTING": True, "PASSWORD_LOGIN_ENABLED": True})
    assert PASSWORD_FORM in on.test_client().get("/login", base_url=BASE).data.decode()


@pytest.mark.parametrize("value", ["true", "0", ""])
def test_non_one_values_hide_password_form(tmp_path, monkeypatch, value):
    monkeypatch.setenv("GUIDED_NOTES_SECRET_KEY", "pytest-toggle-key")
    monkeypatch.setenv("GUIDED_NOTES_DATABASE", str(tmp_path / "values.sqlite3"))
    monkeypatch.setenv("GUIDED_NOTES_PASSWORD_LOGIN", value)
    application = create_app({"TESTING": True})
    with application.app_context():
        init_db()
    client = application.test_client()
    assert PASSWORD_FORM not in client.get("/login", base_url=BASE).data.decode()
    assert password_login(client, "nobody", "x").status_code == 403


# ---------------------------------------------------------------- login page


def test_disabled_login_page_only_shows_google(disabled_app, tmp_path, monkeypatch):
    write_client_file(tmp_path, monkeypatch)
    body = disabled_app.test_client().get("/login", base_url=BASE).data.decode()
    assert PASSWORD_FORM not in body
    assert 'name="password"' not in body
    assert '<button type="submit">使用 Google 登入</button>' in body
    assert HINT not in body


def test_enabled_login_page_keeps_both(app, client, tmp_path, monkeypatch):
    write_client_file(tmp_path, monkeypatch)
    body = client.get("/login", base_url=BASE).data.decode()
    assert PASSWORD_FORM in body
    assert '<button type="submit">使用 Google 登入</button>' in body
    assert HINT not in body
    unavailable = client.get("/login", base_url="http://example.test:5000").data.decode()
    assert PASSWORD_FORM in unavailable
    assert HINT not in unavailable


@pytest.mark.parametrize("setup", ["unset", "missing", "in_repo", "bad_host"])
def test_disabled_and_google_unavailable_shows_reason_and_hint(disabled_app, tmp_path, monkeypatch, setup):
    base = BASE
    if setup == "missing":
        monkeypatch.setenv(ENV, str(tmp_path / "nope.json"))
    elif setup == "in_repo":
        monkeypatch.setenv(ENV, str(REPO_ROOT / "pyproject.toml"))
    elif setup == "bad_host":
        write_client_file(tmp_path, monkeypatch)
        base = "http://example.test:5000"
    page = disabled_app.test_client().get("/login", base_url=base)
    body = page.data.decode()
    assert page.status_code == 200
    with disabled_app.app_context():
        reason = google_login.unavailable_reason(urlparse(base).netloc)
    assert reason and reason in body
    assert HINT in body
    assert PASSWORD_FORM not in body
    assert re.search(r"<button[^>]*disabled[^>]*>使用 Google 登入</button>", body)
    for secret_text in (str(tmp_path), str(REPO_ROOT), "pyproject.toml", FAKE_SECRET, "nope.json"):
        assert secret_text not in body


def test_unset_reason_no_longer_suggests_password_login(disabled_app):
    body = disabled_app.test_client().get("/login", base_url=BASE).data.decode()
    assert "目前無法使用 Google 登入" in body
    assert "請改用帳號密碼登入" not in body


# ---------------------------------------------------------------- POST /login


def test_disabled_rejects_correct_credentials(disabled_app):
    add_password_teacher(disabled_app)
    client = disabled_app.test_client()
    response = password_login(client, "pw-teacher", "pw-secret")
    body = response.data.decode()
    assert response.status_code == 403
    assert f"<strong>{DISABLED_CODE}</strong>" in body
    assert "本系統僅提供 Google 登入" in body
    assert PASSWORD_FORM not in body
    with client.session_transaction() as session:
        assert "teacher_id" not in session
    home = client.get("/teacher", base_url=BASE)
    assert home.status_code == 302 and home.headers["Location"].endswith("/login")


def test_disabled_response_does_not_depend_on_credentials(disabled_app):
    add_password_teacher(disabled_app)
    responses = [
        password_login(disabled_app.test_client(), username, password)
        for username, password in (("pw-teacher", "pw-secret"), ("pw-teacher", "wrong"), ("missing", "x"))
    ]
    assert {response.status_code for response in responses} == {403}
    bodies = {response.data.decode().replace(csrf_value(response), "") for response in responses}
    assert len(bodies) == 1
    assert "LOGIN_FAILED" not in bodies.pop()


def csrf_value(response):
    return re.search(r'name="csrf_token" value="([^"]+)"', response.data.decode()).group(1)


def test_disabled_keeps_existing_session_unchanged(disabled_app, tmp_path, monkeypatch):
    write_client_file(tmp_path, monkeypatch)
    google = FakeGoogle(disabled_app)
    client = disabled_app.test_client()
    query = begin_google(client)
    google.nonce = query["nonce"]
    client.get("/auth/google/callback", query_string={"state": query["state"], "code": "c1"}, base_url=BASE)
    with client.session_transaction() as session:
        teacher_id = session["teacher_id"]
    with disabled_app.app_context():
        username = get_db().execute("SELECT username FROM teachers WHERE id = ?", (teacher_id,)).fetchone()[0]
    response = client.post("/login", data={"csrf_token": csrf(client, "/teacher"), "username": username,
                                           "password": "anything"}, base_url=BASE)
    assert response.status_code == 403
    assert DISABLED_CODE in response.data.decode()
    with client.session_transaction() as session:
        assert session["teacher_id"] == teacher_id


def test_disabled_still_requires_csrf(disabled_app):
    response = disabled_app.test_client().post("/login", data={"username": "a", "password": "b"}, base_url=BASE)
    assert response.status_code != 403
    assert DISABLED_CODE not in response.data.decode()


# ---------------------------------------------------------------- Google login while disabled


def test_google_first_login_works_while_disabled(disabled_app, tmp_path, monkeypatch):
    write_client_file(tmp_path, monkeypatch)
    google = FakeGoogle(disabled_app)
    client = disabled_app.test_client()
    before = teacher_count(disabled_app)
    query = begin_google(client)
    google.nonce = query["nonce"]
    response = client.get("/auth/google/callback", query_string={"state": query["state"], "code": "c1"},
                          base_url=BASE)
    assert response.status_code == 302 and response.headers["Location"].endswith("/teacher")
    assert teacher_count(disabled_app) == before + 1
    assert client.get("/teacher", base_url=BASE).status_code == 200


def test_google_cancel_page_has_no_password_form_while_disabled(disabled_app, tmp_path, monkeypatch):
    write_client_file(tmp_path, monkeypatch)
    FakeGoogle(disabled_app)
    client = disabled_app.test_client()
    query = begin_google(client)
    response = client.get("/auth/google/callback", query_string={"state": query["state"], "error": "access_denied"},
                          base_url=BASE)
    body = response.data.decode()
    assert "<strong>GOOGLE_LOGIN_CANCELLED</strong>" in body
    assert PASSWORD_FORM not in body
    with client.session_transaction() as session:
        assert "teacher_id" not in session



def test_google_tampered_state_page_has_no_password_form_while_disabled(disabled_app, tmp_path, monkeypatch):
    write_client_file(tmp_path, monkeypatch)
    google = FakeGoogle(disabled_app)
    client = disabled_app.test_client()
    before = teacher_count(disabled_app)
    query = begin_google(client)
    google.nonce = query["nonce"]
    response = client.get("/auth/google/callback", query_string={"state": query["state"] + "-tampered", "code": "c1"},
                          base_url=BASE)
    body = response.data.decode()
    assert "<strong>GOOGLE_LOGIN_FAILED</strong>" in body
    assert PASSWORD_FORM not in body
    assert teacher_count(disabled_app) == before
    with client.session_transaction() as session:
        assert "teacher_id" not in session
    assert client.get("/teacher", base_url=BASE).status_code == 302

# ---------------------------------------------------------------- create-teacher


def test_create_teacher_still_works_while_disabled(disabled_app):
    result = disabled_app.test_cli_runner().invoke(
        args=["auth", "create-teacher", "cli-off"], input="off-pass-123\noff-pass-123\n"
    )
    assert result.exit_code == 0, result.output
    assert "建立完成" in result.output
    with disabled_app.app_context():
        row = get_db().execute("SELECT password_hash FROM teachers WHERE username='cli-off'").fetchone()
    assert row is not None and row[0] != "off-pass-123"
    assert password_login(disabled_app.test_client(), "cli-off", "off-pass-123").status_code == 403


@pytest.mark.parametrize("enabled", [True, False])
def test_google_section_has_label_without_heading(app, enabled):
    app.config["PASSWORD_LOGIN_ENABLED"] = enabled
    body = app.test_client().get("/login", base_url=BASE).data.decode()
    assert "使用 Google 帳號" not in body
    assert "google-login-heading" not in body
    assert '<section aria-label="Google 登入">' in body
