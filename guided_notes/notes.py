"""Notes Blueprint and teacher-scoped catalog interface."""

import logging
import os
import re

from flask import (
    Blueprint, current_app, flash, jsonify, redirect, render_template, request, session, url_for,
)
from itsdangerous import BadData, URLSafeTimedSerializer

from . import notes_google_auth as google, notes_import_flow as flows
from .db import get_db
from .errors import AppError
from .notes_format import parse_layout
from .notes_sheets import GoogleSheets, authorize_sheets, google_credentials_paths, source_from_link
from .notes_store import (
    create_import_preview, delete_import, find_version, find_writeback_activity, import_versions_for_deletion,
    layout_questions, require_selectable_import, save_import, source_generation, source_needs_new_import,
    teacher_versions, version_catalog,
)
from .notes_writeback import NOT_ENDED_MESSAGE, NOT_SETTLED_MESSAGE, EndedSnapshot, process_writeback
from .pages import teacher_required


bp = Blueprint("notes", __name__)
bp.cli.add_command(authorize_sheets)


class _OAuthLogFilter(logging.Filter):
    def filter(self, record):
        message = record.getMessage()
        redacted = re.sub(r"(/notes/oauth/(?:sheets|picker)/callback)\?[^\s\"']*", r"\1", message)
        if redacted != message:
            record.msg, record.args = redacted, ()
        return True


@bp.record_once
def _protect_oauth_logs(_state):
    logger = logging.getLogger("werkzeug")
    if not any(isinstance(item, _OAuthLogFilter) for item in logger.filters):
        logger.addFilter(_OAuthLogFilter())


@bp.after_request
def _protect_oauth_responses(response):
    endpoint = request.endpoint or ""
    if endpoint in {"notes.google_oauth_callback", "notes.google_oauth_start", "notes.picker_token"}:
        response.headers["Cache-Control"] = "no-store"
        response.headers["Referrer-Policy"] = "no-referrer"
    elif endpoint in {"notes.import_resume", "notes.picker_start", "notes.picker_select", "notes.import_reset"}:
        response.headers["Referrer-Policy"] = "strict-origin"
    return response

_WRITEBACK_ERRORS = {
    "source_changed": (409, "SOURCE_PREVIEW_STALE", "來源已變更，請核對並確認新的回填預覽。"),
    "conflict": (409, "WRITEBACK_CONFLICT", "答案格有衝突，請先核對來源值與回填結果。"),
    "unverified": (502, "SHEETS_WRITE_UNVERIFIED", "尚無法確認回填結果，重試前會先回讀。"),
}

_DEMO_CATALOG = {
    "import_id": "demo-guided-notes",
    "import_version": "1",
    "title": "示範用填空學習單",
    "questions": [
        {
            "question_id": "demo-q-01",
            "display_number": "1",
            "type": "group",
            "items": [
                {"item_id": "demo-q-01-item-1", "label": "(1)", "order": 1},
                {"item_id": "demo-q-01-item-2", "label": "(2)", "order": 2},
            ],
        },
        {
            "question_id": "demo-q-02",
            "display_number": "2",
            "type": "single",
            "items": [{"item_id": "demo-q-02-item-1", "label": "", "order": 1}],
        },
        {
            "question_id": "demo-q-03",
            "display_number": "3",
            "type": "single",
            "items": [{"item_id": "demo-q-03-item-1", "label": "", "order": 1}],
        },
    ],
}


@bp.get("/")
def placeholder():
    return "Notes 模組掛載點尚未開放實際匯入功能。"


def _demo_enabled() -> bool:
    return bool(current_app.config.get("DEMO_CATALOG"))


def _catalogs_for_teacher(teacher_id: int) -> list[dict]:
    return [version_catalog(version) for version in teacher_versions(teacher_id)]


def _catalog_summary(catalog: dict) -> dict:
    return {
        **{key: catalog[key] for key in ("import_id", "import_version", "title")},
        "question_count": len(catalog["questions"]),
    }


def _catalog_not_found() -> AppError:
    return AppError("CATALOG_NOT_FOUND", "找不到可供此教師存取的題目清單。", 404)


def _require_teacher(teacher_id: int) -> None:
    if teacher_id is None:
        raise AppError("TEACHER_REQUIRED", "需要有效的教師身分才能讀取題目清單。", 401)
    teacher = get_db().execute("SELECT 1 FROM teachers WHERE id = ?", (teacher_id,)).fetchone()
    if teacher is None:
        raise AppError("TEACHER_REQUIRED", "需要有效的教師身分才能讀取題目清單。", 401)


def list_available_catalogs(teacher_id: int) -> list[dict]:
    """List catalogs available to a teacher (demo data is shared to logged-in callers)."""
    _require_teacher(teacher_id)
    if _demo_enabled():
        return [_catalog_summary(_DEMO_CATALOG)]
    return [_catalog_summary(catalog) for catalog in _catalogs_for_teacher(teacher_id)]


def get_catalog(teacher_id: int, import_id: str, import_version: str) -> dict:
    """Get one teacher-accessible catalog without exposing another owner's data."""
    _require_teacher(teacher_id)
    if _demo_enabled():
        catalog = _DEMO_CATALOG
    else:
        version = find_version(teacher_id, import_id, import_version)
        if version is None:
            raise _catalog_not_found()
        catalog = version_catalog(version)
    if catalog["import_id"] != import_id or catalog["import_version"] != import_version:
        raise _catalog_not_found()
    return {
        "import_id": catalog["import_id"],
        "import_version": catalog["import_version"],
        "questions": [
            {**question, "items": [dict(item) for item in question["items"]]}
            for question in catalog["questions"]
        ],
    }


def _require_course_access(teacher_id: int, course_id: str) -> None:
    _require_teacher(teacher_id)
    check_access = current_app.config.get("NOTES_COURSE_ACCESS")
    if check_access is None:
        raise AppError("NOTES_INTEGRATION_PENDING", "尚未接入課程授權。", 503)
    if not isinstance(course_id, str) or not course_id.strip() or not check_access(teacher_id, course_id):
        raise AppError("COURSE_FORBIDDEN", "無法存取這門課程的講義。", 403)


def list_course_catalogs(teacher_id: int, course_id: str) -> list[dict]:
    """List saved versions for the teacher's selected, authorized course."""
    _require_course_access(teacher_id, course_id)
    return [_catalog_summary(version_catalog(version)) for version in teacher_versions(teacher_id, course_id)]


def get_course_catalog(teacher_id: int, course_id: str, import_id: str, import_version: str) -> dict:
    """Read one exact version and its display text without disclosing the source or answers."""
    _require_course_access(teacher_id, course_id)
    version = find_version(teacher_id, import_id, import_version)
    if version is None or version["course_id"] != course_id:
        raise _catalog_not_found()
    catalog = version_catalog(version, include_text=True)
    return {key: catalog[key] for key in ("import_id", "import_version", "questions")}


def _course_teacher(course_id: str) -> int:
    teacher_id = session.get("teacher_id")
    _require_course_access(teacher_id, course_id)
    return teacher_id


def _sheets(teacher_id):
    if google.identity(teacher_id) is None:
        return current_app.config.get("NOTES_SHEETS_FACTORY", GoogleSheets)()
    flows.browser_session(teacher_id, create=True)
    credentials, _ = google.grant(teacher_id, "sheets")
    return current_app.config.get("NOTES_GOOGLE_SHEETS_FACTORY", GoogleSheets)(
        access_token=credentials["access_token"],
    )


def _form() -> dict:
    data = request.get_json(silent=True) if request.is_json else request.form
    if isinstance(data, dict):
        return data
    raise AppError("NOTES_REQUEST_INVALID", "請提供有效的操作資料。", 400)


def _text(data: dict, field: str) -> str:
    value = data.get(field, "")
    if not isinstance(value, str):
        raise AppError("NOTES_REQUEST_INVALID", "講義、活動與預覽欄位必須為文字。", 400)
    return value.strip()


def _workspace(course_id: str, teacher_id: int, status_code: int = 200, **data):
    if request.is_json or request.accept_mimetypes.best == "application/json":
        return jsonify(data), status_code
    imports = {}
    for version in teacher_versions(teacher_id, course_id):
        imports.setdefault(version["import_id"], []).append(version)
    return render_template(
        "notes.html", course_id=course_id, imports=imports,
        google_teacher=google.identity(teacher_id) is not None,
        picker_configured=google.picker_ready() and google.allowed_origin(request.scheme, request.host), **data
    ), status_code


def _with_flow(flow, **data):
    return {"flow_id": flow["id"], **data}


def _needs_grant(teacher_id, flow, purpose, error):
    _require_course_access(teacher_id, flow["course_id"])
    flow = flows.get_flow(teacher_id, flow["course_id"], flow["id"])
    return _workspace(
        flow["course_id"], teacher_id, error.status_code,
        **_with_flow(flow, auth_purpose=purpose, error={"code": error.code, "message": error.message}),
    )


def _selection(data, fallback=None):
    selection = data.get("sheet_id", fallback)
    if selection is None or selection == "":
        return None
    if (type(selection) not in (str, int) or not str(selection).isascii()
            or not str(selection).isdecimal() or len(str(selection)) > 10 or int(selection) > 2_147_483_647):
        raise AppError("NOTES_SOURCE_INVALID", "請選擇有效的分頁。", 400)
    return int(selection)


def _preview_data(preview_id, title, source_title, layout, *, include_text):
    return {
        "preview_id": preview_id, "title": title, "source_title": source_title,
        "question_count": len(layout), "submission_count": len(layout),
        "item_count": sum(len(question["items"]) for question in layout),
        "questions": layout_questions(layout, include_text=include_text),
    }


def _preview(course_id, teacher_id, sheets, spreadsheet_id, sheet_id, name, flow=None):
    source = (teacher_id, course_id, spreadsheet_id, sheet_id)
    generation = source_generation(*source)
    reimport = generation > 0 and source_needs_new_import(*source)
    grid = sheets.read(spreadsheet_id, sheet_id)
    layout = parse_layout(grid)
    title = name or grid.title
    bind = None
    if flow is not None:
        _require_course_access(teacher_id, course_id)

        def bind(preview_id):
            flows.attach_preview(teacher_id, flow, preview_id)

    preview_id = create_import_preview(*source, title, layout, bind=bind, generation=generation)
    review = _preview_data(preview_id, title, grid.title, layout, include_text=flow is not None)
    if reimport:
        review["new_import_after_deletion"] = True
    data = {"import_review": review}
    return _workspace(course_id, teacher_id, **(_with_flow(flow, **data) if flow is not None else data))


def _google_import(teacher_id, flow, data):
    if not flow["spreadsheet_id"] or flow["completed"] or flow["preview_id"]:
        raise flows.stale()
    course_id, spreadsheet_id = flow["course_id"], flow["spreadsheet_id"]
    try:
        sheets = _sheets(teacher_id)
        tabs = sheets.tabs(spreadsheet_id)
    except AppError as error:
        if error.code in {"SHEETS_AUTH_REQUIRED", "NOTES_GOOGLE_SCOPE_INVALID"}:
            return _needs_grant(teacher_id, flow, "sheets", error)
        raise
    _require_course_access(teacher_id, course_id)
    flows.get_flow(teacher_id, course_id, flow["id"], revision=flow["revision"])
    tab_ids = {tab["sheetId"] for tab in tabs}
    if not tabs:
        raise AppError("NOTES_SOURCE_INVALID", "試算表沒有可讀取的分頁。", 422)
    sheet_id = _selection(data)
    if sheet_id is None:
        return _workspace(course_id, teacher_id, **_with_flow(
            flow, tabs=tabs, preselected=flow["sheet_hint"] if flow["sheet_hint"] in tab_ids else None,
            requested_title=flow["title"],
        ))
    if sheet_id not in tab_ids:
        raise AppError("NOTES_SOURCE_INVALID", "找不到指定分頁，請重新選擇來源。", 404)
    try:
        title = _text(data, "title") if "title" in data else flow["title"]
        return _preview(course_id, teacher_id, sheets, spreadsheet_id, sheet_id, title, flow)
    except AppError as error:
        if error.code in {"SHEETS_AUTH_REQUIRED", "NOTES_GOOGLE_SCOPE_INVALID"}:
            return _needs_grant(teacher_id, flow, "sheets", error)
        raise


@bp.get("/courses/<course_id>")
@teacher_required
def workspace(course_id: str):
    teacher_id = session.get("teacher_id")
    summaries = list_course_catalogs(teacher_id, course_id)
    return _workspace(course_id, teacher_id, catalogs=summaries)


def _delete_confirmation():
    return URLSafeTimedSerializer(current_app.secret_key, salt="notes-delete-import")


@bp.get("/courses/<course_id>/imports/<import_id>/delete")
@teacher_required
def delete_review(course_id: str, import_id: str):
    teacher_id = _course_teacher(course_id)
    versions = import_versions_for_deletion(teacher_id, course_id, import_id)
    if not versions:
        raise _catalog_not_found()
    require_selectable_import(get_db(), teacher_id, course_id, import_id)
    confirmed = [version["import_version"] for version in versions]
    token = _delete_confirmation().dumps([teacher_id, course_id, import_id, confirmed])
    return _workspace(course_id, teacher_id, delete_review={
        "import_id": import_id, "title": versions[0]["title"], "versions": confirmed, "token": token,
    })


@bp.post("/courses/<course_id>/imports/<import_id>/delete")
@teacher_required
def delete_confirm(course_id: str, import_id: str):
    teacher_id = _course_teacher(course_id)
    token = _text(_form(), "delete_token")
    try:
        actor, course, target, versions = _delete_confirmation().loads(token, max_age=900)
        if (actor, course, target) != (teacher_id, course_id, import_id):
            raise ValueError
    except (BadData, TypeError, ValueError):
        raise AppError("NOTES_DELETE_CONFIRMATION_STALE", "請重新開啟講義刪除確認。", 409) from None
    delete_import(teacher_id, course_id, import_id, versions)
    if request.is_json or request.accept_mimetypes.best == "application/json":
        return jsonify({"deleted": True})
    flash("該講義已移除。", "notes-status")
    return redirect(url_for("notes.workspace", course_id=course_id), code=303)


@bp.post("/courses/<course_id>/import/preview")
@teacher_required
def import_preview(course_id: str):
    teacher_id = _course_teacher(course_id)
    data = _form()
    if google.identity(teacher_id) is not None:
        flow_id = _text(data, "flow_id")
        if flow_id:
            return _google_import(teacher_id, flows.get_flow(teacher_id, course_id, flow_id), data)
        spreadsheet_id, hint = source_from_link(_text(data, "source"))
        flow = flows.create_flow(teacher_id, course_id, "link", spreadsheet_id, hint, _text(data, "title"))
        return _google_import(teacher_id, flow, {})
    source = _text(data, "source")
    spreadsheet_id, sheet_id = source_from_link(source)
    name = _text(data, "title")
    selection = _selection(data)
    if selection is not None:
        sheet_id = selection
    sheets = _sheets(teacher_id)
    if sheet_id is None:
        tabs = sheets.tabs(spreadsheet_id)
        if not tabs:
            raise AppError("NOTES_SOURCE_INVALID", "試算表沒有可讀取的分頁。", 422)
        if len(tabs) > 1:
            return _workspace(course_id, teacher_id, tabs=tabs, source=source, requested_title=name)
        sheet_id = tabs[0]["sheetId"]
    return _preview(course_id, teacher_id, sheets, spreadsheet_id, sheet_id, name)


@bp.post("/courses/<course_id>/import/save")
@teacher_required
def import_save(course_id: str):
    teacher_id = _course_teacher(course_id)
    guard = None
    if google.identity(teacher_id) is not None:
        def guard(preview_id):
            flows.confirm_preview(teacher_id, course_id, preview_id)

    import_id, import_version = save_import(teacher_id, course_id, _text(_form(), "preview_id"), guard=guard)
    return _workspace(course_id, teacher_id, saved_version={"import_id": import_id, "import_version": import_version})


def _google_teacher(course_id):
    teacher_id = _course_teacher(course_id)
    if google.identity(teacher_id) is None:
        raise AppError("NOTES_GOOGLE_TEACHER_REQUIRED", "此操作需要 Google 教師身分。", 403)
    return teacher_id


def _resume(teacher_id, flow):
    course_id = flow["course_id"]
    if flow["kind"] == "writeback":
        return _workspace(course_id, teacher_id, activity_id=flow["activity_id"])
    if flow["spreadsheet_id"]:
        return _workspace(course_id, teacher_id, **_with_flow(flow, resume_import=True))
    try:
        google.grant(teacher_id, "picker")
    except AppError as error:
        return _needs_grant(teacher_id, flow, "picker", error)
    return _workspace(course_id, teacher_id, **_with_flow(flow, picker_open=True))


@bp.post("/courses/<course_id>/import/picker")
@teacher_required
def picker_start(course_id):
    teacher_id = _google_teacher(course_id)
    if not google.picker_ready() or not google.allowed_origin(request.scheme, request.host):
        error = google.unavailable()
        return _workspace(course_id, teacher_id, error.status_code, error={"code": error.code, "message": error.message})
    return _resume(teacher_id, flows.create_flow(teacher_id, course_id, "picker"))


@bp.get("/courses/<course_id>/import/resume/<flow_id>")
@teacher_required
def import_resume(course_id, flow_id):
    teacher_id = _google_teacher(course_id)
    flow = flows.get_flow(teacher_id, course_id, flow_id)
    issue = request.args.get("issue")
    if issue:
        try:
            failed_flow, purpose, code, message, status = _oauth_notice().loads(issue, max_age=120)
        except BadData:
            raise flows.stale() from None
        if failed_flow != flow_id:
            raise flows.stale()
        return _needs_grant(teacher_id, flow, purpose, AppError(code, message, status))
    return _resume(teacher_id, flow)


@bp.post("/courses/<course_id>/import/reset")
@teacher_required
def import_reset(course_id):
    teacher_id = _google_teacher(course_id)
    data = _form()
    flow = flows.get_flow(teacher_id, course_id, _text(data, "flow_id"))
    operation = _text(data, "operation")
    if operation not in ("cancel", "change"):
        raise AppError("NOTES_REQUEST_INVALID", "請選擇取消或更改分頁。", 400)
    cancel = operation == "cancel"
    flows.reset_preview(teacher_id, flow, cancel=cancel)
    if cancel:
        return _workspace(course_id, teacher_id)
    return _resume(teacher_id, flows.get_flow(teacher_id, course_id, flow["id"]))


def _oauth_redirect_uri(purpose):
    return url_for("notes.google_oauth_callback", purpose=purpose, _external=True)


@bp.post("/courses/<course_id>/import/oauth")
@teacher_required
def google_oauth_start(course_id):
    teacher_id = _google_teacher(course_id)
    data = _form()
    flow = flows.get_flow(teacher_id, course_id, _text(data, "flow_id"))
    purpose = _text(data, "purpose")
    if purpose not in google.SCOPES or (purpose == "sheets" and not (flow["spreadsheet_id"] or flow["activity_id"])):
        raise flows.stale()
    try:
        destination = google.authorize(teacher_id, flow, purpose, request.host, _oauth_redirect_uri(purpose))
    except AppError as error:
        return _needs_grant(teacher_id, flow, purpose, error)
    return redirect(destination, code=303)


@bp.get("/oauth/<purpose>/callback")
@teacher_required
def google_oauth_callback(purpose):
    teacher_id = session["teacher_id"]
    if purpose not in google.SCOPES or google.identity(teacher_id) is None:
        return _stale_callback()
    try:
        flow, error = google.complete(teacher_id, purpose, request.args, _oauth_redirect_uri(purpose),
                                      lambda course_id: _require_course_access(teacher_id, course_id))
    except AppError as error:
        flow = google.callback_flow(teacher_id, purpose, request.args.get("state", ""))
        if flow is None or error.code == "NOTES_FLOW_STALE":
            return _stale_callback()
        return _oauth_failure(flow, purpose, error)
    if error is not None:
        return _oauth_failure(flow, purpose, error)
    return _redirect_to_flow(flow)


def _stale_callback():
    if request.accept_mimetypes.best == "application/json":
        raise flows.stale()
    return redirect(url_for("notes.expired_callback"), code=303)


@bp.get("/oauth/expired")
@teacher_required
def expired_callback():
    raise flows.stale()


def _redirect_to_flow(flow, **params):
    return redirect(url_for("notes.import_resume", course_id=flow["course_id"], flow_id=flow["id"], **params), code=303)


def _oauth_notice():
    return URLSafeTimedSerializer(current_app.secret_key, salt="notes-oauth-notice")


def _oauth_failure(flow, purpose, error):
    # A callback may complete during logout. Do not write a new session cookie.
    issue = _oauth_notice().dumps([flow["id"], purpose, error.code, error.message, error.status_code])
    return _redirect_to_flow(flow, issue=issue)


def _picker_ticket():
    return URLSafeTimedSerializer(current_app.secret_key, salt="notes-picker-file-selection")


def _picker_flow(teacher_id, course_id, data):
    if not google.allowed_origin(request.scheme, request.host):
        raise google.unavailable()
    flow = flows.get_flow(teacher_id, course_id, _text(data, "flow_id"))
    if flow["kind"] != "picker" or flow["spreadsheet_id"] or flow["completed"]:
        raise flows.stale()
    return flow


@bp.post("/courses/<course_id>/import/picker/token")
@teacher_required
def picker_token(course_id):
    teacher_id = _google_teacher(course_id)
    flow = _picker_flow(teacher_id, course_id, _form())
    credentials, revision = google.grant(teacher_id, "picker")
    return jsonify(
        access_token=credentials["access_token"], developer_key=os.environ[google.API_KEY],
        app_id=os.environ[google.APP_ID], ticket=_picker_ticket().dumps([flow["id"], flow["revision"], revision]),
    )


@bp.post("/courses/<course_id>/import/picker/select")
@teacher_required
def picker_select(course_id):
    teacher_id = _google_teacher(course_id)
    data = _form()
    flow = _picker_flow(teacher_id, course_id, data)
    file_id = _text(data, "file_id")
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,256}", file_id):
        raise AppError("NOTES_SOURCE_INVALID", "請選擇單一 Google 試算表。", 400)
    try:
        ticket = _picker_ticket().loads(_text(data, "ticket"), max_age=300)
    except BadData:
        raise flows.stale() from None
    credentials, revision = google.grant(teacher_id, "picker")
    if ticket != [flow["id"], flow["revision"], revision]:
        raise flows.stale()
    metadata = google.drive_file(file_id, credentials["access_token"])
    if (not isinstance(metadata, dict) or metadata.get("id") != file_id
            or metadata.get("mimeType") != "application/vnd.google-apps.spreadsheet"
            or metadata.get("trashed") is not False):
        raise AppError("NOTES_SOURCE_INVALID", "無法匯入此檔案，請選擇尚未移除的 Google 試算表。", 422)
    _require_course_access(teacher_id, course_id)

    def check_grant():
        if google.grant(teacher_id, "picker", refresh=False)[1] != revision:
            raise flows.stale()

    flows.pick_source(teacher_id, flow, file_id, check_grant)
    return _google_import(teacher_id, flows.get_flow(teacher_id, course_id, flow["id"]), {})


def _writeback(course_id: str, *, confirm: bool):
    teacher_id = _course_teacher(course_id)
    data = _form()
    activity_id = _text(data, "activity_id")
    if not activity_id:
        raise AppError("NOTES_REQUEST_INVALID", "請提供活動識別碼。", 400)
    preview_id = _text(data, "preview_id") if confirm else None
    if preview_id == "":
        raise AppError("SOURCE_PREVIEW_STALE", "請先建立並確認回填預覽。", 409)
    get_snapshot = current_app.config.get("NOTES_ENDED_SNAPSHOT")
    if not callable(get_snapshot):
        raise AppError("NOTES_INTEGRATION_PENDING", "尚未接入活動結算。", 503)
    activity = find_writeback_activity(teacher_id, course_id, activity_id)
    if activity is None:
        raise _activity_not_found()
    if activity["status"] != "ended":
        raise AppError("RESULT_NOT_READY", NOT_ENDED_MESSAGE, 409)
    try:
        snapshot = get_snapshot(teacher_id, activity_id)
    except AppError as error:
        if error.code != "RESULT_NOT_READY":
            raise
        # The activity is ended here, so the provider can only mean the settlement is unavailable.
        raise AppError("RESULT_NOT_READY", NOT_SETTLED_MESSAGE, 409) from None
    if snapshot is not None and not isinstance(snapshot, EndedSnapshot):
        raise AppError("RESULT_CATALOG_MISMATCH", "結算快照格式不符。", 409)
    if snapshot is None or snapshot.teacher_id != teacher_id or snapshot.activity_id != activity_id:
        raise _activity_not_found()
    if (snapshot.import_id, snapshot.import_version) != (activity["import_id"], activity["import_version"]):
        raise AppError("RESULT_CATALOG_MISMATCH", "結算結果與活動固定的講義版本不符。", 409)
    try:
        result = process_writeback(lambda: _sheets(teacher_id), snapshot, course_id, preview_id)
    except AppError as error:
        if (error.code not in {"SHEETS_AUTH_REQUIRED", "NOTES_GOOGLE_SCOPE_INVALID"}
                or google.identity(teacher_id) is None):
            raise
        flow = flows.create_flow(teacher_id, course_id, "writeback", activity_id=activity_id)
        return _needs_grant(teacher_id, flow, "sheets", error)
    data = {"writeback_review": result, "activity_id": activity_id}
    if result["status"] in _WRITEBACK_ERRORS:
        status_code, code, message = _WRITEBACK_ERRORS[result["status"]]
        return _workspace(course_id, teacher_id, status_code, error={"code": code, "message": message}, **data)
    return _workspace(course_id, teacher_id, **data)


def _activity_not_found() -> AppError:
    return AppError("ACTIVITY_NOT_FOUND", "找不到可供此教師回填的活動。", 404)


@bp.post("/courses/<course_id>/writeback/preview")
@teacher_required
def writeback_preview(course_id: str):
    return _writeback(course_id, confirm=False)


@bp.post("/courses/<course_id>/writeback/confirm")
@teacher_required
def writeback_confirm(course_id: str):
    return _writeback(course_id, confirm=True)
