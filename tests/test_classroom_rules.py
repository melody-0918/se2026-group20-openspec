"""D13/D22 classroom rules: join codes, single unfinished activity, history and closed page."""

import csv
import re
import threading
import uuid
from io import StringIO

import pytest

from guided_notes import activities, quiz
from guided_notes.db import get_db
from guided_notes.errors import AppError
from test_activities import insert_legacy_preparing_activity, setup_catalog, teacher
from test_notes import _post, _save, notes_case  # noqa: F401  (fixture re-export)

CODE_PATTERN = re.compile(r"[A-Z]{2}[0-9]{3}")


def _login(client, owner):
    with client.session_transaction() as session:
        session.update(teacher_id=owner, csrf_token="rules-csrf")


def _team_id(token):
    import hashlib
    return get_db().execute(
        "SELECT team_id FROM student_proofs WHERE token_hash=?", (hashlib.sha256(token.encode()).hexdigest(),)
    ).fetchone()[0]


def _fixed_code(monkeypatch, code):
    letters, digits = iter(code[:2] * 1000), int(code[2:])
    monkeypatch.setattr(activities.secrets, "choice", lambda _alphabet: next(letters))
    monkeypatch.setattr(activities.secrets, "randbelow", lambda _limit: digits)


# 1.1 Join codes

def test_new_codes_use_two_letters_three_digits_and_join_input_is_normalized(app):
    owner = teacher(app, "teacher")
    course, room, code = setup_catalog(app, owner)
    with app.app_context():
        assert CODE_PATTERN.fullmatch(code)
        codes = {code} | {
            get_db().execute("SELECT join_code FROM classrooms WHERE id=?",
                             (activities.create_classroom(owner, course, f"課堂{i}"),)).fetchone()[0]
            for i in range(10)
        }
        assert len(codes) == 11 and all(CODE_PATTERN.fullmatch(c) for c in codes)
        _, joined = activities.join_classroom(f"  {code.lower()}  ", "Alpha")
        assert joined == room


def test_legacy_six_character_open_code_still_joins(app):
    owner = teacher(app, "teacher")
    _, room, _ = setup_catalog(app, owner)
    with app.app_context():
        get_db().execute("UPDATE classrooms SET join_code='ABC234' WHERE id=?", (room,))
        get_db().commit()
        _, joined = activities.join_classroom(" abc234 ", "Alpha")
        assert joined == room


def test_closed_code_is_reused_and_old_proof_and_presence_stay_with_old_classroom(app, monkeypatch):
    owner = teacher(app, "teacher")
    course, old_room, code = setup_catalog(app, owner)
    with app.app_context():
        old_token, _ = activities.join_classroom(code, "Alpha")
        old_team = _team_id(old_token)
        activities.close_classroom(owner, old_room)
        _fixed_code(monkeypatch, code)
        new_room = activities.create_classroom(owner, course, "新課堂")
        assert get_db().execute("SELECT join_code FROM classrooms WHERE id=?", (new_room,)).fetchone()[0] == code
        new_token, joined = activities.join_classroom(code, "Alpha")
        assert joined == new_room and _team_id(new_token) != old_team
        assert activities.student_state(old_token) == {"classroom_ended": True, "state_version": activities.student_state(old_token)["state_version"]}
        assert activities.student_state(new_token)["classroom_id"] == new_room
        proof = get_db().execute("SELECT classroom_id, team_id FROM student_proofs WHERE team_id=?", (old_team,)).fetchone()
        assert (proof["classroom_id"], proof["team_id"]) == (old_room, old_team)

    old_client = app.test_client()
    with old_client.session_transaction() as session:
        session["csrf_token"] = "rules-csrf"
    old_client.set_cookie(activities.PROOF_COOKIE, old_token)
    for room in (new_room, old_room):
        response = old_client.post(f"/activities/api/classrooms/{room}/presence/heartbeat",
                                   data={"csrf_token": "rules-csrf", "page_id": str(uuid.uuid4())})
        assert response.status_code in (404, 409)
    with app.app_context():
        assert [team["online_count"] for team in activities.classroom_presence_counts(new_room)] == [0]
        assert all(team["online_count"] == 0 for team in activities.classroom_presence_counts(old_room))


def test_open_code_is_never_reassigned_and_exhaustion_is_reported(app, monkeypatch):
    owner = teacher(app, "teacher")
    course, _, code = setup_catalog(app, owner)
    _fixed_code(monkeypatch, code)
    with app.app_context(), pytest.raises(AppError) as err:
        activities.create_classroom(owner, course, "撞碼課堂")
    assert err.value.code == "JOIN_CODE_UNAVAILABLE"


def test_join_page_input_pattern_accepts_new_and_legacy_codes(client):
    import html

    page = client.get("/activities/join").get_data(as_text=True)
    field = re.search(r'<input name="join_code"[^>]*>', page).group(0)
    pattern = html.unescape(re.search(r'pattern="([^"]*)"', field).group(1))
    assert int(re.search(r'maxlength="(\d+)"', field).group(1)) >= 20
    for accepted in ("AB123", "ab123", "  AB123 ", "ABCD23"):
        assert re.fullmatch(pattern, accepted), accepted
    for rejected in ("AB12", "A1234", "AB1234"):
        assert not re.fullmatch(pattern, rejected), rejected


# 1.2 Single unfinished activity

def test_create_is_rejected_while_preparing_or_active_and_preparing_can_end(app):
    owner = teacher(app, "teacher")
    _, room, _ = setup_catalog(app, owner)
    with app.app_context():
        first = activities.create_activity(owner, room, "demo-guided-notes", "1", "A")
        for _ in range(2):
            with pytest.raises(AppError) as err:
                activities.create_activity(owner, room, "demo-guided-notes", "1", "B")
            assert (err.value.code, err.value.message, err.value.status_code) == (
                "ACTIVITY_ALREADY_ACTIVE", "請先結束目前的活動。", 409)
            if get_db().execute("SELECT status FROM activities WHERE id=?", (first,)).fetchone()[0] == "preparing":
                activities.start_activity(owner, room, first)
        activities.end_activity(owner, room, first)
        second = activities.create_activity(owner, room, "demo-guided-notes", "1", "B")
        activities.end_activity(owner, room, second)
        row = get_db().execute("SELECT status, ended_seq, ended_at FROM activities WHERE id=?", (second,)).fetchone()
        assert row["status"] == "ended" and row["ended_seq"] is not None and row["ended_at"] is not None
        third = activities.create_activity(owner, room, "demo-guided-notes", "1", "C")
        assert get_db().execute("SELECT status FROM activities WHERE id=?", (third,)).fetchone()[0] == "preparing"
        assert get_db().execute("SELECT COUNT(*) FROM activities WHERE classroom_id=?", (room,)).fetchone()[0] == 3


def test_ending_an_ended_activity_reports_new_message(app):
    owner = teacher(app, "teacher")
    _, room, _ = setup_catalog(app, owner)
    with app.app_context():
        activity = activities.create_activity(owner, room, "demo-guided-notes", "1")
        activities.end_activity(owner, room, activity)
        with pytest.raises(AppError) as err:
            activities.end_activity(owner, room, activity)
        assert (err.value.code, err.value.message) == ("ACTIVITY_NOT_ACTIVE", "只有準備中或搶答中的活動可以結束。")
        with pytest.raises(AppError) as err:
            activities.start_activity(owner, room, activity)
        assert err.value.code == "ACTIVITY_NOT_PREPARING"


def test_concurrent_creates_allow_only_one_activity(app):
    owner = teacher(app, "teacher")
    _, room, _ = setup_catalog(app, owner)
    barrier = threading.Barrier(2)
    results = []

    def create(title):
        with app.app_context():
            barrier.wait(timeout=3)
            try:
                activities.create_activity(owner, room, "demo-guided-notes", "1", title)
                results.append("ok")
            except AppError as error:
                results.append(error.code)

    threads = [threading.Thread(target=create, args=(title,)) for title in ("one", "two")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=8)
    assert sorted(results) == ["ACTIVITY_ALREADY_ACTIVE", "ok"]
    with app.app_context():
        assert get_db().execute("SELECT COUNT(*) FROM activities WHERE classroom_id=?", (room,)).fetchone()[0] == 1


def test_legacy_multiple_preparing_activities_are_kept_and_ended_one_by_one(app):
    owner = teacher(app, "teacher")
    _, room, _ = setup_catalog(app, owner)
    with app.app_context():
        first = activities.create_activity(owner, room, "demo-guided-notes", "1", "A")
        legacy = insert_legacy_preparing_activity(room, "legacy")
        for activity in (first, legacy):
            with pytest.raises(AppError) as err:
                activities.create_activity(owner, room, "demo-guided-notes", "1", "new")
            assert err.value.code == "ACTIVITY_ALREADY_ACTIVE"
            activities.end_activity(owner, room, activity)
        statuses = [r[0] for r in get_db().execute(
            "SELECT status FROM activities WHERE classroom_id=? ORDER BY rowid", (room,))]
        assert statuses == ["ended", "ended"]
        activities.create_activity(owner, room, "demo-guided-notes", "1", "new")


def test_close_ends_preparing_and_active_activities(app):
    owner = teacher(app, "teacher")
    _, room, _ = setup_catalog(app, owner)
    with app.app_context():
        active = activities.create_activity(owner, room, "demo-guided-notes", "1", "active")
        activities.start_activity(owner, room, active)
        legacy = insert_legacy_preparing_activity(room, "legacy preparing")
        activities.close_classroom(owner, room)
        rows = get_db().execute("SELECT status, ended_seq FROM activities WHERE id IN (?, ?)", (active, legacy)).fetchall()
        assert all(row["status"] == "ended" and row["ended_seq"] is not None for row in rows)


# 1.3 Teacher page

def test_teacher_page_allows_ending_preparing_and_disables_create_form(app, client):
    owner = teacher(app, "teacher")
    _, room, _ = setup_catalog(app, owner)
    _login(client, owner)
    url = f"/activities/teacher/classrooms/{room}"
    page = client.get(url).get_data(as_text=True)
    assert "請先結束目前的活動" not in page
    assert '<fieldset id="create-activity-fields" >' in page

    with app.app_context():
        activity = activities.create_activity(owner, room, "demo-guided-notes", "1", "A")
    page = client.get(url).get_data(as_text=True)
    assert '<p id="create-activity-hint" role="status">請先結束目前的活動</p>' in page
    assert '<fieldset id="create-activity-fields" disabled>' in page
    end_form = re.search(rf'action="/activities/teacher/classrooms/{room}/activities/{activity}/end".*?</form>', page).group(0)
    assert "disabled" not in end_form

    response = client.post(f"{url}/activities/{activity}/end", data={"csrf_token": "rules-csrf"})
    assert response.status_code == 302
    page = client.get(url).get_data(as_text=True)
    assert "請先結束目前的活動" not in page and '<fieldset id="create-activity-fields" >' in page
    end_form = re.search(rf'action="/activities/teacher/classrooms/{room}/activities/{activity}/end".*?</form>', page).group(0)
    assert "disabled" in end_form

    again = client.post(f"{url}/activities/{activity}/end", data={"csrf_token": "rules-csrf"})
    text = again.get_data(as_text=True)
    assert again.status_code == 409 and again.content_type.startswith("text/html")
    assert "ACTIVITY_NOT_ACTIVE" in text and "只有準備中或搶答中的活動可以結束" in text
    assert "返回課堂控制頁" in text and f'href="{url}"' in text


# 2.1 Current activity selection

def test_current_activity_is_unique_unfinished_then_latest_ended(app):
    owner = teacher(app, "teacher")
    _, room, code = setup_catalog(app, owner)
    with app.app_context():
        token, _ = activities.join_classroom(code, "Alpha")
        assert activities.student_state(token)["activity"] is None
        first = activities.create_activity(owner, room, "demo-guided-notes", "1", "A")
        activities.end_activity(owner, room, first)
        assert activities.student_state(token)["activity"]["id"] == first
        second = activities.create_activity(owner, room, "demo-guided-notes", "1", "B")
        assert activities.student_state(token)["activity"] == {
            "id": second, "name": "B", "phase": "preparing",
            "question_numbers": activities.student_state(token)["activity"]["question_numbers"]}
        activities.end_activity(owner, room, second)
        state = activities.student_state(token)["activity"]
        assert (state["id"], state["phase"]) == (second, "ended")


# 2.2 Student history

def _history_setup(app):
    owner = teacher(app, "teacher")
    _, room, code = setup_catalog(app, owner)
    with app.app_context():
        alpha, _ = activities.join_classroom(code, "Alpha")
        beta, _ = activities.join_classroom(code, "Beta")
        answers = {"demo-q-01-item-1": "one", "demo-q-01-item-2": "two"}
        first = activities.create_activity(owner, room, "demo-guided-notes", "1", "第一場")
        activities.start_activity(owner, room, first)
        quiz.submit_answer(room, first, _team_id(beta), "demo-q-01", "beta-1", {k: "乙" + v for k, v in answers.items()})
        quiz.submit_answer(room, first, _team_id(alpha), "demo-q-01", "alpha-1", answers)
        activities.end_activity(owner, room, first)
        second = activities.create_activity(owner, room, "demo-guided-notes", "1", "第二場")
        activities.end_activity(owner, room, second)
        late, _ = activities.join_classroom(code, "Gamma")
    return owner, room, code, first, second, alpha, beta, late


def test_history_lists_ended_activities_except_current_with_d06_fields(app):
    owner, room, _, first, second, alpha, beta, late = _history_setup(app)
    with app.app_context():
        history = quiz.student_history(alpha)
        assert history["classroom_ended"] is False
        assert [a["activity_id"] for a in history["activities"]] == [first]
        question = next(q for q in history["activities"][0]["questions"] if q["question_id"] == "demo-q-01")
        assert question["winner"]["team_name"] == "Beta"
        assert [a["text"] for a in question["winner"]["answers"]] == ["乙one", "乙two"]
        assert question["mine"] == {"answers": [{"item_id": "demo-q-01-item-1", "text": "one"},
                                                {"item_id": "demo-q-01-item-2", "text": "two"}], "rank": 2}
        assert set(question) == {"question_id", "display_number", "winner", "mine"}
        assert set(question["winner"]) == {"team_name", "answers"}

        third = activities.create_activity(owner, room, "demo-guided-notes", "1", "第三場")
        late_history = quiz.student_history(late)
        assert [a["activity_id"] for a in late_history["activities"]] == [first, second]
        late_question = next(q for q in late_history["activities"][0]["questions"] if q["question_id"] == "demo-q-01")
        assert late_question["winner"]["team_name"] == "Beta" and late_question["mine"] is None
        texts = [a["text"] for act in late_history["activities"] for q in act["questions"]
                 for part in (q["winner"], q["mine"]) if part for a in part["answers"]]
        assert texts == ["乙one", "乙two"] and "Alpha" not in str(late_history)
        assert third not in [a["activity_id"] for a in late_history["activities"]]


def test_history_api_requires_proof_and_short_circuits_when_closed(app):
    owner, room, _, _, _, alpha, _, _ = _history_setup(app)
    anonymous = app.test_client()
    response = anonymous.get("/quiz/api/student/history")
    assert (response.status_code, response.json["error"]["code"]) == (401, "STUDENT_PROOF_INVALID")
    forged = app.test_client()
    forged.set_cookie(activities.PROOF_COOKIE, "forged-proof")
    assert forged.get("/quiz/api/student/history").status_code == 401

    student = app.test_client()
    student.set_cookie(activities.PROOF_COOKIE, alpha)
    response = student.get("/quiz/api/student/history")
    assert response.status_code == 200 and response.json["classroom_id"] == room and response.json["activities"]
    with app.app_context():
        activities.close_classroom(owner, room)
    assert student.get("/quiz/api/student/history").json == {"classroom_ended": True}
    page = student.get("/activities/student").get_data(as_text=True)
    assert "本堂歷史結果" not in page and 'id="history"' not in page


def test_student_page_renders_history_section_below_current_activity(app):
    _, _, _, _, _, alpha, _, _ = _history_setup(app)
    student = app.test_client()
    student.set_cookie(activities.PROOF_COOKIE, alpha)
    page = student.get("/activities/student").get_data(as_text=True)
    assert page.index('id="activity"') < page.index('<section id="history" hidden><h2>本堂歷史結果</h2>')
    assert '"/quiz/api/student/history"' in page and "refreshHistory(appliedVersion)" in page


# 2.3 Closed page

def test_closed_page_offers_join_another_classroom_on_both_paths(app):
    owner = teacher(app, "teacher")
    _, room, code = setup_catalog(app, owner)
    with app.app_context():
        token, _ = activities.join_classroom(code, "Alpha")
    student = app.test_client()
    student.set_cookie(activities.PROOF_COOKIE, token)
    open_page = student.get("/activities/student").get_data(as_text=True)
    assert "function showClassroomEnded()" in open_page and "textContent:'加入其他課堂'" in open_page
    assert "const joinPageUrl=\"/activities/join\"" in open_page
    assert "if(d.classroom_ended||freshActivityState?.classroom_ended){showClassroomEnded();return;}" in open_page
    assert 'id="join-another-classroom"' not in open_page.split("<script>")[0]

    with app.app_context():
        activities.close_classroom(owner, room)
    closed = student.get("/activities/student").get_data(as_text=True)
    assert '<p id="classroom-ended">課堂已結束</p>' in closed
    assert ('<a id="join-another-classroom" class="button-link button-link--secondary" '
            'href="/activities/join">加入其他課堂</a>') in closed
    assert "<script>" not in closed
    assert student.get("/activities/join").status_code == 200
    assert student.get_cookie(activities.PROOF_COOKIE).value == token


# 3.1 Preparing activity ended directly

def test_preparing_end_yields_no_winner_results_csv_and_skipped_writeback(app, client, notes_case):
    teacher_id, _, sheets = notes_case
    version = _save(client)
    app.config["NOTES_ENDED_SNAPSHOT"] = quiz.get_ended_snapshot
    with app.app_context():
        add = activities.add_course_catalog
        add(teacher_id, "course", **version)
        room = activities.create_classroom(teacher_id, "course", "準備中直接結束")
        code = get_db().execute("SELECT join_code FROM classrooms WHERE id=?", (room,)).fetchone()[0]
        token, _ = activities.join_classroom(code, "Alpha")
        activity = activities.create_activity(teacher_id, room, **version)
        activities.end_activity(teacher_id, room, activity)
        results = quiz.get_activity_results(teacher_id, activity)
        assert results["questions"] and all(q["teams"] == [] and q["winner_id"] is None for q in results["questions"])
        snapshot = quiz.get_ended_snapshot(teacher_id, activity)
        assert (snapshot.closed, snapshot.settled) == (True, True)
        assert all(q.winner_id is None and q.answers == () for q in snapshot.questions)
        numbers = [q["display_number"] for q in results["questions"]]

    student = app.test_client()
    student.set_cookie(activities.PROOF_COOKIE, token)
    state = student.get("/quiz/api/student/state").json
    assert state["phase"] == "ended" and all(s["winner"] is None and s["mine"] is None for s in state["submissions"])

    download = client.get(f"/quiz/api/results/{activity}/csv")
    assert download.status_code == 200
    rows = list(csv.reader(StringIO(download.data.decode("utf-8-sig"), newline="")))
    assert rows[1:] == [[number, "", "", "", "", ""] for number in numbers]

    writes_before = list(sheets.writes)
    preview = _post(client, "writeback/preview", activity_id=activity)
    review = preview.json["writeback_review"]
    assert preview.status_code == 200 and review["skipped_count"] == len(snapshot.questions)
    assert review["writable"] is False
    confirm = _post(client, "writeback/confirm", activity_id=activity, preview_id=review["preview_id"])
    assert (confirm.status_code, confirm.json["error"]["code"]) == (409, "WRITEBACK_NOTHING_TO_WRITE")
    assert sheets.writes == writes_before


# align-speckit-confirmed-rules: SpecKit Issue #19 C1-A classroom writeback preview button

def _writeback_preview_forms(page):
    return re.findall(
        r'<form class="writeback-preview-form" method="post" action="([^"]+)"[^>]*>'
        r'<input type="hidden" name="csrf_token" value="([^"]+)">'
        r'<input type="hidden" name="activity_id" value="([^"]+)"><button>預覽回填講義</button></form>',
        page,
    )


def test_writeback_preview_button_only_on_ended_activities_and_keeps_existing_entry(app):
    owner = teacher(app, "teacher")
    course, room, _ = setup_catalog(app, owner)
    with app.app_context():
        ended = activities.create_activity(owner, room, "demo-guided-notes", "1", "已結束活動")
        activities.end_activity(owner, room, ended)
        active = activities.create_activity(owner, room, "demo-guided-notes", "1", "搶答中活動")
        activities.start_activity(owner, room, active)
    client = app.test_client()
    _login(client, owner)
    page = client.get(f"/activities/teacher/classrooms/{room}").get_data(as_text=True)
    assert _writeback_preview_forms(page) == [(f"/notes/courses/{course}/writeback/preview", "rules-csrf", ended)]
    assert active not in [form[2] for form in _writeback_preview_forms(page)]
    assert f"活動識別碼：{ended}" in page and f"活動識別碼：{active}" not in page
    assert f'href="/notes/courses/{course}">回填至此課程的 Guided Notes</a>' in page

    with app.app_context():
        preparing_room = activities.create_classroom(owner, course, "準備中課堂")
        activities.create_activity(owner, preparing_room, "demo-guided-notes", "1")
    preparing = client.get(f"/activities/teacher/classrooms/{preparing_room}").get_data(as_text=True)
    assert _writeback_preview_forms(preparing) == [] and "預覽回填講義" not in preparing


def test_writeback_preview_button_posts_to_notes_preview_and_skips_no_winner(app, client, notes_case):
    teacher_id, _, sheets = notes_case
    version = _save(client)
    app.config["NOTES_ENDED_SNAPSHOT"] = quiz.get_ended_snapshot
    with app.app_context():
        activities.add_course_catalog(teacher_id, "course", **version)
        room = activities.create_classroom(teacher_id, "course", "預覽按鈕課堂")
        code = get_db().execute("SELECT join_code FROM classrooms WHERE id=?", (room,)).fetchone()[0]
        token, _ = activities.join_classroom(code, "Alpha")
        activity = activities.create_activity(teacher_id, room, **version)
        activities.start_activity(teacher_id, room, activity)
        questions = quiz._question_map(quiz._activity(get_db(), activity))
        first = questions[0]
        quiz.submit_answer(room, activity, _team_id(token), first["question_id"], str(uuid.uuid4()),
                           {item["item_id"]: f"答案{index}" for index, item in enumerate(first["items"], 1)})
        activities.end_activity(teacher_id, room, activity)

    page = client.get(f"/activities/teacher/classrooms/{room}").get_data(as_text=True)
    [(action, csrf_value, activity_id)] = _writeback_preview_forms(page)
    assert activity_id == activity
    writes_before = list(sheets.writes)
    response = client.post(action, data={"csrf_token": csrf_value, "activity_id": activity_id})
    text = response.get_data(as_text=True)
    assert response.status_code == 200 and response.mimetype == "text/html"
    assert f'name="activity_id" required value="{activity}"' in text
    assert f'<input type="hidden" name="activity_id" value="{activity}">' in text
    assert f"略過 {len(questions) - 1} 題無勝組題目。" in text
    assert "答案1" in text
    assert sheets.writes == writes_before


# align-speckit-confirmed-rules: SpecKit Issue #18 unknown submission outcome

def test_unknown_submission_student_template_retries_the_original_submission(app):
    owner = teacher(app, "teacher")
    _, _, code = setup_catalog(app, owner)
    with app.app_context():
        token, _ = activities.join_classroom(code, "Alpha")
    student = app.test_client()
    student.set_cookie(activities.PROOF_COOKIE, token)
    page = student.get("/activities/student").get_data(as_text=True)
    assert "const SUBMIT_TIMEOUT_MS=10000;" in page
    assert "const SUBMIT_UNKNOWN_MESSAGE='無法確認是否送出成功，請按『重試』';" in page
    assert "const SUBMIT_ENDED_UNKNOWN_MESSAGE='活動已結束；是否送出以本題結果的『你的答案』為準';" in page
    assert "new AbortController()" in page and "signal:controller.signal" in page
    assert "form.pendingSubmission?'重試':'送出答案'" in page
    # Only a missing pending submission reads the fields and gets a new submission id.
    assert ("if(!form.pendingSubmission){const answers={};for(const input of form.querySelectorAll('input'))"
            "answers[input.name]=input.value;form.pendingSubmission={activityId:loadedActivity,"
            "payload:{question_id:form.dataset.question,submission_id:crypto.randomUUID(),answers}};}") in page
    assert "body:JSON.stringify(pending.payload)" in page
    assert ("if(response.status>=400&&response.status<500&&body&&body.error&&typeof body.error.message==='string')"
            "return {outcome:'rejected',message:body.error.message};") in page
    assert "return {outcome:'unknown'};" in page and "catch(_){return {outcome:'unknown'};}" in page
    assert "settleUnknownSubmissionsOnEnd();" in page


def test_unknown_submission_retry_with_original_id_is_replayed_not_reaccepted(app):
    owner = teacher(app, "teacher")
    _, room, code = setup_catalog(app, owner)
    with app.app_context():
        token, _ = activities.join_classroom(code, "Alpha")
        activity = activities.create_activity(owner, room, "demo-guided-notes", "1")
        activities.start_activity(owner, room, activity)
    student = app.test_client()
    with student.session_transaction() as session:
        session["csrf_token"] = "student-csrf"
    student.set_cookie(activities.PROOF_COOKIE, token)
    url = f"/quiz/api/classrooms/{room}/activities/{activity}/submissions"
    original = {"question_id": "demo-q-02", "submission_id": "original-id", "answers": {"demo-q-02-item-1": "原答案"}}

    def send(payload):
        return student.post(url, json=payload, headers={"X-CSRF-Token": "student-csrf"})

    first = send(original)
    assert first.status_code == 200 and first.json["replayed"] is False
    retry = send(original)
    assert retry.json == {**first.json, "replayed": True}

    newer = send({**original, "submission_id": "newer-id", "answers": {"demo-q-02-item-1": "新內容"}})
    assert newer.status_code == 200 and newer.json["accepted_sequence"] > first.json["accepted_sequence"]
    late_retry = send(original)
    assert late_retry.json == {**first.json, "replayed": True}
    with app.app_context():
        current = get_db().execute(
            """SELECT s.submission_id, a.text FROM quiz_submissions s JOIN quiz_answers a ON a.submission_pk=s.id
               WHERE s.activity_id=? AND s.question_id='demo-q-02' AND s.is_current=1""", (activity,)
        ).fetchall()
        assert [tuple(row) for row in current] == [("newer-id", "新內容")]
        activities.end_activity(owner, room, activity)
    after_end = send(original)
    assert after_end.status_code == 200 and after_end.json == {**first.json, "replayed": True}

    reused = send({**original, "answers": {"demo-q-02-item-1": "編輯中的文字"}})
    assert reused.status_code == 409 and reused.json["error"]["code"] == "SUBMISSION_ID_REUSED"


# align-speckit-confirmed-rules: SpecKit Issue #17 (minimal) one team per browser per open classroom

def _student_join(client, code, team_name):
    with client.session_transaction() as session:
        session["csrf_token"] = "join-csrf"
    return client.post("/activities/join", data={"csrf_token": "join-csrf", "join_code": code, "team_name": team_name})


def _join_counts(room):
    db = get_db()
    return (
        db.execute("SELECT COUNT(*) FROM teams WHERE classroom_id=?", (room,)).fetchone()[0],
        db.execute("SELECT COUNT(*) FROM student_proofs WHERE classroom_id=?", (room,)).fetchone()[0],
        db.execute("SELECT state_version FROM classrooms WHERE id=?", (room,)).fetchone()[0],
    )


def test_same_browser_other_team_in_same_classroom_is_rejected(app):
    owner = teacher(app, "teacher")
    _, room, code = setup_catalog(app, owner)
    browser = app.test_client()
    assert _student_join(browser, code, "甲組").status_code == 302
    proof = browser.get_cookie(activities.PROOF_COOKIE).value
    with app.app_context():
        before = _join_counts(room)

    rejected = _student_join(browser, code.lower(), "乙組")
    text = rejected.get_data(as_text=True)
    assert rejected.status_code == 409 and rejected.mimetype == "text/html"
    assert "TEAM_ALREADY_JOINED" in text and "此瀏覽器已加入本課堂的「甲組」，不能改加入其他組別。" in text
    assert 'href="/activities/student"' in text and "返回學生頁" in text and "返回學生加入頁" not in text
    assert "Set-Cookie" not in rejected.headers
    assert browser.get_cookie(activities.PROOF_COOKIE).value == proof
    with app.app_context():
        assert _join_counts(room) == before
        assert get_db().execute("SELECT COUNT(*) FROM teams WHERE name_key=?", ("乙組",)).fetchone()[0] == 0
    assert browser.get("/activities/api/student/state").json["team_name"] == "甲組"


def test_same_browser_same_team_in_same_classroom_resumes_without_new_proof(app):
    owner = teacher(app, "teacher")
    _, room, code = setup_catalog(app, owner)
    browser = app.test_client()
    assert _student_join(browser, code, "Team Alpha").status_code == 302
    proof = browser.get_cookie(activities.PROOF_COOKIE).value
    with app.app_context():
        before = _join_counts(room)

    resumed = _student_join(browser, f" {code.lower()} ", "  team   ALPHA ")
    assert resumed.status_code == 302 and resumed.headers["Location"].endswith("/activities/student")
    assert "Set-Cookie" not in resumed.headers
    assert browser.get_cookie(activities.PROOF_COOKIE).value == proof
    with app.app_context():
        assert _join_counts(room) == before
    assert browser.get("/activities/api/student/state").json["team_name"] == "Team Alpha"


def test_same_browser_rule_ignores_invalid_or_other_classroom_proofs(app, monkeypatch):
    owner = teacher(app, "teacher")
    course, room, code = setup_catalog(app, owner)
    forged = app.test_client()
    forged.set_cookie(activities.PROOF_COOKIE, "forged-proof")
    joined = _student_join(forged, code, "甲組")
    assert joined.status_code == 302 and "Set-Cookie" in joined.headers
    assert forged.get_cookie(activities.PROOF_COOKIE).value != "forged-proof"
    assert forged.get("/activities/api/student/state").json["team_name"] == "甲組"

    with app.app_context():
        other_room = activities.create_classroom(owner, course, "另一間課堂")
        other_code = get_db().execute("SELECT join_code FROM classrooms WHERE id=?", (other_room,)).fetchone()[0]
    other = _student_join(forged, other_code, "乙組")
    assert other.status_code == 302 and "Set-Cookie" in other.headers
    assert forged.get("/activities/api/student/state").json["classroom_id"] == other_room

    browser = app.test_client()
    assert _student_join(browser, code, "甲組").status_code == 302
    old_proof = browser.get_cookie(activities.PROOF_COOKIE).value
    with app.app_context():
        activities.close_classroom(owner, room)
        _fixed_code(monkeypatch, code)
        new_room = activities.create_classroom(owner, course, "重用加入碼的新課堂")
    reused = _student_join(browser, code, "乙組")
    assert reused.status_code == 302 and "Set-Cookie" in reused.headers
    assert browser.get_cookie(activities.PROOF_COOKIE).value != old_proof
    state = browser.get("/activities/api/student/state").json
    assert (state["classroom_id"], state["team_name"]) == (new_room, "乙組")
