"""Teacher Google sign-in: OAuth authorization code flow with PKCE and ID token checks.

External calls (token exchange, ID token verification) and the clock can be replaced
through app.config so tests never touch the network:

- GOOGLE_LOGIN_TOKEN_EXCHANGE(token_uri, form) -> dict with "id_token"
- GOOGLE_LOGIN_ID_TOKEN_VERIFIER(id_token, client_id) -> claims dict
- GOOGLE_LOGIN_NOW() -> float seconds since the epoch
"""

import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import time
import uuid
from pathlib import Path

import requests
from flask import current_app
from google.auth.transport.requests import Request as GoogleAuthRequest
from google.oauth2 import id_token as google_id_token
from google_auth_oauthlib.flow import Flow

from .db import get_db


CLIENT_SECRETS_ENV = "GUIDED_NOTES_GOOGLE_WEB_CLIENT_SECRETS"
SCOPES = ("openid", "email", "profile")
CALLBACK_PATH = "/auth/google/callback"
ALLOWED_HOSTS = ("127.0.0.1:5000", "localhost:5000")
ATTEMPT_LIFETIME_SECONDS = 600
TOKEN_TIMEOUT_SECONDS = 10
GOOGLE_ISSUER = "https://accounts.google.com"
GOOGLE_ISSUERS = {"accounts.google.com", GOOGLE_ISSUER}
GOOGLE_USERNAME_PREFIX = "google:"
GOOGLE_PASSWORD_SENTINEL = "!google-login-only"
SESSION_ATTEMPT_KEY = "google_login_attempt"

RETRY_HINT = "請重新按「使用 Google 登入」再試一次。"


class GoogleLoginError(Exception):
    """A Google sign-in failure shown on the login page with a code and Chinese message."""

    def __init__(self, code: str, message: str, status_code: int = 400) -> None:
        super().__init__(code)
        self.code = code
        self.message = message
        self.status_code = status_code


def _unavailable(reason: str) -> GoogleLoginError:
    return GoogleLoginError("GOOGLE_LOGIN_UNAVAILABLE", f"Google 登入目前無法使用：{reason}", 503)


def _failed() -> GoogleLoginError:
    return GoogleLoginError("GOOGLE_LOGIN_FAILED", f"Google 登入失敗或驗證未通過。{RETRY_HINT}")


def _now() -> float:
    clock = current_app.config.get("GOOGLE_LOGIN_NOW")
    return float(clock()) if callable(clock) else time.time()


def _log_failure(stage: str, error: BaseException | str) -> None:
    detail = error if isinstance(error, str) else type(error).__name__
    current_app.logger.warning("Google login %s failed: %s", stage, detail)


# ---------------------------------------------------------------- configuration


def _project_root() -> Path:
    return Path(current_app.root_path).resolve().parent


def unavailable_reason(host: str) -> str | None:
    """Return why Google sign-in cannot be used, or None. Never opens the client file."""
    raw_path = os.environ.get(CLIENT_SECRETS_ENV, "").strip()
    if not raw_path:
        return f"尚未設定環境變數 {CLIENT_SECRETS_ENV}，目前無法使用 Google 登入。"
    path = Path(raw_path).expanduser()
    if not path.is_file():
        return f"{CLIENT_SECRETS_ENV} 指向的檔案不存在。"
    resolved = path.resolve()
    if resolved.is_relative_to(_project_root()):
        return "Google OAuth client 檔必須放在 repo 之外。"
    if host not in ALLOWED_HOSTS:
        return "請改用 http://127.0.0.1:5000 或 http://localhost:5000 開啟本頁。"
    return None


def _read_client_file(path: Path) -> dict:
    with path.open(encoding="utf-8") as handle:
        return json.load(handle)


def _client_config() -> dict:
    """Load the Web application client config; contents never reach logs or pages."""
    path = Path(os.environ.get(CLIENT_SECRETS_ENV, "").strip()).expanduser()
    try:
        data = _read_client_file(path)
    except (OSError, ValueError) as error:
        _log_failure("client config", error)
        raise _unavailable("無法讀取 Google OAuth client 檔。") from None
    web = data.get("web") if isinstance(data, dict) else None
    required = ("client_id", "client_secret", "auth_uri", "token_uri")
    if not isinstance(web, dict) or any(not isinstance(web.get(key), str) or not web.get(key) for key in required):
        raise _unavailable("Google OAuth client 檔必須是 Web application 類型。")
    return {"web": web}


def redirect_uri_for(host: str) -> str:
    if host not in ALLOWED_HOSTS:
        raise _unavailable("請改用 http://127.0.0.1:5000 或 http://localhost:5000 開啟本頁。")
    return f"http://{host}{CALLBACK_PATH}"


def _state_hash(state: str) -> str:
    return hashlib.sha256(state.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------- start


def start_login(host: str) -> tuple[str, str]:
    """Create a one-time attempt and return (attempt_id, Google authorization URL)."""
    reason = unavailable_reason(host)
    if reason:
        raise _unavailable(reason)
    redirect_uri = redirect_uri_for(host)
    config = _client_config()

    state = secrets.token_urlsafe(32)
    nonce = secrets.token_urlsafe(32)
    flow = Flow.from_client_config(config, scopes=list(SCOPES), redirect_uri=redirect_uri)
    url, _state = flow.authorization_url(
        state=state, nonce=nonce, prompt="select_account", access_type="online"
    )
    verifier = flow.code_verifier
    if not verifier:
        raise _failed()

    attempt_id = secrets.token_urlsafe(16)
    now = _now()
    db = get_db()
    try:
        db.execute("DELETE FROM google_login_attempts WHERE expires_at <= ?", (now,))
        db.execute(
            """INSERT INTO google_login_attempts
               (id, state_hash, nonce, code_verifier, redirect_uri, created_at, expires_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (attempt_id, _state_hash(state), nonce, verifier, redirect_uri, now, now + ATTEMPT_LIFETIME_SECONDS),
        )
        db.commit()
    except BaseException:
        db.rollback()
        raise
    return attempt_id, url


# ---------------------------------------------------------------- callback


def _consume_attempt(state: str) -> sqlite3.Row | None:
    """Atomically mark the attempt for this state as used and wipe its secrets.

    Returns the row as it was before consumption, or None when no attempt matches.
    """
    db = get_db()
    if db.in_transaction:
        db.commit()
    db.execute("BEGIN IMMEDIATE")
    try:
        row = db.execute(
            "SELECT * FROM google_login_attempts WHERE state_hash = ?", (_state_hash(state),)
        ).fetchone()
        if row is not None:
            db.execute(
                """UPDATE google_login_attempts
                   SET consumed_at = COALESCE(consumed_at, ?), nonce = NULL, code_verifier = NULL
                   WHERE id = ?""",
                (_now(), row["id"]),
            )
        db.commit()
    except BaseException:
        db.rollback()
        raise
    return row


def _default_token_exchange(token_uri: str, form: dict) -> dict:
    if not token_uri.startswith("https://"):
        raise ValueError("token endpoint must use https")
    response = requests.post(token_uri, data=form, timeout=TOKEN_TIMEOUT_SECONDS)
    if response.status_code != 200:
        raise RuntimeError(f"token endpoint returned HTTP {response.status_code}")
    return response.json()


def _default_id_token_verifier(token: str, client_id: str) -> dict:
    return google_id_token.verify_oauth2_token(
        token, GoogleAuthRequest(), audience=client_id, clock_skew_in_seconds=10
    )


def _token_exchange():
    replacement = current_app.config.get("GOOGLE_LOGIN_TOKEN_EXCHANGE")
    return replacement if callable(replacement) else _default_token_exchange


def _id_token_verifier():
    replacement = current_app.config.get("GOOGLE_LOGIN_ID_TOKEN_VERIFIER")
    return replacement if callable(replacement) else _default_id_token_verifier


def normalize_issuer(issuer: object) -> str | None:
    if issuer in GOOGLE_ISSUERS:
        return GOOGLE_ISSUER
    return None


def complete_login(args, session_attempt_id: str | None, forget_session_attempt=lambda: None) -> int:
    """Validate a callback and return the teacher id; raise GoogleLoginError otherwise.

    forget_session_attempt is called only when the callback's attempt is the one held in
    this browser's session, so an older attempt's callback never removes the newest one.
    """
    state = args.get("state", "")
    if not state:
        raise _failed()
    attempt = _consume_attempt(state)
    if attempt is None:
        raise _failed()
    matches_session = bool(session_attempt_id) and hmac.compare_digest(attempt["id"], session_attempt_id)
    if matches_session:
        forget_session_attempt()
    if attempt["consumed_at"] is not None or not matches_session:
        raise _failed()
    if attempt["expires_at"] <= _now():
        raise GoogleLoginError("GOOGLE_LOGIN_EXPIRED", f"Google 登入已逾時。{RETRY_HINT}")
    if args.get("error"):
        raise GoogleLoginError("GOOGLE_LOGIN_CANCELLED", f"已取消 Google 登入，未建立或登入任何教師。{RETRY_HINT}")
    code = args.get("code", "")
    if not code or not attempt["nonce"] or not attempt["code_verifier"]:
        raise _failed()

    web = _client_config()["web"]
    form = {
        "code": code,
        "client_id": web["client_id"],
        "client_secret": web["client_secret"],
        "redirect_uri": attempt["redirect_uri"],
        "grant_type": "authorization_code",
        "code_verifier": attempt["code_verifier"],
    }
    try:
        tokens = _token_exchange()(web["token_uri"], form)
    except Exception as error:  # network, HTTP and JSON failures all mean "retry"
        _log_failure("token exchange", error)
        raise _failed() from None
    raw_id_token = tokens.get("id_token") if isinstance(tokens, dict) else None
    if not isinstance(raw_id_token, str) or not raw_id_token:
        _log_failure("token exchange", "missing id_token")
        raise _failed()

    try:
        claims = _id_token_verifier()(raw_id_token, web["client_id"])
    except Exception as error:
        _log_failure("ID token verification", error)
        raise _failed() from None
    if not isinstance(claims, dict):
        raise _failed()

    issuer = normalize_issuer(claims.get("iss"))
    subject = claims.get("sub")
    nonce = claims.get("nonce")
    if (
        issuer is None
        or claims.get("aud") != web["client_id"]
        or not isinstance(subject, str)
        or not subject
        or not isinstance(nonce, str)
        or not hmac.compare_digest(nonce, attempt["nonce"])
    ):
        _log_failure("ID token claims", "claim check rejected")
        raise _failed()

    email = claims.get("email")
    return find_or_create_teacher(issuer, subject, email if isinstance(email, str) else None)


# ---------------------------------------------------------------- identities


def find_or_create_teacher(issuer: str, subject: str, email: str | None) -> int:
    """Return the teacher for (issuer, subject), creating exactly one on first sign-in."""
    db = get_db()
    if db.in_transaction:
        db.commit()
    try:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(
            "SELECT teacher_id FROM teacher_google_identities WHERE issuer = ? AND subject = ?",
            (issuer, subject),
        ).fetchone()
        if row is not None:
            db.execute(
                "UPDATE teacher_google_identities SET email = ? WHERE teacher_id = ?",
                (email, row["teacher_id"]),
            )
            teacher_id = row["teacher_id"]
        else:
            cursor = db.execute(
                "INSERT INTO teachers (username, password_hash) VALUES (?, ?)",
                (f"{GOOGLE_USERNAME_PREFIX}{uuid.uuid4().hex}", GOOGLE_PASSWORD_SENTINEL),
            )
            teacher_id = cursor.lastrowid
            db.execute(
                "INSERT INTO teacher_google_identities (teacher_id, issuer, subject, email) VALUES (?, ?, ?, ?)",
                (teacher_id, issuer, subject, email),
            )
        db.commit()
        return teacher_id
    except sqlite3.IntegrityError:
        db.rollback()
        row = db.execute(
            "SELECT teacher_id FROM teacher_google_identities WHERE issuer = ? AND subject = ?",
            (issuer, subject),
        ).fetchone()
        if row is None:
            raise
        return row["teacher_id"]
    except BaseException:
        db.rollback()
        raise


def teacher_identity(teacher_id: int) -> dict | None:
    row = get_db().execute(
        """SELECT t.username, g.teacher_id AS google_teacher_id, g.email
           FROM teachers t LEFT JOIN teacher_google_identities g ON g.teacher_id = t.id
           WHERE t.id = ?""",
        (teacher_id,),
    ).fetchone()
    if row is None:
        return None
    if row["google_teacher_id"] is not None:
        return {"kind": "google", "label": row["email"] or "Google 教師"}
    return {"kind": "password", "label": row["username"]}
