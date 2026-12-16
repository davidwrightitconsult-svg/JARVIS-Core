"""
Approval queue for ENSOBlue actions.

Claude can only *propose* an APPROVAL skill; the proposal is stored here as
'pending'. It runs when the owner approves it (POST /api/ensoblue/pending/{id}/approve,
which needs JARVIS_API_TOKEN) and is never run twice. Proposals not decided
within EXPIRY_HOURS expire.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

EXPIRY_HOURS = 24
# unknown: ENSOBlue did not answer in time, so the action may or may not have happened
STATUSES = ("pending", "done", "failed", "unknown", "rejected", "expired")


class PendingError(RuntimeError):
    pass


def _now() -> datetime:
    return datetime.now(timezone.utc)


class PendingActions:
    def __init__(self, db_path: Path | str, clock: Callable[[], datetime] = _now):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._clock = clock
        self._lock = threading.Lock()  # one decision at a time: an action can't run twice
        with self._conn() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS ensoblue_pending (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    skill TEXT NOT NULL,
                    params TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    reason TEXT NOT NULL DEFAULT '',
                    requested_by TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'pending',
                    decided_at TEXT,
                    result TEXT,
                    error TEXT
                )
            """)

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    @staticmethod
    def _view(row: sqlite3.Row) -> dict:
        item = dict(row)
        item["params"] = json.loads(item["params"])
        item["result"] = json.loads(item["result"]) if item["result"] else None
        return item

    def _expire_old(self, conn: sqlite3.Connection) -> None:
        cutoff = (self._clock() - timedelta(hours=EXPIRY_HOURS)).isoformat()
        conn.execute("UPDATE ensoblue_pending SET status = 'expired', decided_at = ? "
                     "WHERE status = 'pending' AND created_at < ?", (self._clock().isoformat(), cutoff))

    def add(self, skill: str, params: dict, summary: str, reason: str = "", requested_by: str = "") -> dict:
        with self._conn() as conn:
            cur = conn.execute(
                "INSERT INTO ensoblue_pending (created_at, skill, params, summary, reason, requested_by) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (self._clock().isoformat(), skill, json.dumps(params), summary[:300], reason[:500], requested_by[:64]))
            row = conn.execute("SELECT * FROM ensoblue_pending WHERE id = ?", (cur.lastrowid,)).fetchone()
        return self._view(row)

    def get(self, action_id: int) -> dict | None:
        with self._conn() as conn:
            self._expire_old(conn)
            row = conn.execute("SELECT * FROM ensoblue_pending WHERE id = ?", (action_id,)).fetchone()
        return self._view(row) if row else None

    def list(self, status: str | None = None, limit: int = 50) -> list[dict]:
        if status is not None and status not in STATUSES:
            raise PendingError(f"status must be one of {', '.join(STATUSES)}")
        with self._conn() as conn:
            self._expire_old(conn)
            if status:
                rows = conn.execute("SELECT * FROM ensoblue_pending WHERE status = ? ORDER BY id DESC LIMIT ?",
                                    (status, limit)).fetchall()
            else:
                rows = conn.execute("SELECT * FROM ensoblue_pending ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [self._view(r) for r in rows]

    def count_pending(self) -> int:
        with self._conn() as conn:
            self._expire_old(conn)
            return conn.execute("SELECT count(*) FROM ensoblue_pending WHERE status = 'pending'").fetchone()[0]

    def decide(self, action_id: int, approve: bool, execute: Callable[[str, dict], Any]) -> dict:
        """Approve (run it) or reject a pending action. Raises PendingError if it isn't pending."""
        with self._lock:
            item = self.get(action_id)
            if item is None:
                raise PendingError(f"No action #{action_id}")
            if item["status"] != "pending":
                raise PendingError(f"Action #{action_id} is already {item['status']}")
            stamp = self._clock().isoformat()
            if not approve:
                status, result, error = "rejected", None, None
            else:
                try:
                    status, result, error = "done", execute(item["skill"], item["params"]), None
                except Exception as exc:  # recorded and shown to the owner
                    status = "unknown" if getattr(exc, "timed_out", False) else "failed"
                    result, error = None, str(exc)[:500]
            with self._conn() as conn:
                conn.execute("UPDATE ensoblue_pending SET status = ?, decided_at = ?, result = ?, error = ? "
                             "WHERE id = ?",
                             (status, stamp, json.dumps(result, default=str) if result is not None else None,
                              error, action_id))
            return self.get(action_id)
