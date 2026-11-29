"""Teacher authentication routes and command line account creation."""

import click
from flask import Blueprint, current_app, flash, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from . import google_login
from .db import get_db
from .notes_import_flow import revoke_browser_session


bp = Blueprint("auth", __name__)
GENERIC_LOGIN_ERROR = "帳號或密碼錯誤。"
PASSWORD_LOGIN_DISABLED_ERROR = "本系統僅提供 Google 登入，請使用 Google 帳號登入。"
PASSWORD_LOGIN_HINT = "本機測試可設定環境變數 GUIDED_NOTES_PASSWORD_LOGIN=1 後重新啟動，以開啟帳號密碼登入。"


def password_login_enabled() -> bool:
    return bool(current_app.config.get("PASSWORD_LOGIN_ENABLED"))


def render_login(error: str | None = None, error_code: str | None = None, status: int = 200):
    reason = google_login.unavailable_reason(request.host)
    enabled = password_login_enabled()
    return render_template(
        "login.html", error=error, error_code=error_code,
        google_available=reason is None, google_unavailable_reason=reason,
        password_login_enabled=enabled,
        password_login_hint=PASSWORD_LOGIN_HINT if not enabled and reason is not None else None,
    ), status


@bp.get("/login")
def login():
    return render_login()


@bp.post("/login")
def login_post():
    if not password_login_enabled():
        return render_login(PASSWORD_LOGIN_DISABLED_ERROR, "PASSWORD_LOGIN_DISABLED", 403)
    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    teacher = get_db().execute(
        """SELECT id, password_hash FROM teachers
           WHERE username = ?
             AND NOT EXISTS (SELECT 1 FROM teacher_google_identities g WHERE g.teacher_id = teachers.id)""",
        (username,),
    ).fetchone()
    if teacher is None or not check_password_hash(teacher["password_hash"], password):
        return render_login(GENERIC_LOGIN_ERROR, "LOGIN_FAILED", 401)

    revoke_browser_session()
    session.clear()
    session["teacher_id"] = teacher["id"]
    return redirect(url_for("pages.teacher_home"))


@bp.post("/auth/google/start")
def google_start():
    try:
        attempt_id, authorization_url = google_login.start_login(request.host)
    except google_login.GoogleLoginError as error:
        return render_login(error.message, error.code, error.status_code)
    session[google_login.SESSION_ATTEMPT_KEY] = attempt_id
    return redirect(authorization_url)


@bp.get("/auth/google/callback")
def google_callback():
    attempt_id = session.get(google_login.SESSION_ATTEMPT_KEY)
    try:
        teacher_id = google_login.complete_login(
            request.args, attempt_id, lambda: session.pop(google_login.SESSION_ATTEMPT_KEY, None)
        )
    except google_login.GoogleLoginError as error:
        return render_login(error.message, error.code, error.status_code)
    revoke_browser_session()
    session.clear()
    session["teacher_id"] = teacher_id
    return redirect(url_for("pages.teacher_home"))


@bp.post("/logout")
def logout():
    revoke_browser_session()
    session.clear()
    return redirect(url_for("pages.index"))


@bp.cli.command("create-teacher")
@click.argument("username")
def create_teacher_command(username: str) -> None:
    """Create a teacher; password is prompted without echo and never an argument."""
    username = username.strip()
    if not username:
        raise click.ClickException("教師帳號不可為空。")
    if username.lower().startswith(google_login.GOOGLE_USERNAME_PREFIX):
        raise click.ClickException("以 google: 開頭的帳號保留給 Google 教師，請改用其他帳號名稱。")

    password = click.prompt("請輸入教師密碼", hide_input=True, confirmation_prompt=False)
    confirmation = click.prompt("請再次輸入教師密碼", hide_input=True, confirmation_prompt=False)
    if password != confirmation:
        raise click.ClickException("兩次密碼不一致，請重新執行建立教師帳號指令。")
    if not password:
        raise click.ClickException("密碼不可為空，請重新執行建立教師帳號指令。")

    connection = get_db()
    try:
        connection.execute(
            "INSERT INTO teachers (username, password_hash) VALUES (?, ?)",
            (username, generate_password_hash(password)),
        )
        connection.commit()
    except Exception as error:
        connection.rollback()
        if "UNIQUE constraint failed" in str(error):
            raise click.ClickException("此教師帳號已存在。") from error
        raise
    click.echo(f"教師帳號 {username} 建立完成。")
