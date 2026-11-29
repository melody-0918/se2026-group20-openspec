import base64
from dataclasses import dataclass, field
import hashlib
import json
import logging
import sqlite3
from urllib.parse import parse_qs, urlsplit

from cryptography.fernet import Fernet
import pytest
import requests

from guided_notes import db, google_login, notes_google_auth as oauth
from guided_notes import notes_sheets
from guided_notes.config import load_config
from guided_notes.errors import AppError
from guided_notes.notes import _OAuthLogFilter, _picker_ticket, get_course_catalog
from guided_notes.notes_format import parse_layout
from guided_notes.notes_store import create_import_preview, save_import, save_writeback
from test_google_login import FakeGoogle, begin, csrf, finish, password_login
from test_notes import FakeSheets, _snapshot


ORIGIN = "http://127.0.0.1:5000"
ISSUER = "https://accounts.google.com"
MIME = "application/vnd.google-apps.spreadsheet"
HEADERS = {"X-CSRF-Token": "fixture-csrf", "Accept": "application/json"}


@dataclass
class Case:
    app: object
    client: object
    teacher: int
    other: int
    sheets: FakeSheets
    key_file: object
    clock: int = 1_800_000_000
    options: dict = field(default_factory=dict)
    exchanges: list = field(default_factory=list)
    drive_calls: list = field(default_factory=list)
    sheet_tokens: list = field(default_factory=list)
    csrf_token: str = HEADERS["X-CSRF-Token"]

    def sign_in(self, teacher, client=None):
        with (client or self.client).session_transaction(base_url=ORIGIN) as flask_session:
            flask_session.clear()
            flask_session.update(teacher_id=teacher, csrf_token=HEADERS["X-CSRF-Token"])

    def post(self, action, course="course", *, client=None, **data):
        return (client or self.client).post(
            f"/notes/courses/{course}/{action}", base_url=ORIGIN,
            headers={**HEADERS, "X-CSRF-Token": self.csrf_token}, json=data,
        )

    def start(self, flow_id, purpose):
        response = self.post("import/oauth", flow_id=flow_id, purpose=purpose)
        assert response.status_code == 303, response.data
        parsed = urlsplit(response.location)
        assert f"{parsed.scheme}://{parsed.netloc}{parsed.path}" == oauth.AUTH_URL
        params = {key: values[0] for key, values in parse_qs(parsed.query).items()}
        self.options = {"params": params, "purpose": purpose}
        return params

    def callback(self, purpose, params, *, error=None, client=None, follow=True, origin=ORIGIN):
        query = {"state": params["state"], "error": error} if error else {
            "state": params["state"], "code": "synthetic-oauth-code",
        }
        return (client or self.client).get(
            f"/notes/oauth/{purpose}/callback", base_url=origin, query_string=query,
            headers=HEADERS, follow_redirects=follow,
        )

    def exchange(self, form):
        self.exchanges.append(form)
        if form["grant_type"] == "refresh_token":
            replacement = self.options.get("refresh")
            if callable(replacement):
                return replacement()
            return replacement if replacement is not None else {"access_token": "renewed", "expires_in": 3600}
        params = self.options["params"]
        assert form["redirect_uri"] == params["redirect_uri"]
        assert form["client_id"] == params["client_id"]
        challenge = base64.urlsafe_b64encode(hashlib.sha256(form["code_verifier"].encode()).digest())
        assert challenge.decode().rstrip("=") == params["code_challenge"]
        return {
            "access_token": f"fake-{self.options['purpose']}-access", "expires_in": 3600,
            "scope": params["scope"], "id_token": "synthetic-id-token", "refresh_token": "synthetic-refresh",
            **self.options.get("tokens", {}),
        }

    def verify(self, token, client_id):
        assert token == "synthetic-id-token"
        return {
            "iss": ISSUER, "sub": "teacher-one", "aud": client_id,
            "exp": self.clock + 100, "nonce": self.options["params"]["nonce"], **self.options.get("claims", {}),
        }

    def metadata(self, file_id, token):
        self.drive_calls.append((file_id, token))
        if "drive_error" in self.options:
            raise self.options["drive_error"]
        return {"id": file_id, "mimeType": MIME, "trashed": False, **self.options.get("metadata", {})}

    def personal_sheets(self, *, access_token):
        self.sheet_tokens.append(access_token)
        return self.sheets

    def connect(self, purpose):
        action = "import/picker" if purpose == "picker" else "import/preview"
        data = {} if purpose == "picker" else {"source": "sheet-id"}
        flow = self.post(action, **data).json["flow_id"]
        params = self.start(flow, purpose)
        result = self.callback(purpose, params)
        assert result.status_code == 200, result.data
        return flow


@pytest.fixture
def case(app, client, tmp_path, monkeypatch):
    config = (
        (google_login.CLIENT_SECRETS_ENV, "notes-web", "test-main-client"),
        (oauth.PICKER_CLIENT, "notes-picker", "test-picker-client"),
    )
    for env, filename, client_id in config:
        path = tmp_path / f"{filename}.json"
        path.write_text(json.dumps({"web": {
            "client_id": client_id,
            "client_secret": "fake-secret",
            "auth_uri": oauth.AUTH_URL,
            "token_uri": oauth.TOKEN_URL,
        }}), encoding="utf-8")
        monkeypatch.setenv(env, str(path))
    key_file = tmp_path / "notes-test.key"
    key_file.write_bytes(Fernet.generate_key())
    monkeypatch.setenv(oauth.TOKEN_KEY, str(key_file))
    monkeypatch.setenv(oauth.API_KEY, "fake-picker-key")
    monkeypatch.setenv(oauth.APP_ID, "123456")
    with app.app_context():
        teacher = google_login.find_or_create_teacher(ISSUER, "teacher-one", "first@example.test")
        other = google_login.find_or_create_teacher(ISSUER, "teacher-two", "second@example.test")
        with db.get_db() as conn:
            conn.executemany("INSERT INTO courses (id, teacher_id, name) VALUES (?,?,?)", [
                ("course", teacher, "第一課程"), ("another", teacher, "第二課程"), ("other", other, "另一位教師"),
            ])
    state = Case(app, client, teacher, other, FakeSheets(), key_file)
    state.sign_in(teacher)

    def unexpected_desktop():
        pytest.fail("Google teacher must never use Desktop authorization")

    app.config.update(
        NOTES_GOOGLE_NOW=lambda: state.clock, NOTES_GOOGLE_TOKEN_EXCHANGE=state.exchange,
        NOTES_GOOGLE_ID_TOKEN_VERIFIER=state.verify, NOTES_GOOGLE_DRIVE_FILE=state.metadata,
        NOTES_GOOGLE_SHEETS_FACTORY=state.personal_sheets, NOTES_SHEETS_FACTORY=unexpected_desktop,
    )
    return state


def test_google_only_login_uses_distinct_picker_and_sheets_before_writeback(case, monkeypatch):
    monkeypatch.delenv("GUIDED_NOTES_PASSWORD_LOGIN", raising=False)
    case.app.config["PASSWORD_LOGIN_ENABLED"] = load_config()["PASSWORD_LOGIN_ENABLED"]
    host = urlsplit(ORIGIN).netloc
    old_flow = case.post("import/picker").json["flow_id"]
    denied = password_login(case.client, "local-test-user", "unused-password", host)
    assert denied.status_code == 403 and b"PASSWORD_LOGIN_DISABLED" in denied.data

    sign_in = FakeGoogle(case.app)
    sign_in.sub = "teacher-one"
    login = finish(case.client, sign_in, begin(case.client, host), host)
    assert login.status_code == 302 and login.location == "/teacher"
    with case.client.session_transaction(base_url=ORIGIN) as session:
        assert session["teacher_id"] == case.teacher and "notes_auth_session" not in session
    case.csrf_token = csrf(case.client, host, "/notes/courses/course")
    assert case.post("import/picker/token", flow_id=old_flow).status_code == 409

    picker = case.connect("picker")
    ticket = case.post("import/picker/token", flow_id=picker).json["ticket"]
    selection = case.post("import/picker/select", flow_id=picker, ticket=ticket, file_id="sheet-id")
    assert selection.status_code == 401 and selection.json["error"]["code"] == "SHEETS_AUTH_REQUIRED"
    assert case.drive_calls == [("sheet-id", "fake-picker-access")] and not case.sheet_tokens
    params = case.start(picker, "sheets")
    assert case.callback("sheets", params).status_code == 200

    preview = case.post("import/preview", flow_id=picker, sheet_id=0).json["import_review"]
    saved = case.post("import/save", preview_id=preview["preview_id"]).json["saved_version"]
    snapshot = _snapshot(case.app, case.teacher, saved)
    case.app.config["NOTES_ENDED_SNAPSHOT"] = lambda *_: snapshot
    review = case.post("writeback/preview", activity_id=snapshot.activity_id).json["writeback_review"]
    assert review["status"] == "preview" and not case.sheets.writes
    result = case.post("writeback/confirm", activity_id=snapshot.activity_id, preview_id=review["preview_id"])
    assert result.json["writeback_review"]["status"] == "verified"
    assert set(case.sheet_tokens) == {"fake-sheets-access"} and len(case.sheets.writes) == 1


def test_scopes_client_pkce_picker_online_and_separate_sheets_offline(case):
    for purpose, expected_client, access_type in (
        ("sheets", "test-main-client", "offline"), ("picker", "test-picker-client", "online"),
    ):
        flow = (case.post("import/preview", source="sheet-id") if purpose == "sheets"
                else case.post("import/picker")).json["flow_id"]
        params = case.start(flow, purpose)
        assert params["client_id"] == expected_client
        assert params["redirect_uri"] == f"{ORIGIN}/notes/oauth/{purpose}/callback"
        assert set(params["scope"].split()) == {*oauth.OIDC, oauth.SCOPES[purpose]}
        assert params["include_granted_scopes"] == "false"
        assert params["code_challenge_method"] == "S256" and params["access_type"] == access_type
        assert params["nonce"] != params["state"]
        result = case.callback(purpose, params, follow=False)
        assert result.status_code == 303 and "?" not in result.location
        assert result.headers["Cache-Control"] == "no-store"
        assert result.headers["Referrer-Policy"] == "no-referrer"
        assert b"synthetic" not in result.data and "synthetic" not in str(result.headers)
        assert case.callback(purpose, params).status_code == 409
    response = case.post("import/picker/token", flow_id=flow)
    assert response.status_code == 200 and response.headers["Cache-Control"] == "no-store"
    assert set(response.json) == {"access_token", "developer_key", "app_id", "ticket"}
    assert response.json["access_token"] == "fake-picker-access"
    assert "synthetic-refresh" not in response.get_data(as_text=True)
    assert not case.sheet_tokens and not case.sheets.writes
    with case.client.session_transaction(base_url=ORIGIN) as flask_session:
        assert set(flask_session) == {"teacher_id", "csrf_token", "notes_auth_session"}
    with case.app.app_context():
        grants = db.get_db().execute("SELECT * FROM notes_google_grants ORDER BY purpose").fetchall()
        assert [row["purpose"] for row in grants] == ["picker", "sheets"]
        for row, client_id in zip(grants, ("test-picker-client", "test-main-client")):
            payload = oauth._open(oauth._binding(case.teacher, row["purpose"], row["browser"], client_id),
                                  row["envelope"])
            assert ("refresh_token" in payload) == (row["purpose"] == "sheets")
            assert b"fake-" not in row["envelope"]


@pytest.mark.parametrize("variant,status,code", [
    ("missing", 403, "NOTES_GOOGLE_SCOPE_INVALID"),
    ("broad", 403, "NOTES_GOOGLE_SCOPE_INVALID"),
    ("unknown", 403, "NOTES_GOOGLE_SCOPE_INVALID"),
    ("absent_scope", 403, "NOTES_GOOGLE_SCOPE_INVALID"),
    ("wrong_sub", 403, "NOTES_GOOGLE_ACCOUNT_MISMATCH"),
    ("wrong_iss", 403, "NOTES_GOOGLE_ACCOUNT_MISMATCH"),
    ("wrong_aud", 403, "NOTES_GOOGLE_ACCOUNT_MISMATCH"),
    ("expired_id", 403, "NOTES_GOOGLE_ACCOUNT_MISMATCH"),
    ("wrong_nonce", 403, "NOTES_GOOGLE_ACCOUNT_MISMATCH"),
    ("cancel", 400, "NOTES_GOOGLE_CANCELLED"),
])
def test_invalid_picker_reconnect_preserves_prior_grants_and_teacher(case, variant, status, code):
    case.connect("sheets")
    flow = case.connect("picker")
    old = case.post("import/picker/token", flow_id=flow).json
    params = case.start(flow, "picker")
    if variant in ("missing", "broad", "unknown", "absent_scope"):
        scope = {"missing": "openid email", "broad": f"{params['scope']} {oauth.SHEETS_SCOPE}",
                 "unknown": f"{params['scope']} unknown-scope", "absent_scope": None}[variant]
        case.options["tokens"] = {"scope": scope}
    elif variant != "cancel":
        claim = {"wrong_sub": {"sub": "teacher-two"}, "wrong_iss": {"iss": "https://example.test"},
                 "wrong_aud": {"aud": "other-client"}, "expired_id": {"exp": case.clock},
                 "wrong_nonce": {"nonce": "wrong"}}[variant]
        case.options["claims"] = claim
    result = case.callback("picker", params, error="access_denied" if variant == "cancel" else None)
    assert result.status_code == status and result.json["error"]["code"] == code
    assert result.json["flow_id"] == flow and "access_token" not in result.json
    assert case.post("import/picker/token", flow_id=flow).json["access_token"] == old["access_token"]
    assert case.post("import/preview", source="sheet-id").status_code == 200
    with case.client.session_transaction(base_url=ORIGIN) as flask_session:
        assert flask_session["teacher_id"] == case.teacher


def test_sheets_requires_refresh_on_connect_and_reuses_valid_grant(case):
    flow = case.post("import/preview", source="sheet-id").json["flow_id"]
    params = case.start(flow, "sheets")
    case.options["tokens"] = {"refresh_token": None}
    response = case.callback("sheets", params)
    assert response.status_code == 401 and response.json["error"]["code"] == "SHEETS_AUTH_REQUIRED"
    assert not case.sheet_tokens
    case.connect("sheets")
    assert case.post("import/preview", flow_id=flow).status_code == 200
    assert case.sheet_tokens == ["fake-sheets-access"] and len(case.exchanges) == 2


def test_expiry_refresh_network_failure_and_revocation(case):
    flow = case.connect("sheets")
    case.clock += 3575
    # Start a new flow: the original 30-minute import expired independently of the grant.
    def unavailable():
        raise requests.Timeout("must not be echoed")

    case.options["refresh"] = unavailable
    response = case.post("import/preview", source="sheet-id")
    assert response.status_code == 502 and b"must not be echoed" not in response.data
    assert not case.sheet_tokens
    case.options.pop("refresh")
    assert case.post("import/preview", source="sheet-id").status_code == 200
    assert case.sheet_tokens == ["renewed"]
    assert case.exchanges[-1]["refresh_token"] == "synthetic-refresh"
    case.clock += 3575
    case.options["refresh"] = {"error": "invalid_grant"}
    response = case.post("import/preview", source="sheet-id")
    assert response.status_code == 401 and response.json["error"]["code"] == "SHEETS_AUTH_REQUIRED"
    assert case.post("import/preview", flow_id=flow).status_code == 409
    assert case.sheet_tokens == ["renewed"] and not case.sheets.writes


def test_late_refresh_cannot_replace_a_new_grant(case):
    case.connect("sheets")
    case.clock += 3540
    second_client = case.app.test_client()
    case.sign_in(case.teacher, second_client)
    flow = case.post("import/preview", client=second_client, source="sheet-id").json["flow_id"]
    params = parse_qs(urlsplit(case.post("import/oauth", client=second_client, flow_id=flow,
                                       purpose="sheets").location).query)
    case.options = {"purpose": "sheets", "params": {key: values[0] for key, values in params.items()}}
    case.clock += 35

    def late_refresh():
        case.options["tokens"] = {"access_token": "reconnected"}
        result = case.callback("sheets", case.options["params"], client=second_client)
        assert result.status_code == 200
        return {"access_token": "outdated", "expires_in": 3600}

    case.options["refresh"] = late_refresh
    assert case.post("import/preview", source="sheet-id").status_code == 200
    assert case.sheet_tokens[-1] == "reconnected" and "outdated" not in case.sheet_tokens


def test_picker_checks_csrf_course_teacher_metadata_replay_and_expiry(case, monkeypatch):
    flow = case.connect("picker")
    token = case.post("import/picker/token", flow_id=flow).json
    payload = {"flow_id": flow, "file_id": "sheet-id", "ticket": token["ticket"]}
    assert case.client.post("/notes/courses/course/import/picker/select", base_url=ORIGIN,
                            json=payload).status_code == 400
    assert case.post("import/picker/select", "another", **payload).status_code == 409
    assert case.post("import/picker/select", "other", **payload).status_code == 403
    second = case.app.test_client()
    case.sign_in(case.other, second)
    assert case.post("import/picker/select", client=second, **payload).status_code == 403
    case.sign_in(case.teacher, second)
    assert case.post("import/picker/select", client=second, **payload).status_code == 409
    assert case.post("import/picker/select", **{**payload, "file_id": ["sheet-id", "other"]}).status_code == 400
    with case.app.app_context():
        serializer = _picker_ticket()
        with monkeypatch.context() as patch:
            patch.setattr(serializer.signer, "get_timestamp", lambda self: 1)
            old = serializer.dumps(["test"])
    assert case.post("import/picker/select", **{**payload, "ticket": old}).status_code == 409
    assert not case.drive_calls
    for metadata in ({"mimeType": "other"}, {"trashed": True}, {"id": "different"}, {"trashed": None}):
        case.options["metadata"] = metadata
        assert case.post("import/picker/select", **payload).status_code == 422
    case.options.pop("metadata")
    case.options["drive_error"] = AppError("SHEETS_ACCESS_DENIED", "unavailable", 403)
    assert case.post("import/picker/select", **payload).status_code == 403
    case.options.pop("drive_error")
    selected = case.post("import/picker/select", **payload)
    assert selected.status_code == 401 and selected.json["auth_purpose"] == "sheets"
    assert case.drive_calls[-1] == ("sheet-id", "fake-picker-access")
    assert case.post("import/picker/select", **payload).status_code == 409
    assert not case.sheet_tokens and not case.sheets.writes


def test_logout_and_superseded_callback_are_rejected_without_exchange(case):
    flow = case.post("import/picker").json["flow_id"]
    first = case.start(flow, "picker")
    second = case.start(flow, "picker")
    assert case.callback("picker", first).status_code == 409
    assert case.client.post("/logout", base_url=ORIGIN, headers=HEADERS).status_code in (302, 303)
    case.sign_in(case.teacher)
    assert case.callback("picker", second).status_code == 409
    assert not case.exchanges


def test_picker_token_rejects_other_local_origins(case):
    flow = case.connect("picker")
    response = case.client.post(
        "/notes/courses/course/import/picker/token", base_url="http://127.0.0.1:5001",
        headers=HEADERS, json={"flow_id": flow},
    )
    assert response.status_code == 503 and "access_token" not in response.json


def test_cancel_and_stale_browser_callbacks_remove_google_query_and_do_not_reset_session(case):
    flow = case.post("import/picker").json["flow_id"]
    params = case.start(flow, "picker")
    canceled = case.callback("picker", params, error="access_denied", follow=False)
    assert canceled.status_code == 303 and "Set-Cookie" not in canceled.headers
    assert params["state"] not in canceled.location and "access_denied" not in canceled.location
    expired = case.client.get(
        "/notes/oauth/picker/callback", base_url=ORIGIN, query_string={"state": params["state"], "code": "test-code"},
    )
    assert expired.status_code == 303 and expired.location == "/notes/oauth/expired"
    assert "Set-Cookie" not in expired.headers and not case.exchanges


def test_picker_and_link_share_versions_questions_and_preview_lifecycle(case):
    case.sheets.tab_list.append({"sheetId": 7, "title": "其他分頁"})
    case.connect("sheets")
    link = case.post("import/preview", source="https://docs.google.com/spreadsheets/d/sheet-id/edit#gid=0")
    assert link.json["preselected"] == 0 and len(link.json["tabs"]) == 2 and not case.sheets.reads
    flow_id = link.json["flow_id"]
    assert case.post("import/preview", flow_id=flow_id, sheet_id=8).status_code == 404
    review = case.post("import/preview", flow_id=flow_id, sheet_id=0, title="講義").json["import_review"]
    assert review["questions"][0]["question_text"] == "單題文字"
    assert review["questions"][1]["items"][1]["item_text"] == "題組第二小題文字"
    assert case.post("import/reset", flow_id=flow_id, operation="change").status_code == 200
    assert case.post("import/save", preview_id=review["preview_id"]).status_code == 409
    review = case.post("import/preview", flow_id=flow_id, sheet_id=0, title="講義").json["import_review"]
    first = case.post("import/save", preview_id=review["preview_id"]).json["saved_version"]
    assert case.post("import/save", preview_id=review["preview_id"]).json["saved_version"] == first
    picker = case.connect("picker")
    ticket = case.post("import/picker/token", flow_id=picker).json["ticket"]
    response = case.post("import/picker/select", flow_id=picker, ticket=ticket, file_id="sheet-id")
    assert response.status_code == 200 and response.json["preselected"] is None
    result = case.post("import/preview", flow_id=picker, sheet_id=0, title="新講義")
    second = case.post("import/save", preview_id=result.json["import_review"]["preview_id"]).json["saved_version"]
    assert (first["import_id"], first["import_version"]) == (second["import_id"], "1")
    assert second["import_version"] == "2"
    assert set(case.sheet_tokens) == {"fake-sheets-access"}
    canceled = case.post("import/preview", source="sheet-id").json["flow_id"]
    review = case.post("import/preview", flow_id=canceled, sheet_id=7).json["import_review"]
    assert case.sheets.reads[-1] == ("sheet-id", 7)
    assert case.post("import/reset", flow_id=canceled, operation="cancel").status_code == 200
    assert case.post("import/save", preview_id=review["preview_id"]).status_code == 409
    with case.app.app_context():
        for version in ("1", "2"):
            catalog = get_course_catalog(case.teacher, "course", first["import_id"], version)
            assert catalog["questions"][1]["type"] == "group"
        assert db.get_db().execute("SELECT COUNT(*) FROM notes_versions WHERE course_id='course'").fetchone()[0] == 2


def test_unbound_legacy_preview_and_failed_save_leave_no_partial_version(case):
    with case.app.app_context():
        old = create_import_preview(case.teacher, "course", "sheet-id", 0, "old", parse_layout(case.sheets.grid))
    assert case.post("import/save", preview_id=old).status_code == 409
    flow = case.connect("sheets")
    review = case.post("import/preview", flow_id=flow, sheet_id=0).json["import_review"]
    with case.app.app_context(), db.get_db() as conn:
        conn.execute("""CREATE TRIGGER fail_save BEFORE INSERT ON notes_versions
                        BEGIN SELECT RAISE(ABORT, 'test interruption'); END""")
    assert case.post("import/save", preview_id=review["preview_id"]).status_code == 500
    with case.app.app_context(), db.get_db() as conn:
        assert conn.execute("SELECT COUNT(*) FROM notes_versions").fetchone()[0] == 0
        assert conn.execute("SELECT completed FROM notes_import_flows WHERE id=?", (flow,)).fetchone()[0] == 0
        conn.execute("DROP TRIGGER fail_save")
    assert case.post("import/save", preview_id=review["preview_id"]).json["saved_version"]["import_version"] == "1"


def test_google_writeback_legacy_version_uses_personal_grant_and_preserves_denied_source(case):
    with case.app.app_context():
        preview = create_import_preview(case.teacher, "course", "sheet-id", 0, "old", parse_layout(case.sheets.grid))
        import_id, version = save_import(case.teacher, "course", preview)
    snapshot = _snapshot(case.app, case.teacher, {"import_id": import_id, "import_version": version})
    case.app.config["NOTES_ENDED_SNAPSHOT"] = lambda *_: snapshot
    data = {"activity_id": snapshot.activity_id}
    denied = case.post("writeback/preview", **data)
    assert denied.status_code == 401 and not case.sheet_tokens and not case.sheets.writes
    flow = denied.json["flow_id"]
    params = case.start(flow, "sheets")
    assert case.callback("sheets", params).json["activity_id"] == snapshot.activity_id
    assert not case.sheet_tokens
    review = case.post("writeback/preview", **data).json["writeback_review"]
    data["preview_id"] = review["preview_id"]
    assert len(review["targets"]) == 2 and review["skipped_count"] == 1
    assert not case.sheets.writes

    def readonly(*args):
        raise AppError("SHEETS_ACCESS_DENIED", "viewer", 403)

    write = case.sheets.write
    case.sheets.write = readonly
    assert case.post("writeback/confirm", **data).status_code == 403
    assert not case.sheets.writes
    case.sheets.write = write
    result = case.post("writeback/confirm", **data).json["writeback_review"]
    assert result["status"] == "verified" and set(case.sheet_tokens) == {"fake-sheets-access"}
    assert len(case.sheets.writes) == 1


def test_missing_picker_setup_and_plain_html_browse_are_independent(case, monkeypatch):
    for name in (oauth.PICKER_CLIENT, oauth.API_KEY, oauth.APP_ID):
        with monkeypatch.context() as patch:
            patch.delenv(name)
            page = case.client.get("/notes/courses/course", base_url=ORIGIN)
            assert page.status_code == 200 and b'<details id="notes-import-menu"' in page.data
            assert "仍可貼連結匯入".encode() in page.data and b"apis.google.com" not in page.data
            assert case.post("import/picker").status_code == 503
            assert case.post("import/preview", source="sheet-id").status_code == 401
    assert not case.exchanges and not case.sheet_tokens and not case.drive_calls
    case.connect("sheets")
    monkeypatch.delenv(oauth.PICKER_CLIENT)
    assert case.post("import/preview", source="sheet-id").status_code == 200


@pytest.mark.parametrize("missing", [oauth.TOKEN_KEY, google_login.CLIENT_SECRETS_ENV])
def test_missing_private_sheets_config_fails_closed_with_workspace_available(case, monkeypatch, missing):
    flow = case.post("import/preview", source="sheet-id").json["flow_id"]
    monkeypatch.delenv(missing)
    response = case.post("import/oauth", flow_id=flow, purpose="sheets")
    assert response.status_code == 503
    assert case.client.get("/notes/courses/course", base_url=ORIGIN).status_code == 200
    assert not case.exchanges and not case.sheet_tokens and not case.sheets.writes


def test_callback_access_logger_drops_query_but_keeps_status():
    record = logging.LogRecord("werkzeug", logging.INFO, "", 0, '"%s" %s', (
        "GET /notes/oauth/picker/callback?code=sensitive&state=also-sensitive HTTP/1.1", "303",
    ), None)
    assert _OAuthLogFilter().filter(record)
    assert record.getMessage() == '"GET /notes/oauth/picker/callback HTTP/1.1" 303'


@pytest.mark.parametrize("failure,expected", [
    ("401", "SHEETS_AUTH_REQUIRED"), ("403", "SHEETS_ACCESS_DENIED"), ("network", "SHEETS_WRITE_UNVERIFIED"),
])
def test_personal_sheets_sdk_does_not_resend_failed_writes(monkeypatch, failure, expected):
    attempts = []

    def send(method, url, **kwargs):
        attempts.append((method, url, kwargs))
        if failure == "network":
            raise requests.ConnectionError("synthetic connection failure")
        response = requests.Response()
        response.status_code = int(failure)
        response.reason = "synthetic response"
        response._content = b"{}"
        return response

    monkeypatch.setattr(notes_sheets.requests, "request", send)
    with pytest.raises(AppError) as error:
        notes_sheets.GoogleSheets(access_token="synthetic-teacher-token").write(
            "sheet-id", 0, [{"row": 2, "column": 3, "answer": "文字"}],
        )
    assert error.value.code == expected
    assert len(attempts) == 1
    method, url, options = attempts[0]
    assert method == "POST" and urlsplit(url).netloc == "sheets.googleapis.com"
    assert options["headers"]["Authorization"] == "Bearer synthetic-teacher-token"
    assert options["allow_redirects"] is False
    entry = json.loads(options["data"])["requests"][0]["updateCells"]
    assert entry["fields"] == "userEnteredValue"


def test_additive_migration_restarts_and_rollback_preserve_existing_rows(case, monkeypatch):
    with case.app.app_context():
        conn = db.get_db()
        with conn:
            conn.execute("INSERT INTO teachers (username,password_hash) VALUES ('password-teacher','fixture')")
        old = create_import_preview(case.teacher, "course", "sheet-id", 0, "old", parse_layout(case.sheets.grid))
        import_id, version = save_import(case.teacher, "course", old)
    snapshot = _snapshot(case.app, case.teacher, {"import_id": import_id, "import_version": version})
    with case.app.app_context():
        conn = db.get_db()
        save_writeback(case.teacher, snapshot.activity_id, {"fixture": True}, True)
        conn.executescript(
            "DROP TABLE notes_oauth_attempts; DROP TABLE notes_google_grants; DROP TABLE notes_import_flows;"
            "DROP TABLE notes_auth_sessions; DROP TABLE notes_auth_instance;"
        )
        tables = ("teachers", "teacher_google_identities", "courses", "classrooms", "activities", "notes_versions",
                  "notes_import_previews", "notes_writeback_plans")

        def contents():
            return [[tuple(row) for row in conn.execute(f"SELECT * FROM {table}")] for table in tables]

        before = contents()
        with monkeypatch.context() as patch:
            patch.setattr(db, "SCHEMA", db.SCHEMA + "\nINVALID MIGRATION;")
            with pytest.raises(sqlite3.OperationalError):
                db.init_db()
        assert conn.execute("SELECT 1 FROM sqlite_master WHERE name='notes_auth_instance'").fetchone() is None
        assert contents() == before
        db.init_db()
        identifier = conn.execute("SELECT id FROM notes_auth_instance").fetchone()[0]
        db.init_db()
        assert conn.execute("SELECT id FROM notes_auth_instance").fetchone()[0] == identifier
        assert contents() == before


def test_ciphertext_bound_to_teacher_client_purpose_and_key(case):
    case.connect("sheets")
    with case.app.app_context():
        conn = db.get_db()
        row = conn.execute("SELECT * FROM notes_google_grants").fetchone()
        payload = row["envelope"]
        for owner, purpose, client_id in (
            (case.other, "sheets", "test-main-client"), (case.teacher, "sheets", "test-picker-client"),
            (case.teacher, "picker", "test-main-client"),
        ):
            with pytest.raises(AppError, match="授權設定不可用"):
                oauth._open(oauth._binding(owner, purpose, "", client_id), payload)
    original_key = case.key_file.read_bytes()
    case.key_file.write_bytes(Fernet.generate_key())
    assert case.post("import/preview", source="sheet-id").status_code == 503
    with case.app.app_context():
        assert db.get_db().execute("SELECT envelope FROM notes_google_grants").fetchone()[0] == payload
    case.key_file.write_bytes(original_key)
    assert case.post("import/preview", source="sheet-id").status_code == 200
