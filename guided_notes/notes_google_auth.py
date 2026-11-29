"""OAuth grants for Notes, independent of the teacher sign-in flow."""

import base64
import hashlib
import json
import os
from pathlib import Path
import re
from secrets import token_urlsafe
from urllib.parse import urlencode

from cryptography.fernet import Fernet, InvalidToken
from flask import current_app
import requests

from . import google_login
from .db import get_db
from .errors import AppError
from .notes_import_flow import browser_session, get_flow, now, stale


SHEETS_SCOPE = "https://www.googleapis.com/auth/spreadsheets"
PICKER_SCOPE = "https://www.googleapis.com/auth/drive.file"
PICKER_CLIENT = "GUIDED_NOTES_GOOGLE_PICKER_CLIENT_SECRETS"
TOKEN_KEY = "GUIDED_NOTES_GOOGLE_TOKEN_KEY_FILE"
API_KEY = "GUIDED_NOTES_PICKER_API_KEY"
APP_ID = "GUIDED_NOTES_PICKER_APP_ID"
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
OIDC = ("openid", "email", "profile")
SCOPES = {"sheets": SHEETS_SCOPE, "picker": PICKER_SCOPE}
_SCOPE_ALIASES = {
    "https://www.googleapis.com/auth/userinfo.email": "email",
    "https://www.googleapis.com/auth/userinfo.profile": "profile",
}
_ATTEMPT_TTL = 600
_TIMEOUT = (3, 10)


def identity(teacher_id):
    return get_db().execute(
        "SELECT issuer, subject FROM teacher_google_identities WHERE teacher_id=?", (teacher_id,)
    ).fetchone()


def required(purpose):
    if purpose == "picker":
        return AppError("PICKER_AUTH_REQUIRED", "請以目前教師的 Google 帳號重新授權選檔。", 401)
    return AppError("SHEETS_AUTH_REQUIRED", "請使用目前教師的 Google 帳號連接或重新連接 Google Sheets。", 401)


def unavailable():
    return AppError("NOTES_GOOGLE_UNAVAILABLE", "講義授權設定不可用，請檢查私有設定或稍後重試。", 503)


def _private_path(name):
    raw = os.environ.get(name, "").strip()
    if not raw:
        raise unavailable()
    path = Path(raw).expanduser().resolve()
    if path.is_relative_to(Path(__file__).resolve().parents[1]):
        raise unavailable()
    return path


def _cipher():
    try:
        return Fernet(_private_path(TOKEN_KEY).read_bytes().strip())
    except (OSError, ValueError):
        raise unavailable() from None


def _binding(teacher_id, purpose, browser, client_id):
    owner = identity(teacher_id)
    if owner is None:
        raise AppError("NOTES_GOOGLE_TEACHER_REQUIRED", "此操作需要 Google 教師身分。", 403)
    instance = get_db().execute("SELECT id FROM notes_auth_instance WHERE singleton=1").fetchone()[0]
    return [instance, teacher_id, owner["issuer"], owner["subject"], purpose, browser, client_id]


def _seal(binding, payload):
    return _cipher().encrypt(json.dumps({"owner": binding, "payload": payload}).encode())


def _open(binding, ciphertext):
    try:
        data = json.loads(_cipher().decrypt(ciphertext))
        if data["owner"] == binding and isinstance(data["payload"], dict):
            return data["payload"]
    except (InvalidToken, KeyError, TypeError, ValueError):
        pass
    raise unavailable()


def picker_ready():
    return bool(os.environ.get(PICKER_CLIENT) and os.environ.get(TOKEN_KEY) and
                os.environ.get(API_KEY) and re.fullmatch(r"[0-9]+", os.environ.get(APP_ID, "")))


def allowed_origin(scheme, host):
    return scheme == "http" and host in google_login.ALLOWED_HOSTS


def _read_client(name):
    try:
        web = json.loads(_private_path(name).read_text(encoding="utf-8"))["web"]
        if all(isinstance(web[key], str) and web[key].strip() for key in ("client_id", "client_secret")):
            return web
    except (OSError, KeyError, TypeError, ValueError):
        pass
    raise unavailable()


def _client(purpose):
    main = _read_client(google_login.CLIENT_SECRETS_ENV)
    if purpose == "sheets":
        return main
    if not picker_ready():
        raise unavailable()
    picker = _read_client(PICKER_CLIENT)
    if picker["client_id"] == main["client_id"]:
        raise unavailable()
    return picker


def _scopes(value, purpose):
    scope = {_SCOPE_ALIASES.get(part, part) for part in value.split()} if isinstance(value, str) else set()
    if SCOPES[purpose] not in scope or scope - {*OIDC, SCOPES[purpose]}:
        raise AppError("NOTES_GOOGLE_SCOPE_INVALID", "Google 實際授予的權限不符，請重新授權。", 403)
    return " ".join(sorted(scope))


def _state_hash(state):
    return hashlib.sha256(state.encode()).hexdigest()


def _grant_row(teacher_id, purpose, sid):
    return get_db().execute(
        "SELECT * FROM notes_google_grants WHERE teacher_id=? AND purpose=? AND browser=?",
        (teacher_id, purpose, sid if purpose == "picker" else ""),
    ).fetchone()


def _revision(row):
    return row["revision"] if row is not None else None


def authorize(teacher_id, flow, purpose, host, redirect_uri):
    if not allowed_origin("http", host) or redirect_uri != f"http://{host}/notes/oauth/{purpose}/callback":
        raise unavailable()
    if purpose == "picker" and (flow["kind"] != "picker" or flow["spreadsheet_id"]):
        raise stale()
    web = _client(purpose)
    sid = flow["session_id"]
    binding = _binding(teacher_id, purpose, sid, web["client_id"])
    state, nonce, verifier = (token_urlsafe(32) for _ in range(3))
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    with get_db() as db:
        db.execute("BEGIN IMMEDIATE")
        current = get_flow(teacher_id, flow["course_id"], flow["id"], revision=flow["revision"])
        if current["completed"] or current["preview_id"]:
            raise stale()
        revision = _revision(_grant_row(teacher_id, purpose, sid))
        secret = _seal(binding, {
            "nonce": nonce, "verifier": verifier, "redirect_uri": redirect_uri,
            "flow_revision": flow["revision"], "grant_revision": revision,
        })
        db.execute("DELETE FROM notes_oauth_attempts WHERE expires<=? OR (flow_id=? AND purpose=?)",
                   (now(), flow["id"], purpose))
        db.execute("INSERT INTO notes_oauth_attempts VALUES (?,?,?,?,?)",
                   (_state_hash(state), flow["id"], purpose, now() + _ATTEMPT_TTL, secret))
    params = {
        "client_id": web["client_id"], "redirect_uri": redirect_uri, "response_type": "code",
        "scope": " ".join((*OIDC, SCOPES[purpose])), "state": state, "nonce": nonce,
        "code_challenge": challenge, "code_challenge_method": "S256",
        "include_granted_scopes": "false", "access_type": "offline" if purpose == "sheets" else "online",
        "prompt": "consent select_account" if purpose == "sheets" else "select_account",
    }
    return AUTH_URL + "?" + urlencode(params)


def _exchange(form):
    replacement = current_app.config.get("NOTES_GOOGLE_TOKEN_EXCHANGE")
    try:
        if replacement:
            return replacement(form)
        response = requests.post(TOKEN_URL, data=form, timeout=_TIMEOUT, allow_redirects=False)
        result = response.json()
        if response.status_code == 400 and isinstance(result, dict) and result.get("error") == "invalid_grant":
            return result
        response.raise_for_status()
        if response.status_code == 200:
            return result
    except (requests.RequestException, ValueError, TypeError):
        pass
    raise AppError("NOTES_GOOGLE_REQUEST_FAILED", "暫時無法完成 Google 授權，請稍後重試。", 502)


def _access(payload, purpose, *, inherited_scope=None):
    if not isinstance(payload, dict) or payload.get("error"):
        raise required(purpose)
    token = payload.get("access_token")
    expires = payload.get("expires_in")
    if not isinstance(token, str) or not token or type(expires) is not int or not 0 < expires <= 86400:
        raise required(purpose)
    scope = _scopes(payload.get("scope", inherited_scope), purpose)
    return {"access_token": token, "scope": scope, "expires": now() + expires}


def callback_flow(teacher_id, purpose, state):
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", state):
        return None
    try:
        sid = browser_session(teacher_id)
        row = get_db().execute(
            """SELECT f.id, f.course_id FROM notes_oauth_attempts a JOIN notes_import_flows f ON f.id=a.flow_id
               WHERE a.state_hash=? AND a.purpose=? AND f.session_id=? AND a.expires>?""",
            (_state_hash(state), purpose, sid, now()),
        ).fetchone()
        return get_flow(teacher_id, row["course_id"], row["id"]) if row is not None else None
    except AppError:
        return None


def complete(teacher_id, purpose, args, redirect_uri, check_access):
    state = args.get("state", "")
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", state):
        raise stale()
    web = _client(purpose)
    sid = browser_session(teacher_id)
    binding = _binding(teacher_id, purpose, sid, web["client_id"])
    db = get_db()
    with db:
        db.execute("BEGIN IMMEDIATE")
        attempt = db.execute(
            """SELECT a.*, f.course_id FROM notes_oauth_attempts a JOIN notes_import_flows f ON f.id=a.flow_id
               WHERE a.state_hash=? AND a.purpose=? AND f.session_id=? AND a.expires>?""",
            (_state_hash(state), purpose, sid, now()),
        ).fetchone()
        if attempt is None or attempt["envelope"] is None:
            raise stale()
        secret = _open(binding, attempt["envelope"])
        flow = get_flow(teacher_id, attempt["course_id"], attempt["flow_id"], revision=secret["flow_revision"])
        check_access(flow["course_id"])
        if redirect_uri != secret["redirect_uri"] or flow["completed"]:
            raise stale()
        db.execute("UPDATE notes_oauth_attempts SET envelope=NULL WHERE state_hash=?", (_state_hash(state),))

    if args.get("error"):
        return flow, AppError("NOTES_GOOGLE_CANCELLED", "已取消 Google 授權，可重試或回課程。", 400)
    code = args.get("code", "")
    if not code:
        raise required(purpose)
    tokens = _exchange({
        "grant_type": "authorization_code", "code": code, "client_id": web["client_id"],
        "client_secret": web["client_secret"], "code_verifier": secret["verifier"], "redirect_uri": redirect_uri,
    })
    grant = _access(tokens, purpose)
    verifier = current_app.config.get("NOTES_GOOGLE_ID_TOKEN_VERIFIER", google_login._default_id_token_verifier)
    try:
        id_token = tokens.get("id_token")
        if not isinstance(id_token, str) or not id_token:
            raise ValueError
        claims = verifier(id_token, web["client_id"])
        valid = (
            claims.get("aud") == web["client_id"] and claims.get("nonce") == secret["nonce"]
            and type(claims.get("exp")) in (int, float) and claims["exp"] > now()
            and google_login.normalize_issuer(claims.get("iss")) == binding[2]
            and isinstance(claims.get("sub"), str) and claims["sub"] == binding[3]
        )
    except Exception:
        valid = False
    if not valid:
        raise AppError("NOTES_GOOGLE_ACCOUNT_MISMATCH", "授權帳號與目前教師不符，請使用原 Google 帳號。", 403)
    if purpose == "sheets":
        refresh = tokens.get("refresh_token")
        if not isinstance(refresh, str) or not refresh:
            raise required(purpose)
        grant["refresh_token"] = refresh

    browser = sid if purpose == "picker" else ""
    with db:
        db.execute("BEGIN IMMEDIATE")
        current = get_flow(teacher_id, flow["course_id"], flow["id"], revision=flow["revision"])
        check_access(flow["course_id"])
        active_attempt = db.execute(
            "SELECT 1 FROM notes_oauth_attempts WHERE state_hash=? AND expires>?", (_state_hash(state), now()),
        ).fetchone()
        if (not active_attempt or current["completed"]
                or _revision(_grant_row(teacher_id, purpose, sid)) != secret["grant_revision"]):
            raise stale()
        envelope = _seal(_binding(teacher_id, purpose, browser, web["client_id"]), grant)
        db.execute(
            """INSERT INTO notes_google_grants VALUES (?,?,?,?,?)
               ON CONFLICT(teacher_id,purpose,browser) DO UPDATE SET revision=excluded.revision,
               envelope=excluded.envelope""",
            (teacher_id, purpose, browser, token_urlsafe(18), envelope),
        )
        db.execute("UPDATE notes_import_flows SET revision=revision+1 WHERE id=?", (flow["id"],))
    return flow, None


def grant(teacher_id, purpose, *, refresh=True):
    sid = browser_session(teacher_id)
    row = _grant_row(teacher_id, purpose, sid)
    if row is None:
        raise required(purpose)
    web = _client(purpose)
    binding = _binding(teacher_id, purpose, row["browser"], web["client_id"])
    credentials = _open(binding, row["envelope"])
    _scopes(credentials.get("scope"), purpose)
    if credentials["expires"] > now() + 30:
        return credentials, row["revision"]
    if purpose != "sheets" or not refresh or not credentials.get("refresh_token"):
        raise required(purpose)

    replacement = _exchange({
        "grant_type": "refresh_token", "refresh_token": credentials["refresh_token"],
        "client_id": web["client_id"], "client_secret": web["client_secret"],
    })
    if isinstance(replacement, dict) and replacement.get("error") == "invalid_grant":
        with get_db() as db:
            db.execute("BEGIN IMMEDIATE")
            browser_session(teacher_id)
            db.execute(
                "DELETE FROM notes_google_grants WHERE teacher_id=? AND purpose='sheets' AND browser='' AND revision=?",
                (teacher_id, row["revision"]),
            )
        raise required(purpose)
    updated = _access(replacement, purpose, inherited_scope=credentials["scope"])
    refresh_token = replacement.get("refresh_token", credentials["refresh_token"])
    if not isinstance(refresh_token, str) or not refresh_token:
        raise required(purpose)
    updated["refresh_token"] = refresh_token
    revision = token_urlsafe(18)
    with get_db() as db:
        db.execute("BEGIN IMMEDIATE")
        browser_session(teacher_id)
        if _binding(teacher_id, purpose, "", web["client_id"]) != binding:
            raise stale()
        written = db.execute(
            """UPDATE notes_google_grants SET revision=?, envelope=?
               WHERE teacher_id=? AND purpose='sheets' AND browser='' AND revision=?""",
            (revision, _seal(binding, updated), teacher_id, row["revision"]),
        ).rowcount
    if written:
        return updated, revision
    return grant(teacher_id, purpose, refresh=False)


def drive_file(file_id, token):
    replacement = current_app.config.get("NOTES_GOOGLE_DRIVE_FILE")
    if replacement:
        return replacement(file_id, token)
    try:
        response = requests.get(
            f"https://www.googleapis.com/drive/v3/files/{file_id}",
            params={"fields": "id,mimeType,trashed", "supportsAllDrives": "true"},
            headers={"Authorization": f"Bearer {token}"},
            timeout=_TIMEOUT, allow_redirects=False,
        )
        if response.status_code == 401:
            raise required("picker")
        if response.status_code in (403, 404):
            raise AppError("SHEETS_ACCESS_DENIED", "無法存取選取的試算表。", 403)
        if response.status_code == 200:
            return response.json()
    except (requests.RequestException, ValueError):
        pass
    raise AppError("NOTES_GOOGLE_REQUEST_FAILED", "暫時無法讀取 Google Drive，請稍後重試。", 502)
