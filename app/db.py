"""SQLite persistence for jobs, actions, and operation events."""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Store:
    def __init__(self, path: Path):
        self.path = path
        self._lock = threading.Lock()
        path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA foreign_keys=ON")
        self._init()

    def _init(self) -> None:
        with self._lock:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS jobs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    workflow_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    status TEXT NOT NULL,
                    dry_run INTEGER NOT NULL DEFAULT 0,
                    started_at TEXT NOT NULL,
                    finished_at TEXT,
                    summary_json TEXT,
                    error TEXT
                );
                CREATE TABLE IF NOT EXISTS actions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    job_id INTEGER NOT NULL REFERENCES jobs(id),
                    kind TEXT NOT NULL,
                    arr TEXT,
                    media_title TEXT,
                    download_title TEXT,
                    download_id TEXT,
                    decision TEXT,
                    reason TEXT,
                    status TEXT NOT NULL,
                    started_at TEXT NOT NULL,
                    finished_at TEXT
                );
                CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    job_id INTEGER,
                    action_id INTEGER,
                    ts TEXT NOT NULL,
                    level TEXT NOT NULL,
                    message TEXT NOT NULL,
                    detail_json TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_actions_job ON actions(job_id);
                CREATE INDEX IF NOT EXISTS idx_events_job ON events(job_id);
                CREATE INDEX IF NOT EXISTS idx_events_action ON events(action_id);
                """
            )
            self._conn.commit()

    def create_job(self, workflow_id: str, title: str, dry_run: bool) -> int:
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO jobs (workflow_id, title, status, dry_run, started_at) VALUES (?, ?, ?, ?, ?)",
                (workflow_id, title, "running", int(dry_run), utc_now()),
            )
            self._conn.commit()
            return int(cur.lastrowid)

    def finish_job(self, job_id: int, status: str, summary: dict | None = None, error: str | None = None) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE jobs SET status=?, finished_at=?, summary_json=?, error=? WHERE id=?",
                (status, utc_now(), json.dumps(summary or {}), error, job_id),
            )
            self._conn.commit()

    def create_action(
        self,
        job_id: int,
        kind: str,
        arr: str | None = None,
        media_title: str | None = None,
        download_title: str | None = None,
        download_id: str | None = None,
    ) -> int:
        with self._lock:
            cur = self._conn.execute(
                """INSERT INTO actions
                   (job_id, kind, arr, media_title, download_title, download_id, status, started_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (job_id, kind, arr, media_title, download_title, download_id, "running", utc_now()),
            )
            self._conn.commit()
            return int(cur.lastrowid)

    def finish_action(self, action_id: int, kind: str, decision: str, reason: str, status: str = "done") -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE actions SET kind=?, decision=?, reason=?, status=?, finished_at=? WHERE id=?",
                (kind, decision, reason, status, utc_now(), action_id),
            )
            self._conn.commit()

    def add_event(
        self,
        message: str,
        *,
        job_id: int | None = None,
        action_id: int | None = None,
        level: str = "info",
        detail: Any = None,
    ) -> dict:
        ts = utc_now()
        payload = json.dumps(detail, default=str) if detail is not None else None
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO events (job_id, action_id, ts, level, message, detail_json) VALUES (?, ?, ?, ?, ?, ?)",
                (job_id, action_id, ts, level, message, payload),
            )
            self._conn.commit()
            event_id = int(cur.lastrowid)
        return {
            "id": event_id,
            "job_id": job_id,
            "action_id": action_id,
            "ts": ts,
            "level": level,
            "message": message,
            "detail": detail,
        }

    def job(self, job_id: int) -> dict | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        return self._job_row(row) if row else None

    def jobs(self, limit: int = 50) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM jobs ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        return [self._job_row(row) for row in rows]

    def current_job(self) -> dict | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM jobs WHERE status='running' ORDER BY id DESC LIMIT 1"
            ).fetchone()
        return self._job_row(row) if row else None

    def last_job(self) -> dict | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM jobs ORDER BY id DESC LIMIT 1").fetchone()
        return self._job_row(row) if row else None

    def actions_for_job(self, job_id: int) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM actions WHERE job_id=? ORDER BY id", (job_id,)
            ).fetchall()
        return [dict(row) for row in rows]

    def action(self, action_id: int) -> dict | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM actions WHERE id=?", (action_id,)).fetchone()
        return dict(row) if row else None

    def events_for_job(self, job_id: int, after_id: int = 0) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM events WHERE job_id=? AND id>? ORDER BY id",
                (job_id, after_id),
            ).fetchall()
        return [self._event_row(row) for row in rows]

    def events_for_action(self, action_id: int) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM events WHERE action_id=? ORDER BY id", (action_id,)
            ).fetchall()
        return [self._event_row(row) for row in rows]

    def recent_events(self, limit: int = 100) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM events ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        return [self._event_row(row) for row in reversed(rows)]

    @staticmethod
    def _job_row(row: sqlite3.Row) -> dict:
        data = dict(row)
        data["dry_run"] = bool(data.get("dry_run"))
        raw = data.pop("summary_json", None)
        try:
            data["summary"] = json.loads(raw) if raw else {}
        except json.JSONDecodeError:
            data["summary"] = {}
        return data

    @staticmethod
    def _event_row(row: sqlite3.Row) -> dict:
        data = dict(row)
        raw = data.pop("detail_json", None)
        try:
            data["detail"] = json.loads(raw) if raw else None
        except json.JSONDecodeError:
            data["detail"] = raw
        return data
