"""Course-bound Notes sessions and import flow state."""

from secrets import token_urlsafe
from time import time

from flask import current_app, session

from .db import get_db
from .errors import AppError


_SESSION_KEY = "notes_auth_session"
_FLOW_TTL = 1800
_SESSION_TTL = 12 * 60 * 60


def now():
    return current_app.config.get("NOTES_GOOGLE_NOW", time)()


def stale():
    return AppError("NOTES_FLOW_STALE", "匯入流程已失效，請回到原課程重新操作。", 409)


def browser_session(teacher_id, *, create=False):
    db = get_db()
    sid = session.get(_SESSION_KEY)
    if sid and db.execute(
        "SELECT 1 FROM notes_auth_sessions WHERE id=? AND teacher_id=? AND expires>?",
        (sid, teacher_id, now()),
    ).fetchone():
        return sid
    if not create:
        raise stale()
    sid = token_urlsafe(24)
    with db:
        db.execute(
            """DELETE FROM notes_google_grants WHERE purpose='picker' AND browser IN
               (SELECT id FROM notes_auth_sessions WHERE expires<=?)""", (now(),),
        )
        db.execute("DELETE FROM notes_auth_sessions WHERE expires<=?", (now(),))
        db.execute("DELETE FROM notes_import_flows WHERE expires<=?", (now(),))
        db.execute("INSERT INTO notes_auth_sessions VALUES (?,?,?)", (sid, teacher_id, now() + _SESSION_TTL))
    session[_SESSION_KEY] = sid
    return sid


def revoke_browser_session():
    sid = session.get(_SESSION_KEY)
    if sid:
        with get_db() as db:
            db.execute("DELETE FROM notes_google_grants WHERE purpose='picker' AND browser=?", (sid,))
            db.execute("DELETE FROM notes_auth_sessions WHERE id=?", (sid,))


def create_flow(teacher_id, course_id, kind, spreadsheet_id=None, sheet_hint=None, title="", activity_id=""):
    sid = browser_session(teacher_id, create=True)
    flow_id = token_urlsafe(24)
    with get_db() as db:
        db.execute(
            """INSERT INTO notes_import_flows
               (id,session_id,course_id,kind,spreadsheet_id,sheet_hint,title,activity_id,expires)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (flow_id, sid, course_id, kind, spreadsheet_id, sheet_hint, title, activity_id, now() + _FLOW_TTL),
        )
    return get_flow(teacher_id, course_id, flow_id)


def get_flow(teacher_id, course_id, flow_id, *, revision=None):
    sid = browser_session(teacher_id)
    row = get_db().execute(
        """SELECT f.* FROM notes_import_flows f JOIN courses c ON c.id=f.course_id
           WHERE f.id=? AND f.session_id=? AND f.course_id=? AND c.teacher_id=? AND f.expires>?""",
        (flow_id, sid, course_id, teacher_id, now()),
    ).fetchone()
    if row is None or (revision is not None and row["revision"] != revision):
        raise stale()
    return row


def pick_source(teacher_id, flow, spreadsheet_id, check_grant):
    with get_db() as db:
        db.execute("BEGIN IMMEDIATE")
        current = get_flow(teacher_id, flow["course_id"], flow["id"], revision=flow["revision"])
        if current["kind"] != "picker" or current["spreadsheet_id"] or current["completed"]:
            raise stale()
        check_grant()
        db.execute(
            "UPDATE notes_import_flows SET spreadsheet_id=?, revision=revision+1 WHERE id=?",
            (spreadsheet_id, flow["id"]),
        )


def reset_preview(teacher_id, flow, *, cancel):
    with get_db() as db:
        db.execute("BEGIN IMMEDIATE")
        current = get_flow(teacher_id, flow["course_id"], flow["id"], revision=flow["revision"])
        if current["completed"]:
            raise stale()
        if cancel:
            db.execute("DELETE FROM notes_import_flows WHERE id=?", (flow["id"],))
        else:
            db.execute("UPDATE notes_import_flows SET preview_id=NULL, revision=revision+1 WHERE id=?", (flow["id"],))


def attach_preview(teacher_id, flow, preview_id):
    """Run inside the same transaction as insertion of the Notes preview."""
    latest = get_flow(teacher_id, flow["course_id"], flow["id"], revision=flow["revision"])
    if latest["preview_id"] or latest["completed"]:
        raise stale()
    get_db().execute("UPDATE notes_import_flows SET preview_id=? WHERE id=?", (preview_id, latest["id"]))


def confirm_preview(teacher_id, course_id, preview_id):
    """Run inside the same transaction as version allocation and publication."""
    row = get_db().execute("SELECT id FROM notes_import_flows WHERE preview_id=?", (preview_id,)).fetchone()
    if row is None:
        raise stale()
    flow = get_flow(teacher_id, course_id, row["id"])
    get_db().execute("UPDATE notes_import_flows SET completed=1 WHERE id=?", (flow["id"],))
