"""Course, classroom, student membership and activity lifecycle."""

from __future__ import annotations

import hashlib
import re
import secrets
import sqlite3
import time
import uuid
from contextlib import contextmanager

from flask import Blueprint, abort, current_app, jsonify, make_response, redirect, render_template, request, session, url_for

from . import discussion_store
from .db import get_db
from .errors import AppError
from .notes import get_catalog, get_course_catalog, list_available_catalogs, list_course_catalogs as list_notes_course_catalogs
from .notes_store import require_selectable_import


bp = Blueprint("activities", __name__)
PROOF_COOKIE = "guided_notes_join_proof"
JOIN_CODE_LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
UNFINISHED_ACTIVITY_STATUSES = ("preparing", "active")
PRESENCE_PAGE_ID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$")
PRESENCE_TIMEOUT_MS = 4_000
PRESENCE_RETENTION_MS = 120_000


def presence_now_ms() -> int:
    """Return server epoch time in milliseconds; replaceable in deterministic tests."""
    return time.time_ns() // 1_000_000


def _id() -> str:
    return str(uuid.uuid4())


def _not_found() -> AppError:
    return AppError("RESOURCE_NOT_FOUND", "找不到可供此使用者存取的資源。", 404)


def _require_teacher_id(teacher_id: int | None) -> int:
    if teacher_id is None:
        raise AppError("TEACHER_REQUIRED", "請先登入教師帳號。", 401)
    row = get_db().execute("SELECT 1 FROM teachers WHERE id = ?", (teacher_id,)).fetchone()
    if row is None:
        raise AppError("TEACHER_REQUIRED", "請先登入教師帳號。", 401)
    return teacher_id


def _owned_course(connection: sqlite3.Connection, course_id: str, teacher_id: int):
    row = connection.execute(
        "SELECT * FROM courses WHERE id = ? AND teacher_id = ?", (course_id, teacher_id)
    ).fetchone()
    if row is None:
        raise _not_found()
    return row


def notes_course_access(teacher_id: int | None, course_id: str | None) -> bool:
    """Return whether the teacher owns the course requested by Notes."""
    if teacher_id is None or not isinstance(course_id, str) or not course_id.strip():
        return False
    return get_db().execute(
        "SELECT 1 FROM courses WHERE id = ? AND teacher_id = ?", (course_id, teacher_id)
    ).fetchone() is not None


def _available_course_catalogs(teacher_id: int, course_id: str) -> list[dict]:
    if current_app.config.get("DEMO_CATALOG"):
        return list_available_catalogs(teacher_id)
    return list_notes_course_catalogs(teacher_id, course_id)


def _owned_classroom(connection: sqlite3.Connection, classroom_id: str, teacher_id: int):
    row = connection.execute(
        """SELECT cl.*, c.teacher_id FROM classrooms cl
           JOIN courses c ON c.id = cl.course_id
           WHERE cl.id = ? AND c.teacher_id = ?""",
        (classroom_id, teacher_id),
    ).fetchone()
    if row is None:
        raise _not_found()
    return row


@contextmanager
def immediate_transaction(connection: sqlite3.Connection):
    """Serialize a state transition or quiz write with BEGIN IMMEDIATE."""
    if connection.in_transaction:
        raise RuntimeError("activities transaction must begin before any database statement")
    connection.execute("BEGIN IMMEDIATE")
    try:
        yield connection
        connection.commit()
    except BaseException:
        connection.rollback()
        raise


def create_course(teacher_id: int, name: str) -> str:
    teacher_id = _require_teacher_id(teacher_id)
    name = (name or "").strip()
    if not name:
        raise AppError("COURSE_NAME_REQUIRED", "請輸入課程名稱。")
    course_id = _id()
    connection = get_db()
    connection.execute("INSERT INTO courses(id, teacher_id, name) VALUES (?, ?, ?)", (course_id, teacher_id, name))
    connection.commit()
    return course_id


def list_courses(teacher_id: int) -> list[dict]:
    teacher_id = _require_teacher_id(teacher_id)
    return [dict(row) for row in get_db().execute(
        "SELECT id, name, created_at FROM courses WHERE teacher_id = ? ORDER BY created_at DESC, rowid DESC", (teacher_id,)
    ).fetchall()]


def add_course_catalog(teacher_id: int, course_id: str, import_id: str, import_version: str) -> None:
    teacher_id = _require_teacher_id(teacher_id)
    connection = get_db()
    with immediate_transaction(connection):
        _owned_course(connection, course_id, teacher_id)
        require_selectable_import(connection, teacher_id, course_id, import_id)
        summary = next((item for item in _available_course_catalogs(teacher_id, course_id)
                        if item["import_id"] == import_id and item["import_version"] == import_version), None)
        if summary is None:
            raise AppError("CATALOG_NOT_FOUND", "找不到可供此教師存取的題目清單。", 404)
        connection.execute(
            "INSERT OR IGNORE INTO course_catalogs(course_id, import_id, import_version, title, question_count) VALUES (?, ?, ?, ?, ?)",
            (course_id, import_id, import_version, summary["title"], summary["question_count"]),
        )


def list_course_catalogs(teacher_id: int, course_id: str) -> list[dict]:
    _require_teacher_id(teacher_id)
    connection = get_db()
    _owned_course(connection, course_id, teacher_id)
    selectable = {(catalog["import_id"], catalog["import_version"])
                  for catalog in _available_course_catalogs(teacher_id, course_id)}
    return [dict(row) for row in connection.execute(
        "SELECT import_id, import_version, title, question_count FROM course_catalogs WHERE course_id = ? ORDER BY rowid", (course_id,)
    ).fetchall() if (row["import_id"], row["import_version"]) in selectable]


def _new_join_code(connection: sqlite3.Connection) -> str:
    for _ in range(100):
        # D22: two uppercase letters followed by three digits; uniqueness is
        # only required among open classrooms, so closed codes are reusable.
        candidate = "".join(secrets.choice(JOIN_CODE_LETTERS) for _ in range(2)) + f"{secrets.randbelow(1000):03d}"
        if connection.execute("SELECT 1 FROM classrooms WHERE join_code = ? AND status = 'open'", (candidate,)).fetchone() is None:
            return candidate
    raise AppError("JOIN_CODE_UNAVAILABLE", "目前無法產生加入碼，請稍後再試。", 503)


def create_classroom(teacher_id: int, course_id: str, name: str) -> str:
    _require_teacher_id(teacher_id)
    name = (name or "").strip()
    if not name:
        raise AppError("CLASSROOM_NAME_REQUIRED", "請輸入課堂名稱。")
    connection = get_db()
    classroom_id = _id()
    with immediate_transaction(connection):
        _owned_course(connection, course_id, teacher_id)
        code = _new_join_code(connection)
        connection.execute(
            "INSERT INTO classrooms(id, course_id, name, join_code) VALUES (?, ?, ?, ?)",
            (classroom_id, course_id, name, code),
        )
    return classroom_id


def _normalize_team_name(name: str) -> tuple[str, str]:
    display = " ".join((name or "").split())
    if not 1 <= len(display) <= 20:
        raise AppError("TEAM_NAME_INVALID", "組名長度須為 1 至 20 字。")
    return display, display.casefold()


def _current_classroom_proof(connection: sqlite3.Connection, token: str | None, classroom_id: str):
    """Return the browser's valid proof for this classroom, or None for any other or invalid proof."""
    if not token:
        return None
    return connection.execute(
        """SELECT t.name AS team_name, t.name_key FROM student_proofs p
           JOIN teams t ON t.id = p.team_id AND t.classroom_id = p.classroom_id
           WHERE p.token_hash = ? AND p.revoked_at IS NULL AND p.classroom_id = ?""",
        (hashlib.sha256(token.encode()).hexdigest(), classroom_id),
    ).fetchone()


def join_classroom(join_code: str, team_name: str, current_token: str | None = None) -> tuple[str | None, str]:
    """Join an open classroom; returns (None, classroom_id) when the browser resumes its team.

    SpecKit Issue #17 (minimal): a browser holding a valid proof for this open
    classroom keeps that team. Only token hashes are stored, so a resumed join
    returns no token and the caller keeps the browser's existing cookie.
    """
    display, name_key = _normalize_team_name(team_name)
    connection = get_db()
    token = secrets.token_urlsafe(32)
    with immediate_transaction(connection):
        classroom = connection.execute(
            "SELECT id FROM classrooms WHERE join_code = ? AND status = 'open'", ((join_code or "").strip().upper(),)
        ).fetchone()
        if classroom is None:
            raise AppError("CLASSROOM_NOT_JOINABLE", "課堂不存在或已結束，無法加入。", 404)
        current = _current_classroom_proof(connection, current_token, classroom["id"])
        if current is not None:
            if current["name_key"] == name_key:
                return None, classroom["id"]
            raise AppError("TEAM_ALREADY_JOINED",
                           f"此瀏覽器已加入本課堂的「{current['team_name']}」，不能改加入其他組別。", 409)
        team = connection.execute(
            "SELECT id FROM teams WHERE classroom_id = ? AND name_key = ?", (classroom["id"], name_key)
        ).fetchone()
        team_id = team["id"] if team else _id()
        if team is None:
            connection.execute(
                "INSERT INTO teams(id, classroom_id, name, name_key) VALUES (?, ?, ?, ?)",
                (team_id, classroom["id"], display, name_key),
            )
        connection.execute(
            "INSERT INTO student_proofs(id, classroom_id, team_id, token_hash) VALUES (?, ?, ?, ?)",
            (_id(), classroom["id"], team_id, hashlib.sha256(token.encode()).hexdigest()),
        )
        connection.execute("UPDATE classrooms SET state_version = state_version + 1 WHERE id = ?", (classroom["id"],))
    return token, classroom["id"]


def _proof(connection: sqlite3.Connection, token: str | None):
    if not token:
        raise AppError("STUDENT_PROOF_INVALID", "加入證明無效或已失效。", 401)
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    row = connection.execute(
        """SELECT p.classroom_id, p.team_id, t.name AS team_name, cl.name AS classroom_name,
                  cl.status AS classroom_status, cl.state_version
           FROM student_proofs p JOIN teams t ON t.id = p.team_id
           JOIN classrooms cl ON cl.id = p.classroom_id
           WHERE p.token_hash = ? AND p.revoked_at IS NULL AND t.classroom_id = p.classroom_id""",
        (token_hash,),
    ).fetchone()
    if row is None:
        raise AppError("STUDENT_PROOF_INVALID", "加入證明無效或已失效。", 401)
    return row


def _selected_activity(connection: sqlite3.Connection, classroom_id: str):
    # D13: a classroom has at most one unfinished activity, which wins; otherwise
    # the latest ended activity by ended_seq. Legacy rows may still hold several
    # unfinished activities; active wins and rowid keeps the choice deterministic.
    return connection.execute(
        """SELECT * FROM activities WHERE classroom_id = ?
           ORDER BY CASE status WHEN 'active' THEN 0 WHEN 'preparing' THEN 1 ELSE 2 END,
                    CASE status WHEN 'ended' THEN ended_seq END DESC,
                    rowid DESC LIMIT 1""",
        (classroom_id,),
    ).fetchone()


def _has_unfinished_activity(connection: sqlite3.Connection, classroom_id: str) -> bool:
    return connection.execute(
        "SELECT 1 FROM activities WHERE classroom_id = ? AND status IN ('preparing', 'active') LIMIT 1", (classroom_id,)
    ).fetchone() is not None


def _unfinished_activity_error() -> AppError:
    return AppError("ACTIVITY_ALREADY_ACTIVE", "請先結束目前的活動。", 409)


def _question_numbers(connection: sqlite3.Connection, activity_id: str) -> list[str]:
    return [row[0] for row in connection.execute(
        "SELECT display_number FROM activity_questions WHERE activity_id = ? ORDER BY question_order", (activity_id,)
    ).fetchall()]


def student_state(token: str | None) -> dict:
    connection = get_db()
    proof = _proof(connection, token)
    if proof["classroom_status"] == "closed":
        return {"classroom_ended": True, "state_version": proof["state_version"]}
    activity = _selected_activity(connection, proof["classroom_id"])
    result = {
        "classroom_id": proof["classroom_id"],
        "classroom_name": proof["classroom_name"], "team_name": proof["team_name"],
        "classroom_status": proof["classroom_status"], "classroom_ended": proof["classroom_status"] == "closed",
        "activity": None, "state_version": proof["state_version"],
    }
    if activity is not None:
        result["activity"] = {
            "id": activity["id"], "name": activity["title"], "phase": activity["status"],
            "question_numbers": _question_numbers(connection, activity["id"]),
        }
    return result


def _presence_proof(connection: sqlite3.Connection, token: str | None, classroom_id: str, page_id: str):
    if not token:
        raise AppError("STUDENT_PROOF_INVALID", "加入證明無效或已失效。", 401)
    if not isinstance(page_id, str) or not PRESENCE_PAGE_ID.fullmatch(page_id):
        raise AppError("PRESENCE_PAGE_ID_INVALID", "分頁識別格式無效。", 400)
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    proof = connection.execute(
        """SELECT p.id, p.classroom_id, p.team_id, cl.status AS classroom_status
           FROM student_proofs p JOIN classrooms cl ON cl.id = p.classroom_id
           JOIN teams t ON t.id = p.team_id AND t.classroom_id = p.classroom_id
           WHERE p.token_hash = ? AND p.revoked_at IS NULL""",
        (token_hash,),
    ).fetchone()
    if proof is None:
        raise AppError("STUDENT_PROOF_INVALID", "加入證明無效或已失效。", 401)
    if proof["classroom_id"] != classroom_id:
        raise _not_found()
    if proof["classroom_status"] != "open":
        raise AppError("CLASSROOM_CLOSED", "課堂已結束。", 409)
    return proof


def record_presence_heartbeat(token: str | None, classroom_id: str, page_id: str) -> None:
    connection = get_db()
    proof = _presence_proof(connection, token, classroom_id, page_id)
    now_ms = presence_now_ms()
    connection.execute(
        """INSERT INTO classroom_presence_pages(proof_id, page_id, last_seen_ms, departed_until_ms)
           VALUES (?, ?, ?, NULL)
           ON CONFLICT(proof_id, page_id) DO UPDATE SET
             last_seen_ms = excluded.last_seen_ms,
             departed_until_ms = NULL
           WHERE classroom_presence_pages.departed_until_ms IS NULL
              OR classroom_presence_pages.departed_until_ms <= excluded.last_seen_ms""",
        (proof["id"], page_id, now_ms),
    )
    connection.commit()


def record_presence_leave(token: str | None, classroom_id: str, page_id: str) -> None:
    connection = get_db()
    proof = _presence_proof(connection, token, classroom_id, page_id)
    now_ms = presence_now_ms()
    connection.execute(
        """INSERT INTO classroom_presence_pages(proof_id, page_id, last_seen_ms, departed_until_ms)
           VALUES (?, ?, ?, ?)
           ON CONFLICT(proof_id, page_id) DO UPDATE SET
             departed_until_ms = MAX(COALESCE(classroom_presence_pages.departed_until_ms, 0), excluded.departed_until_ms)""",
        (proof["id"], page_id, now_ms, now_ms + PRESENCE_RETENTION_MS),
    )
    connection.commit()


def _classroom_presence_counts(connection: sqlite3.Connection, classroom_id: str, now_ms: int) -> list[dict]:
    rows = connection.execute(
        """SELECT t.id AS team_id, t.name AS team_name,
                  COUNT(DISTINCT CASE
                    WHEN cl.status = 'open'
                     AND pg.last_seen_ms >= ?
                     AND (pg.departed_until_ms IS NULL OR pg.departed_until_ms <= ?)
                    THEN p.id END) AS online_count
           FROM classrooms cl
           JOIN teams t ON t.classroom_id = cl.id
           LEFT JOIN student_proofs p
             ON p.classroom_id = cl.id AND p.team_id = t.id AND p.revoked_at IS NULL
           LEFT JOIN classroom_presence_pages pg ON pg.proof_id = p.id
           WHERE cl.id = ?
           GROUP BY t.id, t.name
           ORDER BY t.rowid""",
        (now_ms - PRESENCE_TIMEOUT_MS, now_ms, classroom_id),
    ).fetchall()
    return [dict(row) for row in rows]


def classroom_presence_counts(classroom_id: str, *, clean_expired: bool = False) -> list[dict]:
    connection = get_db()
    now_ms = presence_now_ms()
    if clean_expired:
        connection.execute(
            """DELETE FROM classroom_presence_pages
               WHERE proof_id IN (SELECT id FROM student_proofs WHERE classroom_id = ?)
                 AND ((departed_until_ms IS NOT NULL AND departed_until_ms <= ?)
                   OR (departed_until_ms IS NULL AND last_seen_ms < ?))""",
            (classroom_id, now_ms, now_ms - PRESENCE_RETENTION_MS - PRESENCE_TIMEOUT_MS),
        )
        connection.commit()
    return _classroom_presence_counts(connection, classroom_id, now_ms)


def create_activity(teacher_id: int, classroom_id: str, import_id: str, import_version: str, title: str | None = None) -> str:
    _require_teacher_id(teacher_id)
    connection = get_db()
    activity_id = _id()
    with immediate_transaction(connection):
        classroom = _owned_classroom(connection, classroom_id, teacher_id)
        if classroom["status"] != "open":
            raise AppError("CLASSROOM_CLOSED", "課堂已結束，不能建立活動。", 409)
        if _has_unfinished_activity(connection, classroom_id):
            raise _unfinished_activity_error()
        course_id = classroom["course_id"]
        require_selectable_import(connection, teacher_id, course_id, import_id)
        catalog_link = connection.execute(
            "SELECT title FROM course_catalogs WHERE course_id = ? AND import_id = ? AND import_version = ?",
            (course_id, import_id, import_version),
        ).fetchone()
        if catalog_link is None:
            raise AppError("CATALOG_NOT_IN_COURSE", "此題目清單尚未加入課程。", 404)
        if current_app.config.get("DEMO_CATALOG"):
            catalog = get_catalog(teacher_id, import_id, import_version)
        else:
            catalog = get_course_catalog(teacher_id, course_id, import_id, import_version)
        activity_title = (title or "").strip() or catalog_link["title"]
        connection.execute(
            "INSERT INTO activities(id, classroom_id, import_id, import_version, title) VALUES (?, ?, ?, ?, ?)",
            (activity_id, classroom_id, import_id, import_version, activity_title),
        )
        connection.executemany(
            "INSERT INTO activity_questions(activity_id, question_id, display_number, question_order) VALUES (?, ?, ?, ?)",
            [(activity_id, q["question_id"], q["display_number"], index)
             for index, q in enumerate(catalog["questions"], 1)],
        )
        # SpecKit 016: a new activity closes the discussion wall in the same transaction.
        discussion_store.close_in_transaction(connection, classroom_id)
        connection.execute("UPDATE classrooms SET state_version = state_version + 1 WHERE id = ?", (classroom_id,))
    return activity_id


def _transition_activity(teacher_id: int, classroom_id: str, activity_id: str, transition: str) -> None:
    _require_teacher_id(teacher_id)
    connection = get_db()
    with immediate_transaction(connection):
        classroom = _owned_classroom(connection, classroom_id, teacher_id)
        if classroom["status"] != "open":
            raise AppError("CLASSROOM_CLOSED", "課堂已結束。", 409)
        activity = connection.execute(
            "SELECT status FROM activities WHERE id = ? AND classroom_id = ?", (activity_id, classroom_id)
        ).fetchone()
        if activity is None:
            raise _not_found()
        if transition == "start":
            if activity["status"] != "preparing":
                raise AppError("ACTIVITY_NOT_PREPARING", "只有準備中的活動可以開始。", 409)
            if connection.execute("SELECT 1 FROM activities WHERE classroom_id = ? AND status = 'active'", (classroom_id,)).fetchone():
                raise AppError("ACTIVITY_ALREADY_ACTIVE", "此課堂已有搶答中的活動。", 409)
            connection.execute("UPDATE activities SET status='active', started_at=CURRENT_TIMESTAMP WHERE id=?", (activity_id,))
            discussion_store.close_in_transaction(connection, classroom_id)
            connection.execute("UPDATE classrooms SET state_version = state_version + 1 WHERE id = ?", (classroom_id,))
        else:
            if activity["status"] not in UNFINISHED_ACTIVITY_STATUSES:
                raise AppError("ACTIVITY_NOT_ACTIVE", "只有準備中或搶答中的活動可以結束。", 409)
            connection.execute("UPDATE classrooms SET state_version = state_version + 1 WHERE id = ?", (classroom_id,))
            end_sequence = connection.execute(
                "SELECT state_version FROM classrooms WHERE id = ?", (classroom_id,)
            ).fetchone()[0]
            connection.execute(
                "UPDATE activities SET status='ended', ended_at=CURRENT_TIMESTAMP, ended_seq=? WHERE id=?",
                (end_sequence, activity_id),
            )


def start_activity(teacher_id: int, classroom_id: str, activity_id: str) -> None:
    _transition_activity(teacher_id, classroom_id, activity_id, "start")


def end_activity(teacher_id: int, classroom_id: str, activity_id: str) -> None:
    _transition_activity(teacher_id, classroom_id, activity_id, "end")


def close_classroom(teacher_id: int, classroom_id: str) -> None:
    _require_teacher_id(teacher_id)
    connection = get_db()
    with immediate_transaction(connection):
        classroom = _owned_classroom(connection, classroom_id, teacher_id)
        if classroom["status"] == "closed":
            return
        connection.execute("UPDATE classrooms SET status='closed', closed_at=CURRENT_TIMESTAMP, state_version=state_version+1 WHERE id=?", (classroom_id,))
        discussion_store.close_in_transaction(connection, classroom_id)
        end_sequence = connection.execute(
            "SELECT state_version FROM classrooms WHERE id = ?", (classroom_id,)
        ).fetchone()[0]
        connection.execute(
            "UPDATE activities SET status='ended', ended_at=CURRENT_TIMESTAMP, ended_seq=? WHERE classroom_id=? AND status IN ('preparing', 'active')",
            (end_sequence, classroom_id),
        )


def assert_submission_eligible(connection: sqlite3.Connection, classroom_id: str, activity_id: str,
                               team_id: str, question_id: str) -> None:
    """Raise AppError unless a quiz submission is eligible inside the caller's transaction.

    The caller must execute BEGIN IMMEDIATE before calling, write the answer on
    this same connection, and commit/rollback the entire transaction itself.
    This function never starts, commits, or rolls back a transaction.
    """
    if not connection.in_transaction:
        raise RuntimeError("assert_submission_eligible requires an active caller-owned transaction")
    classroom = connection.execute("SELECT status FROM classrooms WHERE id=?", (classroom_id,)).fetchone()
    if classroom is None:
        raise AppError("ACTIVITY_CLASSROOM_MISMATCH", "活動或課堂不可用。", 404)
    if classroom["status"] != "open":
        raise AppError("CLASSROOM_CLOSED", "課堂已結束，不能送出答案。", 409)
    activity = connection.execute(
        "SELECT status FROM activities WHERE id=? AND classroom_id=?", (activity_id, classroom_id)
    ).fetchone()
    if activity is None:
        raise AppError("ACTIVITY_CLASSROOM_MISMATCH", "活動或課堂不可用。", 404)
    if activity["status"] != "active":
        raise AppError("ACTIVITY_NOT_ACTIVE", "活動目前不接受答案。", 409)
    team = connection.execute("SELECT 1 FROM teams WHERE id=? AND classroom_id=?", (team_id, classroom_id)).fetchone()
    if team is None:
        raise AppError("TEAM_CLASSROOM_MISMATCH", "組別不屬於此課堂。", 404)
    question = connection.execute(
        "SELECT 1 FROM activity_questions WHERE activity_id=? AND question_id=?", (activity_id, question_id)
    ).fetchone()
    if question is None:
        raise AppError("QUESTION_NOT_IN_ACTIVITY", "題目不屬於此活動。", 404)


def _teacher_classrooms(teacher_id: int, course_id: str) -> list[dict]:
    connection = get_db()
    _owned_course(connection, course_id, teacher_id)
    rows = connection.execute("SELECT * FROM classrooms WHERE course_id=? ORDER BY created_at DESC, rowid DESC", (course_id,)).fetchall()
    return [dict(row) for row in rows]


def _teacher_classroom_data(teacher_id: int, classroom_id: str) -> dict:
    connection = get_db()
    classroom = dict(_owned_classroom(connection, classroom_id, teacher_id))
    classroom["teams"] = [dict(r) for r in connection.execute(
        "SELECT id, name FROM teams WHERE classroom_id=? ORDER BY created_at, rowid", (classroom_id,)
    ).fetchall()]
    classroom["activities"] = []
    classroom["has_unfinished_activity"] = _has_unfinished_activity(connection, classroom_id)
    for row in connection.execute("SELECT * FROM activities WHERE classroom_id=? ORDER BY created_at, rowid", (classroom_id,)).fetchall():
        activity = dict(row)
        activity["question_numbers"] = _question_numbers(connection, activity["id"])
        classroom["activities"].append(activity)
    return classroom


@bp.get("/")
def placeholder():
    return redirect(url_for("activities.teacher_courses")) if session.get("teacher_id") else render_template("activities_join.html")


@bp.get("/teacher/courses")
def teacher_courses():
    if not session.get("teacher_id"):
        return redirect(url_for("auth.login"))
    return render_template("activities_courses.html", courses=list_courses(session["teacher_id"]))


@bp.post("/teacher/courses")
def teacher_create_course():
    course_id = create_course(session.get("teacher_id"), request.form.get("name", ""))
    return redirect(url_for("activities.teacher_course", course_id=course_id))


@bp.get("/teacher/courses/<course_id>")
def teacher_course(course_id):
    teacher_id = session.get("teacher_id")
    if not teacher_id:
        return redirect(url_for("auth.login"))
    connection = get_db()
    course = dict(_owned_course(connection, course_id, teacher_id))
    catalogs = list_course_catalogs(teacher_id, course_id)
    available = _available_course_catalogs(teacher_id, course_id)
    classrooms = _teacher_classrooms(teacher_id, course_id)
    return render_template("activities_course.html", course=course, catalogs=catalogs,
                           available=available, classrooms=classrooms)


@bp.post("/teacher/courses/<course_id>/catalogs")
def teacher_add_catalog(course_id):
    add_course_catalog(session.get("teacher_id"), course_id, request.form.get("import_id", ""), request.form.get("import_version", ""))
    return redirect(url_for("activities.teacher_course", course_id=course_id))


@bp.post("/teacher/courses/<course_id>/classrooms")
def teacher_create_classroom(course_id):
    classroom_id = create_classroom(session.get("teacher_id"), course_id, request.form.get("name", ""))
    return redirect(url_for("activities.teacher_classroom", classroom_id=classroom_id))


@bp.get("/teacher/classrooms/<classroom_id>")
def teacher_classroom(classroom_id):
    teacher_id = session.get("teacher_id")
    if not teacher_id:
        return redirect(url_for("auth.login"))
    classroom = _teacher_classroom_data(teacher_id, classroom_id)
    catalogs = list_course_catalogs(teacher_id, classroom["course_id"])
    presence = classroom_presence_counts(classroom_id)
    return render_template("activities_classroom.html", classroom=classroom, catalogs=catalogs, presence=presence)


@bp.post("/teacher/classrooms/<classroom_id>/activities")
def teacher_create_activity(classroom_id):
    activity_id = create_activity(session.get("teacher_id"), classroom_id,
                                  request.form.get("import_id", ""), request.form.get("import_version", ""),
                                  request.form.get("title"))
    return redirect(url_for("activities.teacher_classroom", classroom_id=classroom_id))


@bp.post("/teacher/classrooms/<classroom_id>/activities/<activity_id>/<action>")
def teacher_transition_activity(classroom_id, activity_id, action):
    if action == "start":
        start_activity(session.get("teacher_id"), classroom_id, activity_id)
    elif action == "end":
        end_activity(session.get("teacher_id"), classroom_id, activity_id)
    else:
        abort(404)
    return redirect(url_for("activities.teacher_classroom", classroom_id=classroom_id))


@bp.post("/teacher/classrooms/<classroom_id>/close")
def teacher_close_classroom(classroom_id):
    close_classroom(session.get("teacher_id"), classroom_id)
    return redirect(url_for("activities.teacher_classroom", classroom_id=classroom_id))


@bp.get("/api/classrooms/<classroom_id>/state")
def teacher_state_api(classroom_id):
    teacher_id = session.get("teacher_id")
    if not teacher_id:
        raise AppError("TEACHER_REQUIRED", "請先登入教師帳號。", 401)
    classroom = _owned_classroom(get_db(), classroom_id, teacher_id)
    activity = _selected_activity(get_db(), classroom_id)
    return jsonify(_teacher_state(classroom, activity))


@bp.get("/api/classrooms/<classroom_id>/presence")
def teacher_presence_api(classroom_id):
    teacher_id = session.get("teacher_id")
    if not teacher_id:
        raise AppError("TEACHER_REQUIRED", "請先登入教師帳號。", 401)
    classroom = _owned_classroom(get_db(), classroom_id, teacher_id)
    return jsonify({"classroom_id": classroom_id,
                    "teams": classroom_presence_counts(classroom_id, clean_expired=True)})


def _presence_form_page_id() -> str:
    if set(request.form.keys()) != {"csrf_token", "page_id"}:
        raise AppError("PRESENCE_REQUEST_INVALID", "在線狀態請求欄位無效。", 400)
    return request.form.get("page_id", "")


@bp.post("/api/classrooms/<classroom_id>/presence/heartbeat")
def student_presence_heartbeat(classroom_id):
    page_id = _presence_form_page_id()
    record_presence_heartbeat(request.cookies.get(PROOF_COOKIE), classroom_id, page_id)
    return jsonify({"ok": True})


@bp.post("/api/classrooms/<classroom_id>/presence/leave")
def student_presence_leave(classroom_id):
    page_id = _presence_form_page_id()
    record_presence_leave(request.cookies.get(PROOF_COOKIE), classroom_id, page_id)
    return jsonify({"ok": True})


def _teacher_state(classroom, activity):
    result = {"classroom_id": classroom["id"], "classroom_name": classroom["name"],
              "classroom_status": classroom["status"], "state_version": classroom["state_version"], "activity": None}
    if activity:
        result["activity"] = {"id": activity["id"], "name": activity["title"], "phase": activity["status"],
                              "question_numbers": _question_numbers(get_db(), activity["id"])}
    return result


@bp.get("/join")
def student_join_page():
    return render_template("activities_join.html")


@bp.post("/join")
def student_join():
    token, _classroom_id = join_classroom(request.form.get("join_code", ""), request.form.get("team_name", ""),
                                          request.cookies.get(PROOF_COOKIE))
    response = make_response(redirect(url_for("activities.student_page")))
    if token is not None:
        response.set_cookie(PROOF_COOKIE, token, httponly=True, samesite="Lax", secure=bool(request.is_secure), path="/")
    return response


@bp.get("/student")
def student_page():
    state = student_state(request.cookies.get(PROOF_COOKIE))
    return render_template("activities_student.html", state=state)


@bp.get("/api/student/state")
def student_state_api():
    return jsonify(student_state(request.cookies.get(PROOF_COOKIE)))
