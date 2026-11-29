"""Teacher-owned Notes versions, import previews and writeback plans."""

import json
from uuid import uuid4

from .db import get_db
from .errors import AppError
from .notes_format import catalog_questions


_SELECTABLE_VERSION = """NOT EXISTS (
    SELECT 1 FROM notes_deleted_imports d
    WHERE d.teacher_id = v.teacher_id AND d.course_id = v.course_id AND d.import_id = v.import_id
)"""


def teacher_versions(teacher_id: int, course_id: str | None = None) -> list:
    statement = f"SELECT v.* FROM notes_versions v WHERE v.teacher_id = ? AND {_SELECTABLE_VERSION}"
    parameters = [teacher_id]
    if course_id is not None:
        statement += " AND v.course_id = ?"
        parameters.append(course_id)
    return get_db().execute(statement + " ORDER BY title, import_id, import_version DESC", parameters).fetchall()


def _import_is_deleted(connection, teacher_id: int, course_id: str, import_id: str) -> bool:
    return connection.execute(
        "SELECT 1 FROM notes_deleted_imports WHERE teacher_id = ? AND course_id = ? AND import_id = ?",
        (teacher_id, course_id, import_id),
    ).fetchone() is not None


def require_selectable_import(connection, teacher_id: int, course_id: str, import_id: str) -> None:
    if _import_is_deleted(connection, teacher_id, course_id, import_id):
        raise AppError("CATALOG_DELETED", "此講義已移除，請重新整理並選擇其他講義。", 409)


def import_versions_for_deletion(teacher_id: int, course_id: str, import_id: str) -> list:
    return get_db().execute(
        """SELECT v.title, v.import_version, v.spreadsheet_id, v.sheet_id FROM notes_versions v
           JOIN courses c ON c.id = v.course_id AND c.teacher_id = v.teacher_id
           WHERE v.teacher_id = ? AND v.course_id = ? AND v.import_id = ? ORDER BY v.import_version DESC""",
        (teacher_id, course_id, import_id),
    ).fetchall()


def delete_import(teacher_id: int, course_id: str, import_id: str, confirmed_versions: list[int]) -> None:
    """Record deletion without changing the version rows used by existing activities."""
    db = get_db()
    with db:
        db.execute("BEGIN IMMEDIATE")
        versions = import_versions_for_deletion(teacher_id, course_id, import_id)
        if not versions:
            raise AppError("CATALOG_NOT_FOUND", "找不到可供此教師存取的題目清單。", 404)
        if _import_is_deleted(db, teacher_id, course_id, import_id):
            return
        if [version["import_version"] for version in versions] != confirmed_versions:
            raise AppError("NOTES_DELETE_CONFIRMATION_STALE", "講義版本已更新，請重新確認刪除範圍。", 409)
        source = versions[0]
        db.execute(
            """INSERT INTO notes_deleted_imports (teacher_id, course_id, import_id, spreadsheet_id, sheet_id)
               VALUES (?, ?, ?, ?, ?)""",
            (teacher_id, course_id, import_id, source["spreadsheet_id"], source["sheet_id"]),
        )


def source_generation(teacher_id: int, course_id: str, spreadsheet_id: str, sheet_id: int) -> int:
    return get_db().execute(
        """SELECT COALESCE(MAX(id), 0) FROM notes_deleted_imports
           WHERE teacher_id = ? AND course_id = ? AND spreadsheet_id = ? AND sheet_id = ?""",
        (teacher_id, course_id, spreadsheet_id, sheet_id),
    ).fetchone()[0]


def _latest_selectable_source(teacher_id: int, course_id: str, spreadsheet_id: str, sheet_id: int):
    return get_db().execute(
        f"""SELECT v.import_id, v.import_version FROM notes_versions v
            WHERE v.teacher_id = ? AND v.course_id = ? AND v.spreadsheet_id = ? AND v.sheet_id = ?
              AND {_SELECTABLE_VERSION}
            ORDER BY v.import_version DESC LIMIT 1""",
        (teacher_id, course_id, spreadsheet_id, sheet_id),
    ).fetchone()


def source_needs_new_import(teacher_id: int, course_id: str, spreadsheet_id: str, sheet_id: int) -> bool:
    return _latest_selectable_source(teacher_id, course_id, spreadsheet_id, sheet_id) is None


def _stale_import_preview() -> AppError:
    return AppError("NOTES_IMPORT_PREVIEW_STALE", "來源講義已移除，請重新匯入並確認新的預覽。", 409)


def version_catalog(version, *, include_text: bool = False) -> dict:
    return {
        "import_id": version["import_id"],
        "import_version": str(version["import_version"]),
        "title": version["title"],
        "questions": layout_questions(json.loads(version["layout"]), include_text=include_text),
    }


def layout_questions(layout, *, include_text: bool = False) -> list:
    questions = catalog_questions(layout)
    if include_text:
        for question, source in zip(questions, layout):
            question["question_text"] = _display_text(source)
            if question["type"] == "group":
                for item, source_item in zip(question["items"], source["items"]):
                    item["item_text"] = _display_text(source_item)
    return questions


def _display_text(source: dict) -> str:
    return "\n".join(text for text in source.get("source_text", []) if text.strip())


def find_version(teacher_id: int, import_id: str, version: str):
    # Compare the string form so "01" cannot accidentally match version "1".
    return get_db().execute(
        "SELECT * FROM notes_versions WHERE teacher_id = ? AND import_id = ? AND CAST(import_version AS TEXT) = ?",
        (teacher_id, import_id, version),
    ).fetchone()


def find_writeback_activity(teacher_id: int, course_id: str, activity_id: str):
    """Read the activity's frozen version and phase through its owning course."""
    return get_db().execute(
        """SELECT a.import_id, a.import_version, a.status
           FROM activities AS a
           JOIN classrooms AS cl ON cl.id = a.classroom_id
           JOIN courses AS c ON c.id = cl.course_id
           WHERE a.id = ? AND c.id = ? AND c.teacher_id = ?""",
        (activity_id, course_id, teacher_id),
    ).fetchone()


def create_import_preview(teacher_id: int, course_id: str, spreadsheet_id: str, sheet_id: int,
                          title: str, layout: list[dict], *, bind=None, generation: int | None = None) -> str:
    preview_id = uuid4().hex
    db = get_db()
    with db:
        db.execute("BEGIN IMMEDIATE")
        current_generation = source_generation(teacher_id, course_id, spreadsheet_id, sheet_id)
        if generation is not None and generation != current_generation:
            raise _stale_import_preview()
        db.execute(
            """INSERT INTO notes_import_previews
               (id, teacher_id, course_id, spreadsheet_id, sheet_id, title, layout, source_generation)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (preview_id, teacher_id, course_id, spreadsheet_id, sheet_id, title,
             json.dumps(layout, ensure_ascii=False), current_generation),
        )
        if bind is not None:
            bind(preview_id)
    return preview_id


def save_import(teacher_id: int, course_id: str, preview_id: str, *, guard=None) -> tuple[str, str]:
    db = get_db()
    with db:
        # Reserve the version number and consume the preview in the same transaction.
        db.execute("BEGIN IMMEDIATE")
        preview = db.execute(
            "SELECT * FROM notes_import_previews WHERE id = ? AND teacher_id = ? AND course_id = ?",
            (preview_id, teacher_id, course_id),
        ).fetchone()
        if preview is None:
            raise AppError("NOTES_PREVIEW_NOT_FOUND", "找不到可保存的講義預覽。", 404)
        if guard is not None:
            guard(preview_id)
        if preview["import_id"] is not None:
            return preview["import_id"], str(preview["import_version"])
        source = (teacher_id, course_id, preview["spreadsheet_id"], preview["sheet_id"])
        if preview["source_generation"] != source_generation(*source):
            raise _stale_import_preview()
        previous = _latest_selectable_source(*source)
        import_id = previous["import_id"] if previous else uuid4().hex
        version = previous["import_version"] + 1 if previous else 1
        db.execute(
            """INSERT INTO notes_versions
               (import_id, import_version, teacher_id, course_id, spreadsheet_id, sheet_id, title, layout)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (import_id, version, *source, preview["title"], preview["layout"]),
        )
        db.execute(
            "UPDATE notes_import_previews SET import_id = ?, import_version = ? WHERE id = ?",
            (import_id, version, preview_id),
        )
        return import_id, str(version)


def load_writeback(teacher_id: int, activity_id: str):
    return get_db().execute(
        "SELECT id, data, attempted FROM notes_writeback_plans WHERE teacher_id = ? AND activity_id = ?",
        (teacher_id, activity_id),
    ).fetchone()


def save_writeback(teacher_id: int, activity_id: str, plan: dict, attempted: bool) -> str:
    preview_id = uuid4().hex
    db = get_db()
    with db:
        db.execute(
            """INSERT INTO notes_writeback_plans (teacher_id, activity_id, id, data, attempted) VALUES (?, ?, ?, ?, ?)
               ON CONFLICT (teacher_id, activity_id) DO UPDATE
               SET id = excluded.id, data = excluded.data, attempted = excluded.attempted""",
            (teacher_id, activity_id, preview_id, json.dumps(plan, ensure_ascii=False), attempted),
        )
    return preview_id


def mark_writeback_attempted(teacher_id: int, activity_id: str) -> None:
    db = get_db()
    with db:
        db.execute(
            "UPDATE notes_writeback_plans SET attempted = 1 WHERE teacher_id = ? AND activity_id = ?",
            (teacher_id, activity_id),
        )


def update_writeback_plan(teacher_id: int, activity_id: str, plan: dict) -> None:
    db = get_db()
    with db:
        db.execute(
            "UPDATE notes_writeback_plans SET data = ? WHERE teacher_id = ? AND activity_id = ?",
            (json.dumps(plan, ensure_ascii=False), teacher_id, activity_id),
        )
