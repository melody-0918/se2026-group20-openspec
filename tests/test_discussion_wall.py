"""add-anonymous-discussion-wall: teacher-controlled anonymous discussion wall (SpecKit 016)."""

import hashlib
import json
import threading

import pytest

from guided_notes import activities, discussion, discussion_store, quiz
from guided_notes.db import get_db, init_db
from guided_notes.errors import AppError
from test_activities import insert_legacy_preparing_activity, setup_catalog, teacher
from test_notes import _save, notes_case  # noqa: F401  (fixture re-export)

CSRF = "wall-csrf"
Q1 = {"demo-q-01-item-1": "乙一", "demo-q-01-item-2": "乙二"}
FORBIDDEN_KEYS = {"team_id", "team_name", "rank", "is_winner", "accepted_sequence", "submission_id",
                  "submission_pk", "winner", "mine", "item_id"}


def _team(token):
    return get_db().execute(
        "SELECT team_id FROM student_proofs WHERE token_hash=?", (hashlib.sha256(token.encode()).hexdigest(),)
    ).fetchone()[0]


def _ended_setup(app, username="owner"):
    """Two teams; Beta wins demo-q-01, Alpha resubmits it (non-winner), demo-q-03 has no answers."""
    owner = teacher(app, username)
    course, room, code = setup_catalog(app, owner)
    with app.app_context():
        alpha, _ = activities.join_classroom(code, "甲組")
        beta, _ = activities.join_classroom(code, "乙組")
        act = activities.create_activity(owner, room, "demo-guided-notes", "1", "第一場")
        activities.start_activity(owner, room, act)
        team_a, team_b = _team(alpha), _team(beta)
        quiz.submit_answer(room, act, team_b, "demo-q-01", "b1", Q1)
        quiz.submit_answer(room, act, team_a, "demo-q-01", "a1",
                           {"demo-q-01-item-1": "甲舊一", "demo-q-01-item-2": "甲舊二"})
        quiz.submit_answer(room, act, team_a, "demo-q-01", "a2",
                           {"demo-q-01-item-1": "甲一\n第二行", "demo-q-01-item-2": "<b>甲二</b>"})
        quiz.submit_answer(room, act, team_a, "demo-q-02", "a3", {"demo-q-02-item-1": "甲單"})
        activities.end_activity(owner, room, act)
    return {"owner": owner, "course": course, "room": room, "code": code, "act": act,
            "alpha": alpha, "beta": beta, "team_a": team_a, "team_b": team_b}


def _pks(case, question_id="demo-q-01"):
    rows = get_db().execute(
        """SELECT s.id, t.name FROM quiz_submissions s JOIN teams t ON t.id=s.team_id
           WHERE s.activity_id=? AND s.question_id=? AND s.is_current=1""", (case["act"], question_id)
    ).fetchall()
    return {row["name"]: row["id"] for row in rows}


def _publish(case, pks, question_id="demo-q-01", expected=None):
    if expected is None:
        expected = discussion_store.current_version(get_db(), case["room"])
    return discussion.publish(case["owner"], case["room"], {
        "activity_id": case["act"], "question_id": question_id, "submissions": pks, "expected_version": expected})


def _error(call, *args):
    with pytest.raises(AppError) as error:
        call(*args)
    return error.value


def _teacher_client(app, owner):
    client = app.test_client()
    with client.session_transaction() as session:
        session.update(teacher_id=owner, csrf_token=CSRF)
    return client


def _student_client(app, token):
    client = app.test_client()
    client.set_cookie(activities.PROOF_COOKIE, token)
    return client


def _wall_row(room):
    return get_db().execute("SELECT * FROM classroom_discussions WHERE classroom_id=?", (room,)).fetchone()


def _keys(value):
    if isinstance(value, dict):
        return set(value) | set().union(*(_keys(v) for v in value.values()))
    if isinstance(value, list):
        return set().union(*(_keys(v) for v in value)) if value else set()
    return set()


# 1. Tables and low-level store

def test_store_tables_exist_on_fresh_and_existing_database(app):
    owner = teacher(app, "owner")
    _, room, _ = setup_catalog(app, owner)
    with app.app_context():
        db = get_db()
        names = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert {"classroom_discussions", "classroom_discussion_cards"} <= names
        db.execute("DROP TABLE classroom_discussion_cards")
        db.execute("DROP TABLE classroom_discussions")
        db.commit()
    with app.app_context():
        init_db()
        db = get_db()
        names = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert {"classroom_discussions", "classroom_discussion_cards"} <= names
        assert db.execute("SELECT COUNT(*) FROM classrooms WHERE id=?", (room,)).fetchone()[0] == 1


def test_store_close_requires_transaction_and_effective_wall_guards(app):
    case = _ended_setup(app)
    with app.app_context():
        db = get_db()
        assert discussion_store.effective_wall(db, case["room"]) == (0, None)
        published = _publish(case, list(_pks(case).values()))
        with pytest.raises(RuntimeError):
            discussion_store.close_in_transaction(db, case["room"])
        assert discussion_store.effective_wall(db, case["room"]) == (1, published["content"])
        legacy = insert_legacy_preparing_activity(case["room"], "舊資料")
        assert discussion_store.effective_wall(db, case["room"]) == (1, None)
        db.execute("DELETE FROM activity_questions WHERE activity_id=?", (legacy,))
        db.execute("DELETE FROM activities WHERE id=?", (legacy,))
        db.commit()
        assert discussion_store.effective_wall(db, case["room"])[1] == published["content"]


# 2. Automatic close on classroom flow

def test_auto_close_on_create_activity_and_wall_does_not_return(app):
    case = _ended_setup(app)
    with app.app_context():
        _publish(case, list(_pks(case).values()))
        state_before = get_db().execute("SELECT state_version FROM classrooms WHERE id=?", (case["room"],)).fetchone()[0]
        new = activities.create_activity(case["owner"], case["room"], "demo-guided-notes", "1", "第二場")
        row = _wall_row(case["room"])
        assert (row["status"], row["version"], row["payload_json"]) == ("closed", 2, None)
        assert get_db().execute("SELECT COUNT(*) FROM classroom_discussion_cards").fetchone()[0] == 0
        assert get_db().execute("SELECT state_version FROM classrooms WHERE id=?",
                                (case["room"],)).fetchone()[0] == state_before + 1
        activities.end_activity(case["owner"], case["room"], new)
        assert discussion_store.effective_wall(get_db(), case["room"]) == (2, None)
    state = _student_client(app, case["alpha"]).get("/quiz/api/student/state").json
    assert state["discussion"] == {"version": 2, "open": False, "content": None} and not state["results_paused"]


def test_auto_close_on_start_activity(app):
    case = _ended_setup(app)
    with app.app_context():
        _publish(case, list(_pks(case).values()))
        legacy = insert_legacy_preparing_activity(case["room"], "舊資料準備中")
        assert _wall_row(case["room"])["status"] == "open"
        activities.start_activity(case["owner"], case["room"], legacy)
        assert (_wall_row(case["room"])["status"], _wall_row(case["room"])["version"]) == ("closed", 2)


def test_auto_close_on_close_classroom_leaves_only_classroom_ended(app):
    case = _ended_setup(app)
    with app.app_context():
        _publish(case, list(_pks(case).values()))
        activities.close_classroom(case["owner"], case["room"])
        assert _wall_row(case["room"])["status"] == "closed"
    student = _student_client(app, case["alpha"])
    assert student.get("/quiz/api/student/state").json == {"classroom_ended": True}
    assert student.get("/quiz/api/student/history").json == {"classroom_ended": True}
    page = student.get("/activities/student").get_data(as_text=True)
    assert "課堂已結束" in page and "答案講評" not in page


def test_auto_close_does_not_bump_version_when_wall_already_closed(app):
    case = _ended_setup(app)
    with app.app_context():
        activities.create_activity(case["owner"], case["room"], "demo-guided-notes", "1", "第二場")
        assert discussion_store.current_version(get_db(), case["room"]) == 0
        assert _wall_row(case["room"]) is None


@pytest.mark.parametrize("other", ["create", "close"])
def test_concurrent_publish_with_create_or_close_leaves_no_invalid_wall(app, other):
    case = _ended_setup(app)
    with app.app_context():
        pks = list(_pks(case).values())
    barrier = threading.Barrier(2)
    results = {}

    def run(name, action):
        with app.app_context():
            barrier.wait(timeout=3)
            try:
                action()
                results[name] = "ok"
            except AppError as error:
                results[name] = error.code

    actions = {
        "publish": lambda: _publish(case, pks, expected=0),
        "create": lambda: activities.create_activity(case["owner"], case["room"], "demo-guided-notes", "1", "並發"),
        "close": lambda: activities.close_classroom(case["owner"], case["room"]),
    }
    threads = [threading.Thread(target=run, args=(name, actions[name])) for name in ("publish", other)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=8)
    assert results[other] == "ok" and results["publish"] in {"ok", "DISCUSSION_UNFINISHED_ACTIVITY", "CLASSROOM_CLOSED"}
    with app.app_context():
        row = _wall_row(case["room"])
        assert row is None or row["status"] == "closed"
        assert discussion_store.effective_wall(get_db(), case["room"])[1] is None


# 3. Teacher APIs

def test_candidates_list_current_answers_with_team_names(app):
    case = _ended_setup(app)
    with app.app_context():
        data = discussion.candidates(case["owner"], case["room"], case["act"])
        by_id = {q["question_id"]: q for q in data["questions"]}
        group = by_id["demo-q-01"]["candidates"]
        assert [c["team_name"] for c in group] == ["甲組", "乙組"]
        alpha = group[0]
        assert alpha["answers"] == [{"label": "(1)", "text": "甲一\n第二行"}, {"label": "(2)", "text": "<b>甲二</b>"}]
        assert "甲舊一" not in json.dumps(data, ensure_ascii=False)
        assert by_id["demo-q-03"]["candidates"] == []
        assert _error(discussion.preview, case["owner"], case["room"], case["act"], "demo-q-03", []).code == \
            "DISCUSSION_SELECTION_INVALID"

        other = activities.create_classroom(case["owner"], case["course"], "另一間")
        other_act = activities.create_activity(case["owner"], other, "demo-guided-notes", "1")
        activities.end_activity(case["owner"], other, other_act)
        assert _error(discussion.candidates, case["owner"], case["room"], other_act).code == "ACTIVITY_NOT_FOUND"

        activities.create_activity(case["owner"], case["room"], "demo-guided-notes", "1", "準備中")
        assert _error(discussion.candidates, case["owner"], case["room"], case["act"]).code == \
            "DISCUSSION_UNFINISHED_ACTIVITY"
        assert _error(_publish, case, list(_pks(case).values())).code == "DISCUSSION_UNFINISHED_ACTIVITY"
        activities.close_classroom(case["owner"], case["room"])
        assert _error(discussion.candidates, case["owner"], case["room"], case["act"]).code == "CLASSROOM_CLOSED"
        assert _error(_publish, case, list(_pks(case).values())).code == "CLASSROOM_CLOSED"


def test_payload_fields_order_and_plain_text(app, monkeypatch):
    case = _ended_setup(app)
    with app.app_context():
        pks = _pks(case)
        content = discussion.preview(case["owner"], case["room"], case["act"], "demo-q-01", list(pks.values()))["content"]
        assert set(content) == {"display_number", "question_text", "items", "cards"}
        assert _keys(content) == {"display_number", "question_text", "items", "cards", "label", "answers", "text"}
        assert not (_keys(content) & FORBIDDEN_KEYS)
        dumped = json.dumps(content, ensure_ascii=False)
        assert "甲組" not in dumped and "乙組" not in dumped
        assert content["display_number"] == "1" and content["question_text"] == ""
        assert content["items"] == [{"label": "(1)"}, {"label": "(2)"}]
        assert [c["label"] for c in content["cards"]] == ["答案 A", "答案 B"]
        expected = sorted(pks.values(), key=lambda pk: discussion._order_key(case["act"], pk))
        first_team = "甲組" if expected[0] == pks["甲組"] else "乙組"
        assert content["cards"][0]["answers"][0]["text"] == ("甲一\n第二行" if first_team == "甲組" else "乙一")

        for first in ("甲組", "乙組"):
            keys = {pks[first]: "0", pks["乙組" if first == "甲組" else "甲組"]: "1"}
            monkeypatch.setattr(discussion, "_order_key", lambda _activity, pk, keys=keys: keys[pk])
            again = discussion.preview(case["owner"], case["room"], case["act"], "demo-q-01", list(pks.values()))
            winner_first = again["content"]["cards"][0]["answers"][0]["text"] == "乙一"
            assert winner_first == (first == "乙組")


def test_payload_includes_question_text_in_real_mode(app, client, notes_case):
    teacher_id, _, _ = notes_case
    version = _save(client)
    with app.app_context():
        activities.add_course_catalog(teacher_id, "course", **version)
        room = activities.create_classroom(teacher_id, "course", "正式講評")
        code = get_db().execute("SELECT join_code FROM classrooms WHERE id=?", (room,)).fetchone()[0]
        token, _ = activities.join_classroom(code, "甲組")
        act = activities.create_activity(teacher_id, room, **version)
        activities.start_activity(teacher_id, room, act)
        question = quiz._question_map(quiz._activity(get_db(), act))[0]
        quiz.submit_answer(room, act, _team(token), question["question_id"], "real-1",
                           {item["item_id"]: "答" for item in question["items"]})
        activities.end_activity(teacher_id, room, act)
        pk = get_db().execute("SELECT id FROM quiz_submissions WHERE activity_id=?", (act,)).fetchone()[0]
        published = discussion.publish(teacher_id, room, {"activity_id": act, "question_id": question["question_id"],
                                                          "submissions": [pk], "expected_version": 0})
    assert question["question_text"] and published["content"]["question_text"] == question["question_text"]
    assert [i["label"] for i in published["content"]["items"]] == [i.get("label", "") for i in question["items"]]


def test_publish_matches_preview_replaces_and_rejects_invalid(app):
    case = _ended_setup(app)
    with app.app_context():
        db = get_db()
        pks = _pks(case)
        state_version = db.execute("SELECT state_version FROM classrooms WHERE id=?", (case["room"],)).fetchone()[0]
        preview = discussion.preview(case["owner"], case["room"], case["act"], "demo-q-01", list(pks.values()))
        first = _publish(case, list(pks.values()))
        assert first["content"] == preview["content"] and first["version"] == 1 and first["open"]
        assert sorted(c["team_name"] for c in first["cards"]) == ["乙組", "甲組"]
        assert json.loads(_wall_row(case["room"])["payload_json"]) == preview["content"]

        second = _publish(case, [_pks(case, "demo-q-02")["甲組"]], "demo-q-02")
        assert second["version"] == 2 and second["content"]["display_number"] == "2"
        assert len(second["content"]["cards"]) == 1
        assert db.execute("SELECT COUNT(*) FROM classroom_discussion_cards WHERE classroom_id=?",
                          (case["room"],)).fetchone()[0] == 1
        assert db.execute("SELECT state_version FROM classrooms WHERE id=?", (case["room"],)).fetchone()[0] == state_version

        old = db.execute("SELECT id FROM quiz_submissions WHERE submission_id='a1'").fetchone()[0]
        other_question = _pks(case, "demo-q-02")["甲組"]
        for selection in ([], [pks["甲組"], pks["甲組"]], list(range(1, 28)), [old], [other_question], ["x"], [True]):
            assert _error(_publish, case, selection).code == "DISCUSSION_SELECTION_INVALID", selection
        assert _error(_publish, case, [pks["甲組"]], "missing-question").code == "DISCUSSION_SELECTION_INVALID"

        stale = _error(_publish, case, [pks["甲組"]], "demo-q-01", 1)
        assert (stale.code, stale.status_code, stale.message) == ("DISCUSSION_STALE", 409, "講評已在其他分頁更新，請重新整理")
        assert json.loads(_wall_row(case["room"])["payload_json"]) == second["content"]
        bad = _error(discussion.publish, case["owner"], case["room"], {"activity_id": case["act"],
                     "question_id": "demo-q-01", "submissions": [pks["甲組"]], "expected_version": "2"})
        assert bad.code == "DISCUSSION_REQUEST_INVALID"


def test_close_and_teacher_state(app):
    case = _ended_setup(app)
    with app.app_context():
        assert discussion.teacher_state(case["owner"], case["room"])["open"] is False
        published = _publish(case, list(_pks(case).values()))
        state = discussion.teacher_state(case["owner"], case["room"])
        assert state["open"] and state["version"] == 1 and state["content"] == published["content"]
        assert [c["label"] for c in state["cards"]] == ["答案 A", "答案 B"]
        assert {c["team_name"] for c in state["cards"]} == {"甲組", "乙組"}

        assert _error(discussion.close, case["owner"], case["room"], {"expected_version": 0}).code == "DISCUSSION_STALE"
        assert _wall_row(case["room"])["status"] == "open"
        closed = discussion.close(case["owner"], case["room"], {"expected_version": 1})
        assert (closed["open"], closed["version"]) == (False, 2)
        again = discussion.close(case["owner"], case["room"], {"expected_version": 2})
        assert (again["open"], again["version"]) == (False, 2)
        assert discussion.teacher_state(case["owner"], case["room"])["cards"] == []


def test_permission_rejects_students_anonymous_other_teachers_and_missing_csrf(app):
    case = _ended_setup(app)
    stranger = teacher(app, "stranger")
    with app.app_context():
        pks = list(_pks(case).values())
    base = f"/discussion/api/classrooms/{case['room']}"
    gets = [base, f"{base}/activities/{case['act']}/candidates",
            f"{base}/activities/{case['act']}/preview?question_id=demo-q-01&submission={pks[0]}"]
    posts = [(f"{base}/publish", {"activity_id": case["act"], "question_id": "demo-q-01",
                                  "submissions": pks, "expected_version": 0}),
             (f"{base}/close", {"expected_version": 0})]

    def check(client, status, code):
        for url in gets:
            response = client.get(url)
            assert (response.status_code, response.json["error"]["code"]) == (status, code), url
            assert "甲組" not in response.get_data(as_text=True) and "乙組" not in response.get_data(as_text=True)
        for url, body in posts:
            response = client.post(url, json=body, headers={"X-CSRF-Token": CSRF})
            assert (response.status_code, response.json["error"]["code"]) == (status, code), url

    student = _student_client(app, case["alpha"])
    with student.session_transaction() as session:
        session["csrf_token"] = CSRF
    check(student, 401, "TEACHER_REQUIRED")
    anonymous = app.test_client()
    with anonymous.session_transaction() as session:
        session["csrf_token"] = CSRF
    check(anonymous, 401, "TEACHER_REQUIRED")
    check(_teacher_client(app, stranger), 404, "RESOURCE_NOT_FOUND")

    owner = _teacher_client(app, case["owner"])
    for url, body in posts:
        assert owner.post(url, json=body).status_code == 400
    with app.app_context():
        assert _wall_row(case["room"]) is None
    response = owner.post(posts[0][0], json=posts[0][1], headers={"X-CSRF-Token": CSRF})
    assert response.status_code == 200 and response.json["open"] is True
    assert owner.get(gets[0]).json["version"] == 1


def test_results_unchanged_by_publish_replace_and_close(app):
    case = _ended_setup(app)
    owner = _teacher_client(app, case["owner"])

    def snapshot():
        with app.app_context():
            db = get_db()
            rows = [tuple(r) for r in db.execute("SELECT * FROM quiz_submissions ORDER BY id")]
            answers = [tuple(r) for r in db.execute("SELECT * FROM quiz_answers ORDER BY submission_pk, item_id")]
            results = quiz.get_activity_results(case["owner"], case["act"])
            ended = quiz.get_ended_snapshot(case["owner"], case["act"])
        csv_bytes = owner.get(f"/quiz/api/results/{case['act']}/csv").data
        teacher_view = owner.get(f"/quiz/api/classrooms/{case['room']}/activities/{case['act']}/state").json
        return rows, answers, results, ended, csv_bytes, teacher_view

    before = snapshot()
    with app.app_context():
        pks = _pks(case)
        _publish(case, list(pks.values()))
    assert snapshot() == before
    with app.app_context():
        _publish(case, [pks["甲組"]])
        discussion.close(case["owner"], case["room"], {"expected_version": 2})
    assert snapshot() == before
    assert "甲組" in json.dumps(before[5], ensure_ascii=False)


# 4. Student responses

def _two_activity_setup(app):
    case = _ended_setup(app)
    with app.app_context():
        second = activities.create_activity(case["owner"], case["room"], "demo-guided-notes", "1", "第二場")
        activities.start_activity(case["owner"], case["room"], second)
        quiz.submit_answer(case["room"], second, case["team_a"], "demo-q-02", "s1", {"demo-q-02-item-1": "第二場甲"})
        activities.end_activity(case["owner"], case["room"], second)
    case["second"] = second
    return case


def test_student_state_and_history_paused_while_wall_open_and_restore_after_close(app):
    case = _two_activity_setup(app)
    alpha, beta = _student_client(app, case["alpha"]), _student_client(app, case["beta"])
    before = alpha.get("/quiz/api/student/state").json
    assert before["results_paused"] is False and before["discussion"] == {"version": 0, "open": False, "content": None}
    assert before["submissions"] and "winner" in before["submissions"][0]
    history_before = alpha.get("/quiz/api/student/history").json
    assert history_before["results_paused"] is False and history_before["activities"]

    with app.app_context():
        published = _publish(case, list(_pks(case).values()))
    for student in (alpha, beta):
        state = student.get("/quiz/api/student/state").json
        assert state["results_paused"] is True and state["submissions"] == []
        assert state["discussion"] == {"version": 1, "open": True, "content": published["content"]}
        history = student.get("/quiz/api/student/history").json
        assert history == {"classroom_id": case["room"], "classroom_ended": False, "results_paused": True, "activities": []}
        for body in (state, history):
            dumped = json.dumps(body, ensure_ascii=False)
            assert "甲組" not in dumped and "乙組" not in dumped
            assert not (_keys(body) & FORBIDDEN_KEYS)
    owner = _teacher_client(app, case["owner"])
    teacher_view = owner.get(f"/quiz/api/classrooms/{case['room']}/activities/{case['act']}/state").json
    assert {t["team_name"] for q in teacher_view["questions"] for t in q["teams"]} == {"甲組", "乙組"}

    with app.app_context():
        discussion.close(case["owner"], case["room"], {"expected_version": 1})
    assert alpha.get("/quiz/api/student/state").json["submissions"] == before["submissions"]
    assert alpha.get("/quiz/api/student/history").json == history_before


def test_student_view_two_teams_see_same_anonymous_cards_including_non_winner(app):
    case = _ended_setup(app)
    with app.app_context():
        _publish(case, list(_pks(case).values()))
    contents = [_student_client(app, token).get("/quiz/api/student/state").json["discussion"]["content"]
                for token in (case["alpha"], case["beta"])]
    assert contents[0] == contents[1]
    texts = {card["answers"][0]["text"] for card in contents[0]["cards"]}
    assert texts == {"乙一", "甲一\n第二行"}


# 5. Teacher page

def test_teacher_page_has_discussion_panel_only_when_open(app):
    case = _ended_setup(app)
    owner = _teacher_client(app, case["owner"])
    page = owner.get(f"/activities/teacher/classrooms/{case['room']}").get_data(as_text=True)
    for text in ("挑選匿名講評", "顯示到學生畫面", "關閉講評", "目前公開中", "講評已在其他分頁更新，請重新整理",
                 f"/discussion/api/classrooms/{case['room']}", "'X-CSRF-Token':csrf", "discussion-draft:",
                 "try{return JSON.parse(sessionStorage.getItem(draftKey)", "try{sessionStorage.setItem(draftKey",
                 "expected_version:discussionVersion", "/static/discussion.js"):
        assert text in page, text
    assert f'<option value="{case["act"]}">第一場</option>' in page
    assert "if(d.state_version>version)location.reload();" in page
    with app.app_context():
        activities.close_classroom(case["owner"], case["room"])
    closed = owner.get(f"/activities/teacher/classrooms/{case['room']}").get_data(as_text=True)
    assert 'id="discussion"' not in closed and "挑選匿名講評" not in closed


# 6. Student page

def test_student_page_has_wall_paused_hint_and_offline_handling(app):
    case = _ended_setup(app)
    student = _student_client(app, case["alpha"])
    page = student.get("/activities/student").get_data(as_text=True)
    for text in ("<h2>答案講評</h2>", "老師正在講評，結果暫停顯示", "連線中斷，等待恢復", "appliedDiscussionVersion",
                 "refreshHistory(appliedVersion)", "const historyKey=version+':'+appliedDiscussionVersion",
                 "renderStatus(d);applyDiscussion(d);refreshHistory(appliedVersion);", "DISCUSSION_OFFLINE_MS=3000",
                 "setInterval(checkDiscussionConnection,500)", "/static/discussion.js"):
        assert text in page, text
    assert "innerHTML" not in page
    assert page.index('id="discussion-wall"') < page.index('id="activity"')
    script = student.get("/static/discussion.js").get_data(as_text=True)
    assert "textContent" in script and "innerHTML" not in script
    css = student.get("/static/app.css").get_data(as_text=True)
    assert ".discussion-text" in css and "white-space: pre-wrap" in css
