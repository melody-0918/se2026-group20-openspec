"""Low-level SQL helpers for the anonymous discussion wall (SpecKit 016).

This module depends only on sqlite3/json so that activities.py and quiz.py
can use it without importing quiz.py or discussion.py (no import cycles).
"""

from __future__ import annotations

import json
import sqlite3


def current_version(connection: sqlite3.Connection, classroom_id: str) -> int:
    row = connection.execute(
        "SELECT version FROM classroom_discussions WHERE classroom_id = ?", (classroom_id,)
    ).fetchone()
    return row[0] if row else 0


def close_in_transaction(connection: sqlite3.Connection, classroom_id: str) -> bool:
    """Close an open wall inside the caller's transaction; return whether it was open.

    The version only increases when the wall was open, so a tab whose view of
    the wall is still accurate is not rejected as stale.
    """
    if not connection.in_transaction:
        raise RuntimeError("close_in_transaction requires an active caller-owned transaction")
    cursor = connection.execute(
        """UPDATE classroom_discussions
           SET status = 'closed', version = version + 1, activity_id = NULL, question_id = NULL,
               payload_json = NULL, closed_at = CURRENT_TIMESTAMP
           WHERE classroom_id = ? AND status = 'open'""",
        (classroom_id,),
    )
    if cursor.rowcount:
        connection.execute("DELETE FROM classroom_discussion_cards WHERE classroom_id = ?", (classroom_id,))
        return True
    return False


def effective_wall(connection: sqlite3.Connection, classroom_id: str) -> tuple[int, dict | None]:
    """Return (version, payload) where payload is None unless the wall is effectively open.

    Effectively open means: stored status is open, the classroom is open, and
    the classroom has no preparing or active activity (read-time safeguard).
    """
    row = connection.execute(
        """SELECT d.version, d.status, d.payload_json, cl.status AS classroom_status,
                  EXISTS(SELECT 1 FROM activities a WHERE a.classroom_id = d.classroom_id
                         AND a.status IN ('preparing', 'active')) AS has_unfinished
           FROM classroom_discussions d JOIN classrooms cl ON cl.id = d.classroom_id
           WHERE d.classroom_id = ?""",
        (classroom_id,),
    ).fetchone()
    if row is None:
        return 0, None
    if (row["status"] != "open" or row["classroom_status"] != "open"
            or row["has_unfinished"] or not row["payload_json"]):
        return row["version"], None
    return row["version"], json.loads(row["payload_json"])
