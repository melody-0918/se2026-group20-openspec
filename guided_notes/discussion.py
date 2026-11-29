"""Teacher-controlled anonymous discussion wall (SpecKit 016).

Teachers pick one question of an ended activity in the same open classroom,
choose one or more current team answers and publish them as anonymous cards.
Students read the published payload through quiz's student state; this module
only serves teacher APIs. It never changes submissions, ranks or winners.
"""

from __future__ import annotations

import hashlib
import hmac
import json

from flask import Blueprint, current_app, jsonify, request, session

from . import activities, discussion_store, quiz
from .db import get_db
from .errors import AppError

bp = Blueprint("discussion", __name__)
CARD_LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
MAX_CARDS = len(CARD_LETTERS)
STALE_MESSAGE = "講評已在其他分頁更新，請重新整理"


def _teacher() -> int:
    return activities._require_teacher_id(session.get("teacher_id"))


def _selection_invalid(message: str = "選取的答案無效，請重新選擇。") -> AppError:
    return AppError("DISCUSSION_SELECTION_INVALID", message, 400)


def _request_invalid() -> AppError:
    return AppError("DISCUSSION_REQUEST_INVALID", "講評請求資料無效。", 400)


def _require_open_without_unfinished(connection, classroom) -> None:
    if classroom["status"] != "open":
        raise AppError("CLASSROOM_CLOSED", "課堂已結束，不能講評。", 409)
    if activities._has_unfinished_activity(connection, classroom["id"]):
        raise AppError("DISCUSSION_UNFINISHED_ACTIVITY", "課堂內有準備中或搶答中的活動，請先結束活動再講評。", 409)


def _ended_activity(connection, classroom_id: str, activity_id):
    row = quiz._activity(connection, activity_id) if isinstance(activity_id, str) and activity_id else None
    if row is None or row["classroom_id"] != classroom_id:
        raise AppError("ACTIVITY_NOT_FOUND", "找不到此活動或無權存取。", 404)
    if row["status"] != "ended":
        raise AppError("DISCUSSION_ACTIVITY_NOT_ENDED", "只能講評已結束的活動。", 409)
    return row


def _question(activity, question_id):
    """Read the fixed-version question; done outside write transactions (catalog is immutable)."""
    question = next((q for q in quiz._question_map(activity) if q["question_id"] == question_id), None)
    if question is None:
        raise _selection_invalid("題目不屬於此活動。")
    return question


def _current_submissions(connection, activity_id: str, question_id: str) -> list:
    # Ordered by team join order, never by accepted sequence.
    return connection.execute(
        """SELECT s.id AS submission_pk, t.name AS team_name FROM quiz_submissions s
           JOIN teams t ON t.id = s.team_id
           WHERE s.activity_id = ? AND s.question_id = ? AND s.is_current = 1
           ORDER BY t.rowid""",
        (activity_id, question_id),
    ).fetchall()


def _answers(connection, submission_pk: int, question) -> list[dict]:
    texts = {row["item_id"]: row["text"] for row in connection.execute(
        "SELECT item_id, text FROM quiz_answers WHERE submission_pk = ?", (submission_pk,))}
    return [{"label": item.get("label", "") or "", "text": texts.get(item["item_id"], "")}
            for item in question["items"]]


def _order_key(activity_id: str, submission_pk: int) -> str:
    """Card order (本組自行決定): HMAC of the server key, unrelated to rank and stable across reloads."""
    secret = current_app.config["SECRET_KEY"]
    key = secret if isinstance(secret, bytes) else str(secret).encode()
    return hmac.new(key, f"{activity_id}:{submission_pk}".encode(), hashlib.sha256).hexdigest()


def _submission_pks(values) -> list[int]:
    if not isinstance(values, list):
        raise _selection_invalid()
    pks = []
    for value in values:
        if isinstance(value, bool):
            raise _selection_invalid()
        if isinstance(value, str) and value.strip().isdigit():
            value = int(value)
        if not isinstance(value, int):
            raise _selection_invalid()
        pks.append(value)
    if not pks:
        raise _selection_invalid("請至少勾選一份答案。")
    if len(pks) > MAX_CARDS:
        raise _selection_invalid(f"一次最多顯示 {MAX_CARDS} 份答案。")
    if len(set(pks)) != len(pks):
        raise _selection_invalid("答案不可重複勾選。")
    return pks


def build_payload(connection, activity, question, submission_pks: list[int]) -> tuple[dict, list[dict]]:
    """Return (student payload, teacher cards). Preview and publish both use this builder."""
    current = {row["submission_pk"]: row for row in _current_submissions(connection, activity["id"], question["question_id"])}
    if any(pk not in current for pk in submission_pks):
        raise _selection_invalid("選取的答案不是此題目前的有效答案。")
    ordered = sorted(submission_pks, key=lambda pk: _order_key(activity["id"], pk))
    cards, teacher_cards = [], []
    for index, pk in enumerate(ordered):
        label = f"答案 {CARD_LETTERS[index]}"
        cards.append({"label": label, "answers": _answers(connection, pk, question)})
        teacher_cards.append({"label": label, "team_name": current[pk]["team_name"], "submission_pk": pk})
    payload = {
        "display_number": question["display_number"],
        "question_text": question.get("question_text", "") or "",
        "items": [{"label": item.get("label", "") or ""} for item in question["items"]],
        "cards": cards,
    }
    return payload, teacher_cards


def _teacher_cards(connection, classroom_id: str) -> list[dict]:
    return [dict(row) for row in connection.execute(
        """SELECT c.label, t.name AS team_name, c.submission_pk FROM classroom_discussion_cards c
           JOIN quiz_submissions s ON s.id = c.submission_pk JOIN teams t ON t.id = s.team_id
           WHERE c.classroom_id = ? ORDER BY c.position""",
        (classroom_id,),
    ).fetchall()]


def teacher_state(teacher_id: int, classroom_id: str) -> dict:
    connection = get_db()
    activities._owned_classroom(connection, classroom_id, teacher_id)
    version, payload = discussion_store.effective_wall(connection, classroom_id)
    result = {"classroom_id": classroom_id, "version": version, "open": payload is not None,
              "activity_id": None, "question_id": None, "content": payload, "cards": []}
    if payload is not None:
        row = connection.execute(
            "SELECT activity_id, question_id FROM classroom_discussions WHERE classroom_id = ?", (classroom_id,)
        ).fetchone()
        result.update(activity_id=row["activity_id"], question_id=row["question_id"],
                      cards=_teacher_cards(connection, classroom_id))
    return result


def candidates(teacher_id: int, classroom_id: str, activity_id: str) -> dict:
    connection = get_db()
    classroom = activities._owned_classroom(connection, classroom_id, teacher_id)
    _require_open_without_unfinished(connection, classroom)
    activity = _ended_activity(connection, classroom_id, activity_id)
    questions = []
    for question in quiz._question_map(activity):
        rows = _current_submissions(connection, activity_id, question["question_id"])
        questions.append({
            "question_id": question["question_id"], "display_number": question["display_number"],
            "candidates": [{"submission_pk": row["submission_pk"], "team_name": row["team_name"],
                            "answers": _answers(connection, row["submission_pk"], question)} for row in rows],
        })
    return {"activity_id": activity_id, "questions": questions}


def preview(teacher_id: int, classroom_id: str, activity_id: str, question_id, submissions) -> dict:
    connection = get_db()
    classroom = activities._owned_classroom(connection, classroom_id, teacher_id)
    _require_open_without_unfinished(connection, classroom)
    activity = _ended_activity(connection, classroom_id, activity_id)
    question = _question(activity, question_id)
    payload, _ = build_payload(connection, activity, question, _submission_pks(submissions))
    return {"content": payload}


def _expected_version(data) -> int:
    value = data.get("expected_version")
    if isinstance(value, bool) or not isinstance(value, int):
        raise _request_invalid()
    return value


def _check_version(connection, classroom_id: str, expected: int) -> int:
    version = discussion_store.current_version(connection, classroom_id)
    if version != expected:
        raise AppError("DISCUSSION_STALE", STALE_MESSAGE, 409)
    return version


def publish(teacher_id: int, classroom_id: str, data) -> dict:
    if not isinstance(data, dict):
        raise _request_invalid()
    expected = _expected_version(data)
    pks = _submission_pks(data.get("submissions"))
    connection = get_db()
    classroom = activities._owned_classroom(connection, classroom_id, teacher_id)
    if classroom["status"] != "open":
        raise AppError("CLASSROOM_CLOSED", "課堂已結束，不能講評。", 409)
    # The fixed-version catalog is read before taking the write lock, like create_activity.
    question = _question(_ended_activity(connection, classroom_id, data.get("activity_id")), data.get("question_id"))
    with activities.immediate_transaction(connection):
        # Recheck every precondition under the write lock (serializes with create/start/close).
        classroom = activities._owned_classroom(connection, classroom_id, teacher_id)
        if classroom["status"] != "open":
            raise AppError("CLASSROOM_CLOSED", "課堂已結束，不能講評。", 409)
        version = _check_version(connection, classroom_id, expected)
        _require_open_without_unfinished(connection, classroom)
        activity = _ended_activity(connection, classroom_id, data.get("activity_id"))
        payload, teacher_cards = build_payload(connection, activity, question, pks)
        new_version = version + 1
        connection.execute(
            """INSERT INTO classroom_discussions(classroom_id, version, status, activity_id, question_id,
                                                payload_json, published_at, closed_at)
               VALUES (?, ?, 'open', ?, ?, ?, CURRENT_TIMESTAMP, NULL)
               ON CONFLICT(classroom_id) DO UPDATE SET
                 version = excluded.version, status = 'open', activity_id = excluded.activity_id,
                 question_id = excluded.question_id, payload_json = excluded.payload_json,
                 published_at = excluded.published_at, closed_at = NULL""",
            (classroom_id, new_version, activity["id"], question["question_id"],
             json.dumps(payload, ensure_ascii=False)),
        )
        connection.execute("DELETE FROM classroom_discussion_cards WHERE classroom_id = ?", (classroom_id,))
        connection.executemany(
            "INSERT INTO classroom_discussion_cards(classroom_id, position, label, submission_pk) VALUES (?, ?, ?, ?)",
            [(classroom_id, index, card["label"], card["submission_pk"]) for index, card in enumerate(teacher_cards, 1)],
        )
    return {"classroom_id": classroom_id, "version": new_version, "open": True,
            "activity_id": activity["id"], "question_id": question["question_id"],
            "content": payload, "cards": teacher_cards}


def close(teacher_id: int, classroom_id: str, data) -> dict:
    if not isinstance(data, dict):
        raise _request_invalid()
    expected = _expected_version(data)
    connection = get_db()
    with activities.immediate_transaction(connection):
        activities._owned_classroom(connection, classroom_id, teacher_id)
        _check_version(connection, classroom_id, expected)
        discussion_store.close_in_transaction(connection, classroom_id)
        version = discussion_store.current_version(connection, classroom_id)
    return {"classroom_id": classroom_id, "version": version, "open": False,
            "activity_id": None, "question_id": None, "content": None, "cards": []}


@bp.get("/api/classrooms/<classroom_id>")
def teacher_state_api(classroom_id):
    return jsonify(teacher_state(_teacher(), classroom_id))


@bp.get("/api/classrooms/<classroom_id>/activities/<activity_id>/candidates")
def candidates_api(classroom_id, activity_id):
    return jsonify(candidates(_teacher(), classroom_id, activity_id))


@bp.get("/api/classrooms/<classroom_id>/activities/<activity_id>/preview")
def preview_api(classroom_id, activity_id):
    teacher_id = _teacher()
    return jsonify(preview(teacher_id, classroom_id, activity_id, request.args.get("question_id"),
                           request.args.getlist("submission")))


@bp.post("/api/classrooms/<classroom_id>/publish")
def publish_api(classroom_id):
    teacher_id = _teacher()
    return jsonify(publish(teacher_id, classroom_id, request.get_json(silent=True)))


@bp.post("/api/classrooms/<classroom_id>/close")
def close_api(classroom_id):
    teacher_id = _teacher()
    return jsonify(close(teacher_id, classroom_id, request.get_json(silent=True)))
