import hashlib
import re
import uuid

import pytest
from werkzeug.security import generate_password_hash

from guided_notes import activities
from guided_notes import quiz
from guided_notes.db import get_db, init_db


def _teacher(app, username):
    with app.app_context():
        db = get_db()
        db.execute("INSERT INTO teachers(username,password_hash) VALUES (?,?)", (username, generate_password_hash("pw")))
        db.commit()
        return db.execute("SELECT id FROM teachers WHERE username=?", (username,)).fetchone()[0]


def _classroom(app, owner, name="presence room"):
    app.config["DEMO_CATALOG"] = True
    with app.app_context():
        course = activities.create_course(owner, f"course {name}")
        activities.add_course_catalog(owner, course, "demo-guided-notes", "1")
        classroom = activities.create_classroom(owner, course, name)
        code = get_db().execute("SELECT join_code FROM classrooms WHERE id=?", (classroom,)).fetchone()[0]
        return classroom, code


def _join(app, code, team_name):
    with app.app_context():
        return activities.join_classroom(code, team_name)[0]


def _proof_id(app, token):
    with app.app_context():
        token_hash = hashlib.sha256(token.encode()).hexdigest()
        return get_db().execute("SELECT id FROM student_proofs WHERE token_hash=?", (token_hash,)).fetchone()[0]


def _authenticated_client(app, token=None, teacher_id=None):
    client = app.test_client()
    with client.session_transaction() as session:
        session["csrf_token"] = "presence-csrf"
        if teacher_id is not None:
            session["teacher_id"] = teacher_id
    if token is not None:
        client.set_cookie(activities.PROOF_COOKIE, token)
    return client


def _heartbeat(client, classroom, page_id, **extra):
    return client.post(
        f"/activities/api/classrooms/{classroom}/presence/heartbeat",
        data={"csrf_token": "presence-csrf", "page_id": page_id, **extra},
    )


def _leave(client, classroom, page_id):
    return client.post(
        f"/activities/api/classrooms/{classroom}/presence/leave",
        data={"csrf_token": "presence-csrf", "page_id": page_id},
    )


def test_presence_schema_is_idempotent_and_uses_millisecond_columns(app):
    owner = _teacher(app, "schema-owner")
    classroom, code = _classroom(app, owner)
    token = _join(app, code, "甲組")
    with app.app_context():
        team_id = get_db().execute("SELECT id FROM teams WHERE classroom_id=?", (classroom,)).fetchone()[0]
        activity_id = activities.create_activity(owner, classroom, "demo-guided-notes", "1")
        question_id = get_db().execute(
            "SELECT question_id FROM activity_questions WHERE activity_id=? LIMIT 1", (activity_id,)
        ).fetchone()[0]
        get_db().execute(
            "INSERT INTO quiz_submissions(activity_id,team_id,question_id,submission_id,accepted_sequence) VALUES (?,?,?,?,1)",
            (activity_id, team_id, question_id, "existing-submission"),
        )
        get_db().execute("INSERT INTO quiz_answers(submission_pk,item_id,text,item_order) VALUES (1,'item','kept',1)")
        get_db().commit()
        init_db()
        init_db()
        columns = {row["name"]: row["type"] for row in get_db().execute("PRAGMA table_info(classroom_presence_pages)")}
        assert columns == {
            "proof_id": "TEXT",
            "page_id": "TEXT",
            "last_seen_ms": "INTEGER",
            "departed_until_ms": "INTEGER",
        }
        assert {"idx_classroom_presence_last_seen"} <= {
            row["name"] for row in get_db().execute("PRAGMA index_list(classroom_presence_pages)")
        }
        assert get_db().execute("SELECT COUNT(*) FROM teams WHERE classroom_id=?", (classroom,)).fetchone()[0] == 1
        assert get_db().execute("SELECT COUNT(*) FROM student_proofs WHERE classroom_id=?", (classroom,)).fetchone()[0] == 1
        assert get_db().execute("SELECT COUNT(*) FROM quiz_submissions").fetchone()[0] == 1
        assert get_db().execute("SELECT text FROM quiz_answers").fetchone()[0] == "kept"
    assert token


def test_presence_counts_distinct_proofs_and_all_pages_and_four_second_boundary(app, monkeypatch):
    owner = _teacher(app, "owner")
    classroom, code = _classroom(app, owner)
    first_token = _join(app, code, "甲組")
    second_token = _join(app, code, "甲組")
    empty_group_token = _join(app, code, "乙組")
    now = [1_800_000_000_000]
    monkeypatch.setattr(activities, "presence_now_ms", lambda: now[0])
    first, second = _authenticated_client(app, first_token), _authenticated_client(app, second_token)
    assert _heartbeat(first, classroom, str(uuid.uuid4())).status_code == 200
    page_a, page_b = str(uuid.uuid4()), str(uuid.uuid4())
    assert _heartbeat(first, classroom, page_a).status_code == 200
    assert _heartbeat(first, classroom, page_b).status_code == 200
    assert _heartbeat(second, classroom, str(uuid.uuid4())).status_code == 200
    with app.app_context():
        counts = activities.classroom_presence_counts(classroom)
    assert {item["team_name"]: item["online_count"] for item in counts} == {"甲組": 2, "乙組": 0}

    now[0] += 4_000
    with app.app_context():
        assert {item["team_name"]: item["online_count"] for item in activities.classroom_presence_counts(classroom)}["甲組"] == 2
    now[0] += 1
    with app.app_context():
        assert {item["team_name"]: item["online_count"] for item in activities.classroom_presence_counts(classroom)}["甲組"] == 0
    assert empty_group_token


def test_presence_leave_tombstone_blocks_late_heartbeat_until_120_seconds(app, monkeypatch):
    owner = _teacher(app, "owner")
    classroom, code = _classroom(app, owner)
    token = _join(app, code, "甲組")
    client = _authenticated_client(app, token)
    now = [1_800_000_000_000]
    monkeypatch.setattr(activities, "presence_now_ms", lambda: now[0])
    page_id = str(uuid.uuid4())
    assert _heartbeat(client, classroom, page_id).status_code == 200
    assert _leave(client, classroom, page_id).status_code == 200
    now[0] += 119_999
    assert _heartbeat(client, classroom, page_id).status_code == 200
    with app.app_context():
        row = get_db().execute("SELECT last_seen_ms, departed_until_ms FROM classroom_presence_pages WHERE page_id=?", (page_id,)).fetchone()
        assert row["last_seen_ms"] == 1_800_000_000_000
        assert row["departed_until_ms"] == 1_800_000_120_000
        assert activities.classroom_presence_counts(classroom)[0]["online_count"] == 0
    now[0] += 1
    assert _heartbeat(client, classroom, page_id).status_code == 200
    with app.app_context():
        row = get_db().execute("SELECT last_seen_ms, departed_until_ms FROM classroom_presence_pages WHERE page_id=?", (page_id,)).fetchone()
        assert row["last_seen_ms"] == now[0]
        assert row["departed_until_ms"] is None
        assert activities.classroom_presence_counts(classroom)[0]["online_count"] == 1


def test_presence_endpoints_validate_proof_classroom_csrf_page_id_and_fields(app):
    owner = _teacher(app, "owner")
    classroom, code = _classroom(app, owner, "room one")
    other_classroom, _ = _classroom(app, owner, "room two")
    token = _join(app, code, "甲組")
    page_id = str(uuid.uuid4())
    good = _authenticated_client(app, token)
    assert _heartbeat(good, classroom, "invalid-id").status_code == 400
    assert _heartbeat(good, classroom, page_id, team_id="forged").status_code == 400

    no_proof = _authenticated_client(app)
    assert _heartbeat(no_proof, classroom, page_id).json["error"]["code"] == "STUDENT_PROOF_INVALID"
    assert _heartbeat(_authenticated_client(app, token), other_classroom, page_id).status_code == 404

    no_csrf = app.test_client()
    no_csrf.set_cookie(activities.PROOF_COOKIE, token)
    assert no_csrf.post(f"/activities/api/classrooms/{classroom}/presence/heartbeat", data={"page_id": page_id}).status_code == 400

    with app.app_context():
        get_db().execute("UPDATE student_proofs SET revoked_at='now'")
        get_db().commit()
    assert _heartbeat(good, classroom, page_id).json["error"]["code"] == "STUDENT_PROOF_INVALID"


def test_closed_classroom_rejects_presence_writes_and_teacher_api_returns_zero(app, monkeypatch):
    owner = _teacher(app, "owner")
    classroom, code = _classroom(app, owner)
    token = _join(app, code, "甲組")
    client = _authenticated_client(app, token)
    page_id = str(uuid.uuid4())
    assert _heartbeat(client, classroom, page_id).status_code == 200
    with app.app_context():
        activities.close_classroom(owner, classroom)
    assert _heartbeat(client, classroom, page_id).json["error"]["code"] == "CLASSROOM_CLOSED"
    assert _leave(client, classroom, page_id).json["error"]["code"] == "CLASSROOM_CLOSED"
    teacher_client = _authenticated_client(app, teacher_id=owner)
    response = teacher_client.get(f"/activities/api/classrooms/{classroom}/presence")
    assert response.status_code == 200
    assert response.json["teams"] == [{"team_id": response.json["teams"][0]["team_id"], "team_name": "甲組", "online_count": 0}]


def test_teacher_presence_api_is_authorized_and_scoped_cleanup_only(app, monkeypatch):
    owner, other = _teacher(app, "owner"), _teacher(app, "other")
    classroom, code = _classroom(app, owner, "room one")
    other_classroom, other_code = _classroom(app, owner, "room two")
    token = _join(app, code, "甲組")
    other_token = _join(app, other_code, "乙組")
    now = [1_800_000_000_000]
    monkeypatch.setattr(activities, "presence_now_ms", lambda: now[0])
    statements = []
    from flask import request

    def trace_presence_request():
        if request.path == f"/activities/api/classrooms/{classroom}/presence":
            get_db().set_trace_callback(statements.append)

    app.before_request(trace_presence_request)
    student = _authenticated_client(app, token)
    other_student = _authenticated_client(app, other_token)
    expired_page, live_page, fresh_page, other_page = (str(uuid.uuid4()) for _ in range(4))
    assert _heartbeat(student, classroom, expired_page).status_code == 200
    assert _heartbeat(student, classroom, live_page).status_code == 200
    assert _heartbeat(other_student, other_classroom, other_page).status_code == 200
    assert _leave(student, classroom, expired_page).status_code == 200
    now[0] += 120_000
    assert _heartbeat(student, classroom, fresh_page).status_code == 200
    with app.app_context():
        get_db().execute("UPDATE classroom_presence_pages SET last_seen_ms=? WHERE page_id=?", (now[0] - 200_000, live_page))
        get_db().commit()
    teacher_client = _authenticated_client(app, teacher_id=owner)
    assert not any(statement.lstrip().upper().startswith("DELETE FROM CLASSROOM_PRESENCE_PAGES") for statement in statements)
    statements.clear()
    response = teacher_client.get(f"/activities/api/classrooms/{classroom}/presence")
    assert response.status_code == 200
    deletes = [statement for statement in statements if statement.lstrip().upper().startswith("DELETE FROM CLASSROOM_PRESENCE_PAGES")]
    assert len(deletes) == 1 and "CLASSROOM_ID" in deletes[0].upper()
    with app.app_context():
        assert get_db().execute("SELECT 1 FROM classroom_presence_pages WHERE page_id=?", (expired_page,)).fetchone() is None
        assert get_db().execute("SELECT 1 FROM classroom_presence_pages WHERE page_id=?", (live_page,)).fetchone() is None
        assert get_db().execute("SELECT 1 FROM classroom_presence_pages WHERE page_id=?", (fresh_page,)).fetchone() is not None
        assert get_db().execute("SELECT 1 FROM classroom_presence_pages WHERE page_id=?", (other_page,)).fetchone() is not None
    assert _authenticated_client(app, teacher_id=other).get(f"/activities/api/classrooms/{classroom}/presence").status_code == 404
    assert _authenticated_client(app).get(f"/activities/api/classrooms/{classroom}/presence").json["error"]["code"] == "TEACHER_REQUIRED"


def test_presence_does_not_change_state_version_or_delete_group_and_quiz_data(app, monkeypatch):
    owner = _teacher(app, "owner")
    classroom, code = _classroom(app, owner)
    token = _join(app, code, "甲組")
    now = [1_800_000_000_000]
    monkeypatch.setattr(activities, "presence_now_ms", lambda: now[0])
    client = _authenticated_client(app, token)
    page_id = str(uuid.uuid4())
    with app.app_context():
        team_id = get_db().execute("SELECT id FROM teams WHERE classroom_id=?", (classroom,)).fetchone()[0]
        activity_id = activities.create_activity(owner, classroom, "demo-guided-notes", "1")
        activities.start_activity(owner, classroom, activity_id)
        initial_version = get_db().execute("SELECT state_version FROM classrooms WHERE id=?", (classroom,)).fetchone()[0]
        question_id = "demo-q-01"
        proof_id = _proof_id(app, token)
        answers = {"demo-q-01-item-1": "one", "demo-q-01-item-2": "two"}
        first = quiz.submit_answer(classroom, activity_id, team_id, question_id, "first", answers)
    assert first["accepted_sequence"] == 1
    assert _heartbeat(client, classroom, page_id).status_code == 200
    with app.app_context():
        assert not get_db().in_transaction
    with monkeypatch.context() as patch_context:
        patch_context.setattr(activities, "immediate_transaction", lambda *_args, **_kwargs: pytest.fail("presence must not start an immediate transaction"))
        assert _leave(client, classroom, page_id).status_code == 200
    with app.app_context():
        get_db().execute("UPDATE classroom_presence_pages SET departed_until_ms=? WHERE proof_id=?", (now[0] - 1, proof_id))
        get_db().commit()
    _authenticated_client(app, teacher_id=owner).get(f"/activities/api/classrooms/{classroom}/presence")
    with app.app_context():
        assert get_db().execute("SELECT state_version FROM classrooms WHERE id=?", (classroom,)).fetchone()[0] == initial_version
        assert get_db().execute("SELECT COUNT(*) FROM teams WHERE classroom_id=?", (classroom,)).fetchone()[0] == 1
        assert get_db().execute("SELECT COUNT(*) FROM student_proofs WHERE classroom_id=?", (classroom,)).fetchone()[0] == 1
        assert get_db().execute("SELECT COUNT(*) FROM quiz_submissions").fetchone()[0] == 1
        assert get_db().execute("SELECT COUNT(*) FROM quiz_answers").fetchone()[0] == 2
    with app.app_context():
        second = quiz.submit_answer(classroom, activity_id, team_id, question_id, "second", answers)
        assert second["accepted_sequence"] == 2


def test_student_page_embeds_presence_lifecycle_without_session_storage(app):
    owner = _teacher(app, "owner")
    classroom, code = _classroom(app, owner)
    token = _join(app, code, "甲組")
    page = _authenticated_client(app, token).get("/activities/student").get_data(as_text=True)
    assert "presenceHeartbeatUrl" in page and "setInterval(sendPresenceHeartbeat,1000)" in page
    assert "presenceRequestInFlight" not in page
    assert "window.addEventListener('online',sendPresenceHeartbeat)" in page
    assert "window.addEventListener('pagehide',sendPresenceLeave)" in page
    assert "navigator.sendBeacon" in page and "keepalive:true" in page
    assert "event.persisted" in page and "crypto.randomUUID()" in page
    assert "sessionStorage" not in page
    assert re.search(r"new URLSearchParams\(\{page_id:presencePageId,csrf_token:csrf\}\)", page)


def test_teacher_page_embeds_presence_block_and_request_sequence(app):
    owner = _teacher(app, "owner")
    classroom, code = _classroom(app, owner)
    _join(app, code, "甲組")
    client = _authenticated_client(app, teacher_id=owner)
    page = client.get(f"/activities/teacher/classrooms/{classroom}").get_data(as_text=True)
    assert 'id="classroom-presence"' in page and "人在線" in page
    assert "refreshPresence();setInterval(refreshPresence,1000)" in page
    assert "nextPresenceRequestSequence" in page and "sequence<=appliedPresenceRequestSequence" in page
    assert "sequence!==nextPresenceRequestSequence" not in page
    assert "presenceStale.hidden=false" in page and "presenceStale.hidden=true" in page


def test_presence_endpoints_are_post_and_return_expected_payload(app):
    owner = _teacher(app, "owner")
    classroom, code = _classroom(app, owner)
    token = _join(app, code, "甲組")
    client = _authenticated_client(app, token)
    page_id = str(uuid.uuid4())
    assert _heartbeat(client, classroom, page_id).json == {"ok": True}
    assert _leave(client, classroom, page_id).json == {"ok": True}
    response = _authenticated_client(app, teacher_id=owner).get(f"/activities/api/classrooms/{classroom}/presence")
    assert response.json["teams"][0]["team_name"] == "甲組"
    assert response.json["teams"][0]["online_count"] == 0
