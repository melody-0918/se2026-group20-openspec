from concurrent.futures import ThreadPoolExecutor
import hashlib
import re
import sqlite3
from threading import Event

import pytest

from guided_notes import activities, db, discussion, discussion_store, notes, notes_store, quiz
from guided_notes.errors import AppError
from test_notes import _cell, _post, _save, notes_case
from test_notes_picker import case


def _delete_url(version, course="course"):
    return f"/notes/courses/{course}/imports/{version['import_id']}/delete"


def _confirmation(client, url, **kwargs):
    response = client.get(url, headers={"Accept": "application/json"}, **kwargs)
    assert response.status_code == 200
    return response.json["delete_review"]["token"]


def _finish_delete(client, url, token):
    return client.post(url, data={"delete_token": token, "csrf_token": "notes-fixture"})


def _preview(client):
    return _post(client, "import/preview", source="sheet-id").json["import_review"]


def _make_room(owner, version):
    activities.add_course_catalog(owner, "course", **version)
    return activities.create_classroom(owner, "course", "刪除驗收課堂")


def _team_client(app, room, name):
    conn = db.get_db()
    code = conn.execute("SELECT join_code FROM classrooms WHERE id = ?", (room,)).fetchone()[0]
    proof, _ = activities.join_classroom(code, name)
    team_id = conn.execute(
        "SELECT team_id FROM student_proofs WHERE token_hash = ?", (hashlib.sha256(proof.encode()).hexdigest(),),
    ).fetchone()[0]
    browser = app.test_client()
    browser.set_cookie(activities.PROOF_COOKIE, proof)
    return browser, team_id


def test_additive_deletion_migration_is_repeatable_and_rolls_back(app, client, notes_case, monkeypatch):
    owner, _, _ = notes_case
    old, latest = _save(client), _save(client)
    with app.app_context():
        room = _make_room(owner, old)
        event_id = activities.create_activity(owner, room, **old)
        _, team = _team_client(app, room, "甲")
        activities.start_activity(owner, room, event_id)
        quiz.submit_answer(room, event_id, team, "q-1", "one", {"q-1-item-1": "甲"})
        activities.end_activity(owner, room, event_id)
        notes_store.save_writeback(owner, event_id, {"fixture": True}, False)
        conn = db.get_db()
        conn.execute("ALTER TABLE notes_import_previews DROP COLUMN source_generation")
        conn.execute("DROP TABLE notes_deleted_imports")
        conn.commit()
        preserved = ("teachers", "courses", "notes_versions", "course_catalogs", "activities",
                     "activity_questions", "quiz_submissions", "quiz_answers", "notes_writeback_plans")

        def records():
            return {table: [tuple(row) for row in conn.execute(f"SELECT * FROM {table}")] for table in preserved}

        before = records()
        migrate = db._ensure_notes_source_generation

        def interrupted(connection):
            migrate(connection)
            raise sqlite3.OperationalError("synthetic migration interruption")

        with monkeypatch.context() as broken:
            broken.setattr(db, "_ensure_notes_source_generation", interrupted)
            with pytest.raises(sqlite3.OperationalError, match="synthetic migration"):
                db.init_db()
        assert conn.execute("SELECT name FROM sqlite_master WHERE name='notes_deleted_imports'").fetchone() is None
        assert "source_generation" not in {row["name"] for row in conn.execute("PRAGMA table_info(notes_import_previews)")}
        assert records() == before
        db.init_db()
        db.init_db()
        assert records() == before
        assert conn.execute("SELECT DISTINCT source_generation FROM notes_import_previews").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM notes_deleted_imports").fetchone()[0] == 0
        assert notes.get_course_catalog(owner, "course", **latest)["questions"][0]["question_text"] == "單題文字"


def test_confirmation_visibility_ownership_csrf_and_replay(app, client, notes_case):
    owner, other, sheets = notes_case
    first, second = _save(client), _save(client)
    unrelated = _save(client, course="another")
    other_import = _save_with_owner(app, other, "other")
    url = _delete_url(first)
    reads = list(sheets.reads)
    with app.app_context():
        room = _make_room(owner, first)
        activities.add_course_catalog(owner, "course", **second)
        conn = db.get_db()
        conn.execute(
            "INSERT INTO course_catalogs VALUES ('another', ?, '1', '舊跨課程關聯', 2)", (first["import_id"],),
        )
        conn.commit()
    listing = client.get("/notes/courses/course").get_data(as_text=True)
    assert listing.count("刪除整份講義") == 1
    review = client.get(url).get_data(as_text=True)
    assert "確認刪除講義「第一分頁」" in review and "2、1" in review and "Google Sheets 原檔會保留" in review
    assert 'href="/notes/courses/course">取消刪除</a>' in review
    assert first["import_id"] in client.get("/notes/courses/course").get_data(as_text=True)

    token = _confirmation(client, url)
    assert app.test_client().get(url).status_code == 302
    assert client.post(url, data={"delete_token": token}).status_code == 400
    assert _finish_delete(client, url, "").status_code == 409
    assert client.get(_delete_url(first, "another")).status_code == 404
    assert client.get(_delete_url(other_import)).status_code == 404
    assert _finish_delete(client, _delete_url(first, "another"), token).status_code == 409
    intruder = app.test_client()
    with intruder.session_transaction() as session:
        session.update(teacher_id=other, csrf_token="notes-fixture")
    assert _finish_delete(intruder, url, token).status_code == 403
    assert len(client.get("/notes/courses/course", headers={"Accept": "application/json"}).json["catalogs"]) == 2

    result = _finish_delete(client, url, token)
    assert result.status_code == 303 and result.location == "/notes/courses/course"
    assert "該講義已移除" in client.get(result.location).get_data(as_text=True)
    assert _finish_delete(client, url, token).status_code == 303
    assert sheets.reads == reads and not sheets.writes
    assert first["import_id"] not in client.get("/activities/teacher/courses/course").get_data(as_text=True)
    assert first["import_id"] not in client.get(f"/activities/teacher/classrooms/{room}").get_data(as_text=True)
    add = client.post("/activities/teacher/courses/course/catalogs", data={"csrf_token": "notes-fixture", **first})
    create = client.post(
        f"/activities/teacher/classrooms/{room}/activities", data={"csrf_token": "notes-fixture", **second},
    )
    assert add.status_code == create.status_code == 409
    with app.app_context():
        assert [v["import_id"] for v in notes.list_available_catalogs(owner)] == [unrelated["import_id"]]
        assert [v["import_id"] for v in notes.list_available_catalogs(other)] == [other_import["import_id"]]
        assert activities.list_course_catalogs(owner, "course") == []
        assert activities.list_course_catalogs(owner, "another") == []
        assert notes.get_catalog(owner, **first)["questions"] and notes.get_course_catalog(owner, "course", **second)
        assert db.get_db().execute("SELECT COUNT(*) FROM course_catalogs").fetchone()[0] == 3
        assert db.get_db().execute("SELECT COUNT(*) FROM activities").fetchone()[0] == 0

    newer = _preview(client)
    assert newer["new_import_after_deletion"]
    new = _post(client, "import/save", preview_id=newer["preview_id"]).json["saved_version"]
    assert new["import_id"] != first["import_id"] and new["import_version"] == "1"
    assert _save(client) == {**new, "import_version": "2"}
    assert _finish_delete(client, url, token).status_code == 303
    with app.app_context():
        assert len(notes.list_course_catalogs(owner, "course")) == 2
        assert db.get_db().execute("SELECT COUNT(*) FROM notes_deleted_imports").fetchone()[0] == 1


def _save_with_owner(app, owner, course):
    browser = app.test_client()
    with browser.session_transaction() as session:
        session.update(teacher_id=owner, csrf_token="notes-fixture")
    return _save(browser, course=course)


def test_delete_during_sheets_read_or_after_preview_never_revives_source(app, client, notes_case, monkeypatch):
    owner, _, sheets = notes_case
    first = _save(client)
    pending = _preview(client)
    deleted_during_read = sheets.read

    def read_after_delete(sheet_id, gid):
        # Use a second SQLite connection while the preview waits on the Sheets API.
        with app.app_context():
            notes_store.delete_import(owner, "course", first["import_id"], [1])
        return deleted_during_read(sheet_id, gid)

    monkeypatch.setattr(sheets, "read", read_after_delete)
    response = _post(client, "import/preview", source="sheet-id")
    assert response.status_code == 409 and response.json["error"]["code"] == "NOTES_IMPORT_PREVIEW_STALE"
    response = _post(client, "import/save", preview_id=pending["preview_id"])
    assert response.status_code == 409 and response.json["error"]["code"] == "NOTES_IMPORT_PREVIEW_STALE"
    with app.app_context():
        assert db.get_db().execute("SELECT COUNT(*) FROM notes_import_previews").fetchone()[0] == 2
        assert notes.list_course_catalogs(owner, "course") == []


def test_picker_and_google_link_use_same_deletion_barrier(case):
    case.connect("sheets")
    picker = case.connect("picker")
    ticket = case.post("import/picker/token", flow_id=picker).json["ticket"]
    assert case.post("import/picker/select", flow_id=picker, file_id="sheet-id", ticket=ticket).status_code == 200
    created = case.post("import/preview", flow_id=picker, sheet_id=0).json["import_review"]
    first = case.post("import/save", preview_id=created["preview_id"]).json["saved_version"]
    pending_flow = case.post("import/preview", source="sheet-id").json["flow_id"]
    pending = case.post("import/preview", flow_id=pending_flow, sheet_id=0).json["import_review"]
    url = _delete_url(first)
    token = _confirmation(case.client, url, base_url="http://127.0.0.1:5000")
    assert case.post(f"imports/{first['import_id']}/delete", delete_token=token).status_code == 200
    stale = case.post("import/save", preview_id=pending["preview_id"])
    assert stale.status_code == 409 and stale.json["error"]["code"] == "NOTES_IMPORT_PREVIEW_STALE"
    new_flow = case.post("import/preview", source="sheet-id").json["flow_id"]
    replacement = case.post("import/preview", flow_id=new_flow, sheet_id=0).json["import_review"]
    assert replacement["new_import_after_deletion"]
    saved = case.post("import/save", preview_id=replacement["preview_id"]).json["saved_version"]
    assert saved["import_id"] != first["import_id"] and saved["import_version"] == "1"
    assert not case.sheets.writes


def _competing_writes(app, first, second, first_sql):
    first_started = Event()
    second_begun = Event()

    def run(action, *, leads):
        with app.app_context():
            def gate(statement):
                if leads and first_sql in statement:
                    first_started.set()
                    second_begun.wait(4)
                elif not leads and statement == "BEGIN IMMEDIATE":
                    second_begun.set()

            if not leads:
                assert first_started.wait(4)
            db.get_db().set_trace_callback(gate)
            try:
                return action()
            except AppError as error:
                return error.code

    with ThreadPoolExecutor(max_workers=2) as pool:
        leading = pool.submit(run, first, leads=True)
        queued = pool.submit(run, second, leads=False)
        return leading.result(timeout=8), queued.result(timeout=8)


@pytest.mark.parametrize("deletion_first", [False, True])
def test_delete_and_create_serialize_without_partial_activity(app, client, notes_case, deletion_first):
    owner, _, _ = notes_case
    version = _save(client)
    with app.app_context():
        room = _make_room(owner, version)

    def delete():
        notes_store.delete_import(owner, "course", version["import_id"], [1])

    def create():
        return activities.create_activity(owner, room, **version)

    if deletion_first:
        deleted, created = _competing_writes(app, delete, create, "INSERT INTO notes_deleted_imports")
    else:
        created, deleted = _competing_writes(app, create, delete, "INSERT INTO activities")
    assert deleted is None
    with app.app_context():
        conn = db.get_db()
        rows = conn.execute("SELECT id, import_id, import_version FROM activities").fetchall()
        questions = conn.execute("SELECT COUNT(*) FROM activity_questions").fetchone()[0]
        if deletion_first:
            assert created == "CATALOG_DELETED" and not rows and questions == 0
        else:
            assert [tuple(row) for row in rows] == [(created, version["import_id"], "1")] and questions == 2


@pytest.mark.parametrize("deletion_first", [False, True])
def test_delete_and_save_serialize_with_explicit_confirmation(app, client, notes_case, deletion_first):
    owner, _, _ = notes_case
    version = _save(client)
    preview = _preview(client)
    url = _delete_url(version)
    confirmation = _confirmation(client, url)

    def delete():
        notes_store.delete_import(owner, "course", version["import_id"], [1])

    def save():
        return notes_store.save_import(owner, "course", preview["preview_id"])

    if deletion_first:
        deleted, saved = _competing_writes(app, delete, save, "INSERT INTO notes_deleted_imports")
        assert deleted is None and saved == "NOTES_IMPORT_PREVIEW_STALE"
    else:
        saved, deleted = _competing_writes(app, save, delete, "INSERT INTO notes_versions")
        assert saved == (version["import_id"], "2") and deleted == "NOTES_DELETE_CONFIRMATION_STALE"
        assert _finish_delete(client, url, confirmation).status_code == 409
        assert _finish_delete(client, url, _confirmation(client, url)).status_code == 303
    assert client.get("/notes/courses/course", headers={"Accept": "application/json"}).json["catalogs"] == []


@pytest.mark.parametrize("delete_during", ["preparing", "active", "published_discussion"])
def test_existing_activity_results_csv_and_discussion_survive_deletion(app, client, notes_case, delete_during):
    owner, other, sheets = notes_case
    version = _save(client)
    sheets.grid.cells[2, 1] = _cell("新版題目")
    updated = _save(client)
    with app.app_context():
        room = _make_room(owner, version)
        event_id = activities.create_activity(owner, room, **version)
        alpha, alpha_team = _team_client(app, room, "甲")
        beta, beta_team = _team_client(app, room, "乙")
    url = _delete_url(version)
    token = _confirmation(client, url)
    if delete_during == "preparing":
        assert _finish_delete(client, url, token).status_code == 303
    question_url = f"/quiz/api/activity/{event_id}/content"
    question = alpha.get(question_url).json["questions"][1]
    assert "題組第一小題文字" in question["question_text"] and "新版題目" not in question["question_text"]
    assert [item["label"] for item in question["items"]] == ["（1）", "(2)"]
    with app.app_context():
        activities.start_activity(owner, room, event_id)
        answer_alpha = {"q-3-item-1": "甲一", "q-3-item-2": "甲二"}
        answer_beta = {"q-3-item-1": "乙一", "q-3-item-2": "乙二"}
        quiz.submit_answer(room, event_id, alpha_team, "q-3", "a1", answer_alpha)
    if delete_during == "active":
        assert _finish_delete(client, url, token).status_code == 303
    with app.app_context():
        quiz.submit_answer(room, event_id, beta_team, "q-3", "b1", answer_beta)
        activities.end_activity(owner, room, event_id)
        results = quiz.get_activity_results(owner, event_id)
        assert results["import_version"] == version["import_version"]
        assert results["questions"][1]["winner_id"] == alpha_team
        with pytest.raises(AppError, match="無權存取"):
            quiz.get_activity_results(other, event_id)
        candidates = discussion.candidates(owner, room, event_id)
        group = next(question for question in candidates["questions"] if question["question_id"] == "q-3")
        submissions = [candidate["submission_pk"] for candidate in group["candidates"]]
        assert len(submissions) == 2
        preview = discussion.preview(owner, room, event_id, "q-3", submissions)
        assert "題組第一小題文字" in preview["content"]["question_text"]
        payload = {"activity_id": event_id, "question_id": "q-3", "submissions": submissions, "expected_version": 0}
        published = discussion.publish(owner, room, payload)
        assert [item["label"] for item in published["content"]["items"]] == ["（1）", "(2)"]
        assert _finish_delete(client, url, token).status_code == 303
        with pytest.raises(AppError) as rejected:
            activities.create_activity(owner, room, **updated)
        assert rejected.value.code == "CATALOG_DELETED"
        assert discussion_store.effective_wall(db.get_db(), room)[1] == published["content"]
    assert beta.get("/quiz/api/student/state").json["results_paused"] is True
    download = client.get(f"/quiz/api/results/{event_id}/csv").get_data(as_text=True)
    assert "甲一" in download and "乙一" in download
    with app.app_context():
        discussion.close(owner, room, {"expected_version": published["version"]})
        discussion.publish(owner, room, {**payload, "expected_version": published["version"] + 1})
    replacement = _save(client)
    with app.app_context():
        activities.add_course_catalog(owner, "course", **replacement)
        activities.create_activity(owner, room, **replacement)
        assert discussion_store.effective_wall(db.get_db(), room)[1] is None


@pytest.mark.parametrize("preview_before_deletion", [True, False])
def test_classroom_writeback_and_safe_retry_survive_soft_deletion(app, client, notes_case, preview_before_deletion):
    owner, _, sheets = notes_case
    sheets.grid.cells[1, 3] = _cell("保留無勝組原答案")
    version = _save(client)
    app.config["NOTES_ENDED_SNAPSHOT"] = quiz.get_ended_snapshot
    with app.app_context():
        room = _make_room(owner, version)
        event_id = activities.create_activity(owner, room, **version)
        _, team = _team_client(app, room, "甲")
        activities.start_activity(owner, room, event_id)
        quiz.submit_answer(room, event_id, team, "q-3", "test", {"q-3-item-1": "甲一", "q-3-item-2": "甲二"})
        activities.end_activity(owner, room, event_id)

    def direct_preview():
        page = client.get(f"/activities/teacher/classrooms/{room}").get_data(as_text=True)
        action = re.search(r'class="writeback-preview-form" method="post" action="([^"]+)"', page)[1]
        result = client.post(action, json={"activity_id": event_id}, headers={"X-CSRF-Token": "notes-fixture"})
        assert result.status_code == 200
        assert result.json["writeback_review"]["skipped_count"] == 1
        return result.json["writeback_review"]["preview_id"]

    preview_id = direct_preview() if preview_before_deletion else None
    url = _delete_url(version)
    assert _finish_delete(client, url, _confirmation(client, url)).status_code == 303
    if preview_id is None:
        preview_id = direct_preview()
    else:
        sheets.grid.cells[2, 4] = _cell("預覽後修改")
        changed = _post(client, "writeback/confirm", activity_id=event_id, preview_id=preview_id)
        assert changed.status_code == 409 and changed.json["error"]["code"] == "SOURCE_PREVIEW_STALE"
        assert changed.json["writeback_review"]["status"] == "source_changed" and not sheets.writes
        preview_id = changed.json["writeback_review"]["preview_id"]
    sheets.mode = "partial"
    interrupted = _post(client, "writeback/confirm", activity_id=event_id, preview_id=preview_id)
    assert interrupted.json["writeback_review"]["status"] == "unverified"
    sheets.mode = "normal"
    resumed = _post(client, "writeback/confirm", activity_id=event_id, preview_id=preview_id)
    assert resumed.json["writeback_review"]["status"] == "verified"
    assert len(sheets.writes) == 2 and len(sheets.writes[1]) == 1
    assert sheets.grid.cells[2, 3] == _cell("（1）")
    assert sheets.grid.cells[3, 3] == _cell("(2)")
    assert sheets.grid.cells[2, 4] == _cell("甲一") and sheets.grid.cells[3, 4] == _cell("甲二")
    assert sheets.grid.cells[1, 3] == _cell("保留無勝組原答案")
