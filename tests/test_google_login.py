"""Teacher Google sign-in (change add-google-teacher-login). No network, fake client files only."""

import base64
import hashlib
import json
import logging
import os
import re
import sqlite3
import threading
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
from werkzeug.security import generate_password_hash

from guided_notes import activities, google_login
from guided_notes.db import get_db, init_db


HOST = "localhost:5000"
CLIENT_ID = "test-client-id.apps.googleusercontent.com"
FAKE_SECRET = "FAKE-CLIENT-SECRET-do-not-log-9f3a"
TOKEN_URI = "https://oauth2.googleapis.com/token"
ENV = google_login.CLIENT_SECRETS_ENV
REPO_ROOT = Path(__file__).resolve().parents[1]


# ---------------------------------------------------------------- fixtures and helpers


@pytest.fixture(autouse=True)
def isolated_environment(monkeypatch):
    monkeypatch.delenv(ENV, raising=False)
    monkeypatch.delenv("OAUTHLIB_INSECURE_TRANSPORT", raising=False)
    monkeypatch.delenv("OAUTHLIB_RELAX_TOKEN_SCOPE", raising=False)


def write_client_file(tmp_path, monkeypatch, *, kind="web", token_uri=TOKEN_URI, name="web-client.json"):
    path = tmp_path / name
    path.write_text(json.dumps({kind: {
        "client_id": CLIENT_ID,
        "client_secret": FAKE_SECRET,
        "auth_uri": "https://accounts.google.com/o/oauth2/auth",
        "token_uri": token_uri,
        "redirect_uris": [f"http://{host}/auth/google/callback" for host in google_login.ALLOWED_HOSTS],
    }}), encoding="utf-8")
    monkeypatch.setenv(ENV, str(path))
    return path


@pytest.fixture
def client_file(tmp_path, monkeypatch):
    return write_client_file(tmp_path, monkeypatch)


class FakeGoogle:
    """Stands in for Google's token endpoint and ID token verification."""

    def __init__(self, app):
        self.sub = "google-sub-1"
        self.email = "teacher.one@example.com"
        self.iss = "https://accounts.google.com"
        self.nonce = None
        self.extra = {}
        self.exchanges = []
        self.verified = []
        app.config["GOOGLE_LOGIN_TOKEN_EXCHANGE"] = self.exchange
        app.config["GOOGLE_LOGIN_ID_TOKEN_VERIFIER"] = self.verify

    def exchange(self, token_uri, form):
        self.exchanges.append((token_uri, dict(form)))
        return {"id_token": f"fake-id-token-{form['code']}", "access_token": "fake-access"}

    def verify(self, token, client_id):
        self.verified.append((token, client_id))
        claims = {"iss": self.iss, "aud": client_id, "sub": self.sub, "email": self.email, "nonce": self.nonce}
        claims.update(self.extra)
        return {key: value for key, value in claims.items() if value is not None}


@pytest.fixture
def google(app, client_file):
    return FakeGoogle(app)


def base(host=HOST):
    return f"http://{host}"


def csrf(client, host=HOST, path="/login"):
    page = client.get(path, base_url=base(host))
    match = re.search(rb'name="csrf_token" value="([^"]+)"', page.data)
    assert match, page.data
    return match.group(1).decode()


def begin(client, host=HOST):
    response = client.post("/auth/google/start", data={"csrf_token": csrf(client, host)}, base_url=base(host))
    assert response.status_code == 302, response.data.decode()
    query = parse_qs(urlparse(response.headers["Location"]).query)
    return {key: values[0] for key, values in query.items()}


def callback(client, params, host=HOST):
    return client.get("/auth/google/callback", query_string=params, base_url=base(host))


def finish(client, google, query, host=HOST, code="auth-code-1"):
    google.nonce = query["nonce"]
    return callback(client, {"state": query["state"], "code": code}, host)


def login_google(client, google, *, sub=None, email=None, host=HOST):
    if sub is not None:
        google.sub = sub
    if email is not None:
        google.email = email
    response = finish(client, google, begin(client, host), host)
    assert response.status_code == 302, response.data.decode()
    assert response.headers["Location"].endswith("/teacher")
    with client.session_transaction() as session:
        return session["teacher_id"]


def count(app, table):
    with app.app_context():
        return get_db().execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def attempts(app):
    with app.app_context():
        return [dict(row) for row in get_db().execute("SELECT * FROM google_login_attempts")]


def logged_in(client, host=HOST):
    return client.get("/teacher", base_url=base(host)).status_code == 200


def password_teacher(app, username="pw-teacher", password="pw-secret"):
    with app.app_context():
        db = get_db()
        cursor = db.execute(
            "INSERT INTO teachers(username, password_hash) VALUES (?, ?)", (username, generate_password_hash(password))
        )
        db.commit()
        return cursor.lastrowid


def password_login(client, username, password, host=HOST):
    return client.post("/login", data={"csrf_token": csrf(client, host), "username": username, "password": password},
                       base_url=base(host))


def logout(client, host=HOST):
    token = csrf(client, host, "/teacher")
    return client.post("/logout", data={"csrf_token": token}, base_url=base(host))


def create_course_and_classroom(client, name, host=HOST):
    token = csrf(client, host, "/activities/teacher/courses")
    course = client.post("/activities/teacher/courses", data={"csrf_token": token, "name": name}, base_url=base(host))
    assert course.status_code == 302
    course_path = urlparse(course.headers["Location"]).path
    room = client.post(f"{course_path}/classrooms", data={"csrf_token": token, "name": f"{name}-課堂"},
                       base_url=base(host))
    assert room.status_code == 302
    return course_path, urlparse(room.headers["Location"]).path


def assert_failed(response, code="GOOGLE_LOGIN_FAILED"):
    body = response.data.decode()
    assert response.status_code == 400, body
    assert code in body
    assert "使用 Google 登入" in body


# ---------------------------------------------------------------- 1. tables and configuration


def test_init_db_adds_google_tables_and_keeps_existing_data(app):
    teacher_id = password_teacher(app)
    with app.app_context():
        course = activities.create_course(teacher_id, "既有課程")
        activities.create_classroom(teacher_id, course, "既有課堂")
        db = get_db()
        before = {table: [tuple(row) for row in db.execute(f"SELECT * FROM {table} ORDER BY rowid")]
                  for table in ("teachers", "courses", "classrooms")}
    with app.app_context():
        init_db()
        init_db()
        db = get_db()
        after = {table: [tuple(row) for row in db.execute(f"SELECT * FROM {table} ORDER BY rowid")]
                 for table in before}
        identity_columns = {row["name"] for row in db.execute("PRAGMA table_info(teacher_google_identities)")}
        attempt_columns = {row["name"] for row in db.execute("PRAGMA table_info(google_login_attempts)")}
        teacher_columns = [row["name"] for row in db.execute("PRAGMA table_info(teachers)")]
    assert before == after
    assert {"teacher_id", "issuer", "subject", "email", "created_at"} <= identity_columns
    assert {"id", "state_hash", "nonce", "code_verifier", "redirect_uri", "created_at", "expires_at",
            "consumed_at"} <= attempt_columns
    assert teacher_columns == ["id", "username", "password_hash", "created_at"]


@pytest.mark.parametrize("setup, expected", [
    ("unset", "尚未設定環境變數"),
    ("missing", "檔案不存在"),
    ("in_repo", "repo 之外"),
    ("bad_host", "127.0.0.1:5000"),
])
def test_unavailable_reasons_never_open_the_client_file(client, tmp_path, monkeypatch, setup, expected):
    def forbidden(_path):
        raise AssertionError("availability check must not read the client file")

    monkeypatch.setattr(google_login, "_read_client_file", forbidden)
    host = HOST
    if setup == "missing":
        monkeypatch.setenv(ENV, str(tmp_path / "nope.json"))
    elif setup == "in_repo":
        monkeypatch.setenv(ENV, str(REPO_ROOT / "pyproject.toml"))
    elif setup == "bad_host":
        write_client_file(tmp_path, monkeypatch)
        host = "example.test:5000"
    page = client.get("/login", base_url=base(host))
    body = page.data.decode()
    assert page.status_code == 200
    assert expected in body
    assert re.search(r"<button[^>]*disabled[^>]*>使用 Google 登入</button>", body)
    assert "guided-notes-classroom-quiz" not in body


def test_installed_client_type_is_unavailable(app, client, tmp_path, monkeypatch):
    write_client_file(tmp_path, monkeypatch, kind="installed")
    response = client.post("/auth/google/start", data={"csrf_token": csrf(client)}, base_url=base())
    body = response.data.decode()
    assert response.status_code == 503
    assert "GOOGLE_LOGIN_UNAVAILABLE" in body and "Web application" in body
    assert FAKE_SECRET not in body
    assert attempts(app) == []


# ---------------------------------------------------------------- 2. start and attempts


@pytest.mark.parametrize("host", google_login.ALLOWED_HOSTS)
def test_start_redirects_with_scope_pkce_nonce_and_select_account(app, client, google, host):
    query = begin(client, host)
    assert set(query["scope"].split()) == {"openid", "email", "profile"}
    assert query["code_challenge_method"] == "S256"
    assert query["prompt"] == "select_account"
    assert query["nonce"] and query["state"] and query["code_challenge"]
    assert query["redirect_uri"] == f"http://{host}/auth/google/callback"
    assert query["client_id"] == CLIENT_ID
    [attempt] = attempts(app)
    assert attempt["redirect_uri"] == query["redirect_uri"]
    assert attempt["nonce"] == query["nonce"]
    assert attempt["state_hash"] == hashlib.sha256(query["state"].encode()).hexdigest()
    challenge = base64.urlsafe_b64encode(hashlib.sha256(attempt["code_verifier"].encode()).digest()).rstrip(b"=")
    assert query["code_challenge"] == challenge.decode()
    with client.session_transaction(base_url=base(host)) as session:
        assert session[google_login.SESSION_ATTEMPT_KEY] == attempt["id"]
    assert "OAUTHLIB_INSECURE_TRANSPORT" not in os.environ


def test_start_requires_csrf(app, client, google):
    response = client.post("/auth/google/start", data={}, base_url=base())
    assert response.status_code == 400
    assert "Location" not in response.headers
    assert attempts(app) == []


def test_start_deletes_expired_attempts_with_one_delete(app, client, google, monkeypatch):
    app.config["GOOGLE_LOGIN_NOW"] = lambda: 10_000.0
    with app.app_context():
        db = get_db()
        for attempt_id, expires in (("expired", 9_999.0), ("fresh", 10_500.0)):
            db.execute(
                """INSERT INTO google_login_attempts(id, state_hash, nonce, code_verifier, redirect_uri,
                   created_at, expires_at) VALUES (?, ?, 'n', 'v', 'http://localhost:5000/auth/google/callback', 0, ?)""",
                (attempt_id, f"hash-{attempt_id}", expires),
            )
        db.commit()

    statements = []
    real_get_db = google_login.get_db

    def traced_get_db():
        connection = real_get_db()
        connection.set_trace_callback(statements.append)
        return connection

    monkeypatch.setattr(google_login, "get_db", traced_get_db)
    begin(client)
    ids = {row["id"] for row in attempts(app)}
    assert "expired" not in ids and "fresh" in ids and len(ids) == 2
    assert len([sql for sql in statements if sql.lstrip().upper().startswith("DELETE")]) == 1


def test_start_when_unavailable_shows_login_page(app, client):
    response = client.post("/auth/google/start", data={"csrf_token": csrf(client)}, base_url=base())
    body = response.data.decode()
    assert response.status_code == 503
    assert "GOOGLE_LOGIN_UNAVAILABLE" in body and "教師登入" in body
    assert "Location" not in response.headers
    assert attempts(app) == []


# ---------------------------------------------------------------- 3. callback


def assert_secrets_cleared(app):
    for attempt in attempts(app):
        if attempt["consumed_at"] is not None:
            assert attempt["nonce"] is None and attempt["code_verifier"] is None


def test_callback_without_or_with_tampered_state_is_rejected(app, client, google):
    query = begin(client)
    google.nonce = query["nonce"]
    assert_failed(callback(client, {"code": "c"}))
    assert_failed(callback(client, {"state": query["state"] + "x", "code": "c"}))
    assert count(app, "teachers") == 0
    assert not logged_in(client)
    assert google.exchanges == []


def test_replayed_callback_is_rejected_and_keeps_session(app, client, google):
    query = begin(client)
    first = finish(client, google, query)
    assert first.status_code == 302
    replay = callback(client, {"state": query["state"], "code": "auth-code-1"})
    assert_failed(replay)
    assert logged_in(client)
    assert count(app, "teachers") == 1
    assert len(google.exchanges) == 1
    assert_secrets_cleared(app)


def test_attempt_started_in_another_browser_is_rejected_and_burned(app, google):
    owner, attacker = app.test_client(), app.test_client()
    query = begin(owner)
    google.nonce = query["nonce"]
    assert_failed(callback(attacker, {"state": query["state"], "code": "c"}))
    assert_failed(callback(owner, {"state": query["state"], "code": "c"}))
    assert count(app, "teachers") == 0
    assert not logged_in(attacker) and not logged_in(owner)
    assert_secrets_cleared(app)


def test_expired_attempt_is_rejected(app, client, google):
    now = [50_000.0]
    app.config["GOOGLE_LOGIN_NOW"] = lambda: now[0]
    query = begin(client)
    now[0] += google_login.ATTEMPT_LIFETIME_SECONDS + 1
    response = finish(client, google, query)
    assert_failed(response, "GOOGLE_LOGIN_EXPIRED")
    assert count(app, "teachers") == 0
    assert_secrets_cleared(app)


def test_cancel_on_google_page_shows_retry_hint(app, client, google):
    query = begin(client)
    response = callback(client, {"state": query["state"], "error": "access_denied"})
    body = response.data.decode()
    assert_failed(response, "GOOGLE_LOGIN_CANCELLED")
    assert "請重新按「使用 Google 登入」再試一次" in body
    assert count(app, "teachers") == 0 and not logged_in(client)
    assert_secrets_cleared(app)
    assert login_google(client, google)  # retry works


def test_missing_code_is_rejected(app, client, google):
    query = begin(client)
    assert_failed(callback(client, {"state": query["state"]}))
    assert count(app, "teachers") == 0
    assert_secrets_cleared(app)


def test_token_exchange_receives_verifier_and_same_redirect_uri(app, client, google):
    query = begin(client, "127.0.0.1:5000")
    verifier = attempts(app)[0]["code_verifier"]
    assert finish(client, google, query, "127.0.0.1:5000", code="the-code").status_code == 302
    [(token_uri, form)] = google.exchanges
    assert token_uri == TOKEN_URI
    assert form == {
        "code": "the-code", "client_id": CLIENT_ID, "client_secret": FAKE_SECRET,
        "redirect_uri": "http://127.0.0.1:5000/auth/google/callback",
        "grant_type": "authorization_code", "code_verifier": verifier,
    }
    assert google.verified == [("fake-id-token-the-code", CLIENT_ID)]


class FakeResponse:
    def __init__(self, status_code, payload):
        self.status_code = status_code
        self._payload = payload

    def json(self):
        return self._payload


@pytest.mark.parametrize("status, payload, succeeds", [
    (500, {"error": "server"}, False),
    (200, {"access_token": "only-access"}, False),
    (200, {"id_token": "real-shaped-token"}, True),
])
def test_default_token_exchange_over_requests(app, client, google, monkeypatch, status, payload, succeeds):
    del app.config["GOOGLE_LOGIN_TOKEN_EXCHANGE"]
    calls = []

    def fake_post(url, data, timeout):
        calls.append((url, data, timeout))
        return FakeResponse(status, payload)

    monkeypatch.setattr(google_login.requests, "post", fake_post)
    response = finish(client, google, begin(client))
    assert calls and calls[0][0] == TOKEN_URI and calls[0][2] == google_login.TOKEN_TIMEOUT_SECONDS
    if succeeds:
        assert response.status_code == 302 and count(app, "teachers") == 1
    else:
        assert_failed(response)
        assert count(app, "teachers") == 0


def test_default_token_exchange_rejects_non_https_endpoint(app, client, tmp_path, monkeypatch):
    write_client_file(tmp_path, monkeypatch, token_uri="http://oauth2.googleapis.com/token")
    google = FakeGoogle(app)
    del app.config["GOOGLE_LOGIN_TOKEN_EXCHANGE"]
    monkeypatch.setattr(google_login.requests, "post",
                        lambda *a, **k: pytest.fail("must not send the code over plain http"))
    assert_failed(finish(client, google, begin(client)))
    assert count(app, "teachers") == 0


def test_token_exchange_network_error_is_rejected(app, client, google):
    def broken(_uri, _form):
        raise ConnectionError("offline")

    app.config["GOOGLE_LOGIN_TOKEN_EXCHANGE"] = broken
    assert_failed(finish(client, google, begin(client)))
    assert count(app, "teachers") == 0


def test_default_verifier_checks_audience_with_google_library(app, client, google, monkeypatch):
    del app.config["GOOGLE_LOGIN_ID_TOKEN_VERIFIER"]
    calls = []

    def fake_verify(token, request, audience=None, clock_skew_in_seconds=0):
        calls.append((token, type(request).__name__, audience))
        return {"iss": "accounts.google.com", "aud": audience, "sub": "lib-sub", "nonce": google.nonce,
                "email": "lib@example.com"}

    monkeypatch.setattr("google.oauth2.id_token.verify_oauth2_token", fake_verify)
    assert finish(client, google, begin(client)).status_code == 302
    assert calls == [("fake-id-token-auth-code-1", "Request", CLIENT_ID)]


def test_default_verifier_failure_is_rejected(app, client, google, monkeypatch):
    del app.config["GOOGLE_LOGIN_ID_TOKEN_VERIFIER"]

    def expired(*_args, **_kwargs):
        raise ValueError("Token expired")

    monkeypatch.setattr("google.oauth2.id_token.verify_oauth2_token", expired)
    assert_failed(finish(client, google, begin(client)))
    assert count(app, "teachers") == 0


@pytest.mark.parametrize("extra", [
    {"nonce": "someone-elses-nonce"},
    {"sub": ""},
    {"aud": "another-client"},
    {"iss": "https://evil.example.com"},
])
def test_invalid_claims_are_rejected(app, client, google, extra):
    query = begin(client)
    google.extra = extra
    assert_failed(finish(client, google, query))
    assert count(app, "teachers") == 0 and not logged_in(client)


def test_missing_sub_claim_is_rejected(app, client, google):
    google.sub = None
    assert_failed(finish(client, google, begin(client)))
    assert count(app, "teachers") == 0


def test_failures_do_not_leak_secrets_or_relax_oauthlib(app, client, google, caplog):
    caplog.set_level(logging.DEBUG)

    def leaky_exchange(_uri, form):
        raise RuntimeError(f"boom {form['client_secret']} {form['code']}")

    app.config["GOOGLE_LOGIN_TOKEN_EXCHANGE"] = leaky_exchange
    failed = finish(client, google, begin(client), code="SECRET-AUTH-CODE-77")
    assert_failed(failed)

    def leaky_verify(token, _client_id):
        raise ValueError(f"bad token {token}")

    app.config["GOOGLE_LOGIN_TOKEN_EXCHANGE"] = google.exchange
    app.config["GOOGLE_LOGIN_ID_TOKEN_VERIFIER"] = leaky_verify
    failed_again = finish(client, google, begin(client), code="SECRET-AUTH-CODE-88")
    assert_failed(failed_again)

    for text in (caplog.text, failed.data.decode(), failed_again.data.decode()):
        for secret in (FAKE_SECRET, "SECRET-AUTH-CODE-77", "SECRET-AUTH-CODE-88", "fake-id-token"):
            assert secret not in text
    assert "RuntimeError" in caplog.text and "ValueError" in caplog.text

    app.config["GOOGLE_LOGIN_ID_TOKEN_VERIFIER"] = google.verify
    login_google(client, google)
    assert "OAUTHLIB_INSECURE_TRANSPORT" not in os.environ
    assert "OAUTHLIB_RELAX_TOKEN_SCOPE" not in os.environ


# ---------------------------------------------------------------- 4. identities and coexistence


def test_first_login_creates_teacher_with_empty_courses_and_relogin_returns(app, client, google):
    teacher_id = login_google(client, google)
    with app.app_context():
        assert activities.list_courses(teacher_id) == []
    create_course_and_classroom(client, "Google 課程")
    assert logout(client).status_code == 302
    assert not logged_in(client)
    assert login_google(client, google) == teacher_id
    courses = client.get("/activities/teacher/courses", base_url=base()).data.decode()
    assert "Google 課程" in courses
    assert count(app, "teachers") == 1 and count(app, "teacher_google_identities") == 1


def test_same_sub_with_new_email_or_issuer_spelling_is_same_teacher(app, client, google):
    first = login_google(client, google, email="old@example.com")
    google.iss = "accounts.google.com"
    second = login_google(client, google, email="new@example.com")
    assert first == second
    with app.app_context():
        row = get_db().execute("SELECT issuer, email FROM teacher_google_identities").fetchone()
    assert tuple(row) == ("https://accounts.google.com", "new@example.com")
    assert count(app, "teachers") == 1


def test_same_email_different_sub_are_different_teachers(app, client, google):
    first = login_google(client, google, sub="sub-a", email="shared@example.com")
    second = login_google(client, google, sub="sub-b", email="shared@example.com")
    assert first != second
    assert count(app, "teachers") == 2 and count(app, "teacher_google_identities") == 2


def test_concurrent_first_logins_create_one_teacher(app):
    barrier = threading.Barrier(4)
    results, errors = [], []

    def worker():
        try:
            with app.app_context():
                barrier.wait()
                results.append(google_login.find_or_create_teacher(
                    "https://accounts.google.com", "race-sub", "race@example.com"))
        except Exception as error:  # surfaced below
            errors.append(error)

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert errors == []
    assert len(set(results)) == 1 and len(results) == 4
    assert count(app, "teachers") == 1 and count(app, "teacher_google_identities") == 1


def test_integrity_error_falls_back_to_existing_teacher(app, monkeypatch):
    with app.app_context():
        existing = google_login.find_or_create_teacher("https://accounts.google.com", "dup-sub", None)
        db = get_db()
        real_execute_calls = []

        class RacingConnection:
            """Hides the identity on the first lookup, as if another request inserted it meanwhile."""

            def __init__(self, inner):
                self.inner = inner
                self.hidden = True

            def __getattr__(self, name):
                return getattr(self.inner, name)

            def execute(self, sql, params=()):
                real_execute_calls.append(sql)
                if self.hidden and sql.startswith("SELECT teacher_id FROM teacher_google_identities"):
                    self.hidden = False
                    return self.inner.execute("SELECT NULL WHERE 0")
                return self.inner.execute(sql, params)

        monkeypatch.setattr(google_login, "get_db", lambda: RacingConnection(db))
        assert google_login.find_or_create_teacher("https://accounts.google.com", "dup-sub", None) == existing
    assert count(app, "teachers") == 1


def test_google_login_replaces_previous_session(app, client, google):
    password_teacher(app, "before", "before-pw")
    assert password_login(client, "before", "before-pw").status_code == 302
    with client.session_transaction(base_url=base()) as session:
        old_teacher = session["teacher_id"]
    new_teacher = login_google(client, google)
    with client.session_transaction(base_url=base()) as session:
        assert session["teacher_id"] == new_teacher != old_teacher
        assert google_login.SESSION_ATTEMPT_KEY not in session
        assert set(session.keys()) <= {"teacher_id", "csrf_token"}


def test_google_teacher_cannot_use_password_login(app, client, google):
    teacher_id = login_google(client, google, email="g@example.com")
    logout(client)
    with app.app_context():
        username = get_db().execute("SELECT username FROM teachers WHERE id=?", (teacher_id,)).fetchone()[0]
    assert username.startswith("google:")
    for attempted_username, password in ((username, "anything"), (username, google_login.GOOGLE_PASSWORD_SENTINEL),
                                         ("g@example.com", "anything")):
        response = password_login(client, attempted_username, password)
        assert response.status_code == 401
        assert "LOGIN_FAILED" in response.data.decode()
    assert not logged_in(client)

    password_teacher(app, "classic", "classic-pw")
    assert password_login(client, "classic", "classic-pw").status_code == 302


@pytest.mark.parametrize("username", ["google:x", " Google:y", "GOOGLE:z"])
def test_create_teacher_rejects_reserved_prefix(app, username):
    result = app.test_cli_runner().invoke(args=["auth", "create-teacher", username], input="pw-123\npw-123\n")
    assert result.exit_code != 0
    assert "google:" in result.output
    assert count(app, "teachers") == 0


def test_two_google_teachers_are_isolated(app, google):
    first, second = app.test_client(), app.test_client()
    login_google(first, google, sub="iso-a", email="a@example.com")
    login_google(second, google, sub="iso-b", email="b@example.com")
    course_a, room_a = create_course_and_classroom(first, "甲老師課程")
    course_b, room_b = create_course_and_classroom(second, "乙老師課程")
    assert_isolated(first, second, ("甲老師課程", course_a, room_a), ("乙老師課程", course_b, room_b))


def test_google_and_password_teachers_are_isolated(app, google):
    google_client, password_client = app.test_client(), app.test_client()
    login_google(google_client, google)
    password_teacher(app, "classic", "classic-pw")
    assert password_login(password_client, "classic", "classic-pw").status_code == 302
    course_g, room_g = create_course_and_classroom(google_client, "Google老師課程")
    course_p, room_p = create_course_and_classroom(password_client, "帳密老師課程")
    assert_isolated(google_client, password_client, ("Google老師課程", course_g, room_g), ("帳密老師課程", course_p, room_p))


def assert_isolated(client_a, client_b, owned_a, owned_b):
    for client, own, other in ((client_a, owned_a, owned_b), (client_b, owned_b, owned_a)):
        listing = client.get("/activities/teacher/courses", base_url=base()).data.decode()
        assert own[0] in listing and other[0] not in listing
        for path in other[1:]:
            response = client.get(path, base_url=base())
            assert response.status_code in (403, 404), path
            assert other[0] not in response.data.decode()


# ---------------------------------------------------------------- 5. pages and logout


def test_login_page_states(app, client, tmp_path, monkeypatch):
    password_teacher(app, "classic", "classic-pw")
    unset = client.get("/login", base_url=base()).data.decode()
    assert re.search(r"<button[^>]*disabled[^>]*>使用 Google 登入</button>", unset)
    assert ENV in unset
    assert 'action="/login"' in unset
    assert password_login(client, "classic", "classic-pw").status_code == 302

    write_client_file(tmp_path, monkeypatch)
    available = app.test_client().get("/login", base_url=base()).data.decode()
    assert '<button type="submit">使用 Google 登入</button>' in available
    assert 'action="/auth/google/start"' in available
    wrong_host = app.test_client().get("/login", base_url="http://example.test:5000").data.decode()
    assert re.search(r"<button[^>]*disabled[^>]*>使用 Google 登入</button>", wrong_host)


def test_error_page_keeps_password_form_working(app, client, google):
    query = begin(client)
    cancelled = callback(client, {"state": query["state"], "error": "access_denied"}).data.decode()
    assert "<strong>GOOGLE_LOGIN_CANCELLED</strong>" in cancelled
    assert 'action="/login"' in cancelled


def test_teacher_home_shows_identity(app, google):
    google_client = app.test_client()
    login_google(google_client, google, email="shown@example.com")
    home = google_client.get("/teacher", base_url=base()).data.decode()
    assert "shown@example.com" in home and "登出" in home

    no_email_client = app.test_client()
    google.email = None
    login_google(no_email_client, google, sub="no-email-sub")
    assert "Google 教師" in no_email_client.get("/teacher", base_url=base()).data.decode()

    password_client = app.test_client()
    password_teacher(app, "classic", "classic-pw")
    password_login(password_client, "classic", "classic-pw")
    home = password_client.get("/teacher", base_url=base()).data.decode()
    assert "classic" in home and "登出" in home


def test_logout_keeps_student_proof_and_makes_no_google_claim(app, client, google):
    owner = password_teacher(app, "owner", "owner-pw")
    with app.app_context():
        course = activities.create_course(owner, "學生課程")
        room = activities.create_classroom(owner, course, "學生課堂")
        code = get_db().execute("SELECT join_code FROM classrooms WHERE id=?", (room,)).fetchone()[0]
    token = csrf(client, HOST, "/activities/join")
    joined = client.post("/activities/join", data={"csrf_token": token, "join_code": code, "team_name": "紅隊"},
                         base_url=base())
    assert joined.status_code == 302
    assert client.get("/activities/api/student/state", base_url=base()).get_json()["team_name"] == "紅隊"

    login_google(client, google)
    response = logout(client)
    assert response.status_code == 302
    landing = client.get(urlparse(response.headers["Location"]).path, base_url=base()).data.decode()
    assert "Google" not in landing
    assert not logged_in(client)
    state = client.get("/activities/api/student/state", base_url=base())
    assert state.status_code == 200 and state.get_json()["team_name"] == "紅隊"


def test_google_login_does_not_grant_sheets_access(app, client, google, monkeypatch):
    monkeypatch.delenv("NOTES_GOOGLE_CLIENT_SECRETS", raising=False)
    monkeypatch.delenv("NOTES_GOOGLE_TOKEN", raising=False)
    login_google(client, google)
    from guided_notes import notes_sheets

    with pytest.raises(Exception) as error:
        notes_sheets.google_credentials_paths()
    assert "NOTES_GOOGLE" in str(getattr(error.value, "message", error.value))


# ---------------------------------------------------------------- verify follow-ups


def test_same_browser_older_attempt_fails_first_then_newest_succeeds(app, client, google):
    older = begin(client)
    newest = begin(client)
    newest_id = next(row["id"] for row in attempts(app) if row["state_hash"] == google_login._state_hash(newest["state"]))

    response = finish(client, google, older)
    assert_failed(response)
    assert google_login.RETRY_HINT in response.data.decode()
    with client.session_transaction() as session:
        assert session[google_login.SESSION_ATTEMPT_KEY] == newest_id
    assert count(app, "teachers") == 0 and not logged_in(client)

    assert finish(client, google, newest, code="auth-code-2").status_code == 302
    assert logged_in(client) and count(app, "teachers") == 1


def test_same_browser_newest_succeeds_then_older_fails(app, client, google):
    older = begin(client)
    newest = begin(client)

    assert finish(client, google, newest, code="auth-code-2").status_code == 302
    with client.session_transaction() as session:
        teacher_id = session["teacher_id"]

    response = finish(client, google, older)
    assert_failed(response)
    assert google_login.RETRY_HINT in response.data.decode()
    with client.session_transaction() as session:
        assert session["teacher_id"] == teacher_id
    assert logged_in(client) and count(app, "teachers") == 1
    assert all(row["nonce"] is None and row["code_verifier"] is None for row in attempts(app))


def test_google_teacher_notes_import_reports_missing_sheets_authorization(app, client, google):
    login_google(client, google)
    course_path, _room = create_course_and_classroom(client, "Google 講義課")
    course_id = course_path.rstrip("/").rsplit("/", 1)[-1]

    token = csrf(client, path=f"/notes/courses/{course_id}")
    response = client.post(
        f"/notes/courses/{course_id}/import/preview",
        data={"csrf_token": token, "source": "valid-sheet-id"},
        base_url=base(),
    )
    body = response.data.decode()
    assert response.status_code == 401, body
    assert "SHEETS_AUTH_REQUIRED" in body and "連接 Google Sheets" in body
    assert "NOTES_GOOGLE_CLIENT_SECRETS" not in body
    assert FAKE_SECRET not in body and "fake-access" not in body
