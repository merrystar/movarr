"""SQLite-backed item state store (movarr.db, WAL mode)."""

from __future__ import annotations

import json
import logging
import sqlite3
import time
import uuid
from pathlib import Path
from typing import Any

log = logging.getLogger("movarr")


class StateStore:
    """Persists tracked media items and move history in SQLite (WAL mode)."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.path), timeout=15)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS items (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    status TEXT NOT NULL,
                    category TEXT DEFAULT '',
                    suggested TEXT DEFAULT '',
                    locale TEXT DEFAULT '',
                    matched_title TEXT DEFAULT '',
                    tmdb_id INTEGER,
                    imdb_id TEXT DEFAULT '',
                    reason TEXT DEFAULT '',
                    reason_code TEXT DEFAULT '',
                    reason_params TEXT DEFAULT '{}',
                    message_id INTEGER,
                    src_path TEXT DEFAULT '',
                    dst_path TEXT DEFAULT '',
                    split TEXT DEFAULT '',
                    move_backend TEXT DEFAULT '',
                    created_at INTEGER NOT NULL,
                    updated_at INTEGER NOT NULL
                )
                """
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_items_name ON items(name)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_items_status ON items(status)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_items_updated ON items(updated_at DESC)")
            # Auto-migrate existing movarr.db files missing newer columns
            existing_cols = {
                str(r["name"]) for r in conn.execute("PRAGMA table_info(items)").fetchall()
            }
            if "imdb_id" not in existing_cols:
                conn.execute("ALTER TABLE items ADD COLUMN imdb_id TEXT DEFAULT ''")
            if "split" not in existing_cols:
                conn.execute("ALTER TABLE items ADD COLUMN split TEXT DEFAULT ''")
            if "move_backend" not in existing_cols:
                conn.execute("ALTER TABLE items ADD COLUMN move_backend TEXT DEFAULT ''")
            if "reason_code" not in existing_cols:
                conn.execute("ALTER TABLE items ADD COLUMN reason_code TEXT DEFAULT ''")
            if "reason_params" not in existing_cols:
                conn.execute("ALTER TABLE items ADD COLUMN reason_params TEXT DEFAULT '{}'")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS job_runs (
                    job_id TEXT PRIMARY KEY,
                    status TEXT NOT NULL,
                    dry_run INTEGER NOT NULL DEFAULT 0,
                    started_at TEXT,
                    finished_at TEXT,
                    duration_sec REAL,
                    progress_json TEXT NOT NULL DEFAULT '{}',
                    metrics_json TEXT NOT NULL DEFAULT '{}',
                    summary_json TEXT NOT NULL DEFAULT '{}',
                    error TEXT,
                    logs_json TEXT NOT NULL DEFAULT '[]',
                    updated_at INTEGER NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS auth (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    username TEXT NOT NULL,
                    password_hash TEXT NOT NULL,
                    session_secret TEXT NOT NULL,
                    updated_at INTEGER NOT NULL
                )
                """
            )

    def reload_if_changed(self) -> None:
        """No-op for SQLite (every read queries live WAL state)."""
        if not self.path.is_file():
            self._init_db()

    def save(self) -> None:
        """No-op for SQLite (writes commit immediately)."""

    def get_meta(self, key: str, default: str = "") -> str:
        with self._connect() as conn:
            row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
            return str(row["value"]) if row else default

    def set_meta(self, key: str, value: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)",
                (key, str(value)),
            )

    @property
    def initialized(self) -> bool:
        return self.get_meta("initialized") == "1"

    @initialized.setter
    def initialized(self, val: bool) -> None:
        self.set_meta("initialized", "1" if val else "0")

    @property
    def data(self) -> dict[str, Any]:
        """Backward-compatible snapshot dict view of SQLite state."""
        items = {row["id"]: dict(row) for row in self.list_items()}
        return {"initialized": self.initialized, "items": items}

    @staticmethod
    def new_id() -> str:
        return uuid.uuid4().hex

    @staticmethod
    def _row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
        if row is None:
            return None
        d = dict(row)
        return d

    def get(self, name: str) -> dict[str, Any] | None:
        """Return the latest active (non-moved) row for name, or the latest moved row if none."""
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT * FROM items
                WHERE name = ?
                ORDER BY CASE WHEN status != 'moved' THEN 0 ELSE 1 END, updated_at DESC, rowid DESC
                LIMIT 1
                """,
                (name,),
            ).fetchone()
            return self._row_to_dict(row)

    def get_active(self, name: str) -> dict[str, Any] | None:
        """Return the latest non-moved (Inbox/Queue) row for name, if any."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM items WHERE name = ? AND status != 'moved' ORDER BY updated_at DESC, rowid DESC LIMIT 1",
                (name,),
            ).fetchone()
            return self._row_to_dict(row)

    def get_moved(self, name: str, dst_path: str | None = None) -> dict[str, Any] | None:
        """Return a moved history row for name (optionally matching exact dst_path)."""
        with self._connect() as conn:
            if dst_path:
                row = conn.execute(
                    "SELECT * FROM items WHERE name = ? AND status = 'moved' AND dst_path = ? ORDER BY updated_at DESC, rowid DESC LIMIT 1",
                    (name, dst_path),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT * FROM items WHERE name = ? AND status = 'moved' ORDER BY updated_at DESC, rowid DESC LIMIT 1",
                    (name,),
                ).fetchone()
            return self._row_to_dict(row)

    def get_by_id(self, iid: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM items WHERE id = ?", (iid,)).fetchone()
            return self._row_to_dict(row)

    def delete_by_id(self, iid: str) -> bool:
        """Delete a tracked item record from SQLite without touching files on disk."""
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM items WHERE id = ?", (iid,))
            return cur.rowcount > 0

    def update_by_id(self, iid: str, **fields: Any) -> bool:
        """Update specific fields on an existing item row identified by id."""
        existing = self.get_by_id(iid)
        if not existing:
            return False
        self.set(str(existing["name"]), item_id=iid, **fields)
        return True

    def set(self, name: str, *, item_id: str | None = None, **fields: Any) -> str:
        now = int(time.time())
        existing: dict[str, Any] | None = None
        if item_id:
            existing = self.get_by_id(item_id)
            iid = item_id
        else:
            target_status = fields.get("status")
            if target_status == "moved":
                dst_raw = str(fields.get("dst_path") or "").strip()
                existing = self.get_moved(name, dst_path=dst_raw or None)
            else:
                existing = self.get_active(name)
            iid = str(existing["id"]) if existing else self.new_id()
        existing = existing or {}
        merged = {
            "id": iid,
            "name": name,
            "status": existing.get("status", "pending"),
            "category": existing.get("category", ""),
            "suggested": existing.get("suggested", ""),
            "locale": existing.get("locale", ""),
            "matched_title": existing.get("matched_title", ""),
            "tmdb_id": existing.get("tmdb_id"),
            "imdb_id": existing.get("imdb_id", ""),
            "reason": existing.get("reason", ""),
            "reason_code": existing.get("reason_code", ""),
            "reason_params": existing.get("reason_params", "{}") or "{}",
            "message_id": existing.get("message_id"),
            "src_path": existing.get("src_path", ""),
            "dst_path": existing.get("dst_path", ""),
            "split": existing.get("split") or "",
            "move_backend": existing.get("move_backend") or "",
            "created_at": existing.get("created_at", now),
            "updated_at": now,
        }
        # Reset stale structured reason when caller updates plain reason without a code
        if "reason" in fields and "reason_code" not in fields:
            merged["reason_code"] = ""
            merged["reason_params"] = "{}"
        for k, v in fields.items():
            if k in merged and k not in ("id", "name", "created_at"):
                if k == "reason_params":
                    if isinstance(v, dict):
                        merged[k] = json.dumps(v, ensure_ascii=False)
                    elif isinstance(v, str) and v.strip():
                        merged[k] = v
                    else:
                        merged[k] = "{}"
                else:
                    merged[k] = "" if (v is None and k not in ("tmdb_id", "message_id")) else v
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO items(
                    id, name, status, category, suggested, locale, matched_title,
                    tmdb_id, imdb_id, reason, reason_code, reason_params,
                    message_id, src_path, dst_path, split, move_backend, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    name=excluded.name,
                    status=excluded.status,
                    category=excluded.category,
                    suggested=excluded.suggested,
                    locale=excluded.locale,
                    matched_title=excluded.matched_title,
                    tmdb_id=excluded.tmdb_id,
                    imdb_id=excluded.imdb_id,
                    reason=excluded.reason,
                    reason_code=excluded.reason_code,
                    reason_params=excluded.reason_params,
                    message_id=excluded.message_id,
                    src_path=excluded.src_path,
                    dst_path=excluded.dst_path,
                    split=excluded.split,
                    move_backend=excluded.move_backend,
                    updated_at=excluded.updated_at
                """,
                (
                    merged["id"],
                    merged["name"],
                    merged["status"],
                    merged["category"],
                    merged["suggested"],
                    merged["locale"],
                    merged["matched_title"],
                    merged["tmdb_id"],
                    merged["imdb_id"],
                    merged["reason"],
                    merged["reason_code"],
                    merged["reason_params"],
                    merged["message_id"],
                    merged["src_path"],
                    merged["dst_path"],
                    merged["split"],
                    merged["move_backend"],
                    merged["created_at"],
                    merged["updated_at"],
                ),
            )
        return iid

    def list_items(self, status: str | None = None) -> list[dict[str, Any]]:
        with self._connect() as conn:
            if status and status != "all":
                rows = conn.execute(
                    "SELECT * FROM items WHERE status = ? ORDER BY updated_at DESC, LOWER(name) ASC",
                    (status,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM items ORDER BY updated_at DESC, LOWER(name) ASC"
                ).fetchall()
            return [dict(r) for r in rows]

    def remember_move_backend(self, iid: str, move_backend: str) -> None:
        """Backfill how an item was moved without touching updated_at (keeps History order)."""
        with self._connect() as conn:
            conn.execute("UPDATE items SET move_backend = ? WHERE id = ?", (move_backend, iid))

    def list_split_items(self) -> list[dict[str, Any]]:
        """Return every item that belongs to a split mixed pack."""
        with self._connect() as conn:
            return [dict(r) for r in conn.execute("SELECT * FROM items WHERE split != '' ORDER BY rowid")]

    def counts(self) -> dict[str, int]:
        out: dict[str, int] = {
            "moved": 0,
            "pending": 0,
            "ignored": 0,
            "skipped": 0,
            "existing_skipped": 0,
        }
        with self._connect() as conn:
            for row in conn.execute("SELECT status, COUNT(*) AS cnt FROM items GROUP BY status"):
                out[str(row["status"])] = int(row["cnt"])
        return out

    def total_count(self) -> int:
        with self._connect() as conn:
            return int(conn.execute("SELECT COUNT(*) FROM items").fetchone()[0])

    def prune_missing(self, present_names: set[str]) -> list[dict[str, Any]]:
        """Remove non-moved entries whose source files disappeared from INBOX_DIR (moved history is preserved)."""
        if not present_names:
            return []
        removed: list[dict[str, Any]] = []
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM items WHERE status != 'moved'").fetchall()
            for r in rows:
                if r["name"] not in present_names:
                    removed.append(dict(r))
            if removed:
                conn.executemany("DELETE FROM items WHERE id = ?", [(x["id"],) for x in removed])
        return removed

    def save_job_run(self, job_id: str, record: dict[str, Any]) -> None:
        """Persist the latest run state, results, and structured logs for a job."""
        now = int(time.time())
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO job_runs(
                    job_id, status, dry_run, started_at, finished_at, duration_sec,
                    progress_json, metrics_json, summary_json, error, logs_json, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(job_id) DO UPDATE SET
                    status=excluded.status,
                    dry_run=excluded.dry_run,
                    started_at=excluded.started_at,
                    finished_at=excluded.finished_at,
                    duration_sec=excluded.duration_sec,
                    progress_json=excluded.progress_json,
                    metrics_json=excluded.metrics_json,
                    summary_json=excluded.summary_json,
                    error=excluded.error,
                    logs_json=excluded.logs_json,
                    updated_at=excluded.updated_at
                """,
                (
                    job_id,
                    str(record.get("status", "idle")),
                    1 if record.get("dry_run") else 0,
                    record.get("started_at"),
                    record.get("finished_at"),
                    record.get("duration_sec"),
                    json.dumps(record.get("progress") or {}, ensure_ascii=False),
                    json.dumps(record.get("metrics") or {}, ensure_ascii=False),
                    json.dumps(record.get("summary") or {}, ensure_ascii=False),
                    record.get("error"),
                    json.dumps(record.get("logs") or [], ensure_ascii=False),
                    now,
                ),
            )

    def get_job_run(self, job_id: str) -> dict[str, Any] | None:
        """Load the latest persisted run state for a job, if any."""
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM job_runs WHERE job_id = ?", (job_id,)).fetchone()
            if not row:
                return None
            return {
                "job_id": str(row["job_id"]),
                "status": str(row["status"]),
                "dry_run": bool(row["dry_run"]),
                "started_at": row["started_at"],
                "finished_at": row["finished_at"],
                "duration_sec": row["duration_sec"],
                "progress": json.loads(row["progress_json"] or "{}"),
                "metrics": json.loads(row["metrics_json"] or "{}"),
                "summary": json.loads(row["summary_json"] or "{}"),
                "error": row["error"],
                "logs": json.loads(row["logs_json"] or "[]"),
            }

    def get_auth(self) -> dict[str, str] | None:
        """Return stored WebUI admin credentials and session signing key, or None."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT username, password_hash, session_secret FROM auth WHERE id = 1"
            ).fetchone()
            if not row:
                return None
            return {
                "username": str(row["username"]),
                "password_hash": str(row["password_hash"]),
                "session_secret": str(row["session_secret"]),
            }

    def save_auth(self, username: str, password_hash: str, session_secret: str) -> None:
        """Persist WebUI admin credentials and session signing key in SQLite."""
        now = int(time.time())
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO auth(id, username, password_hash, session_secret, updated_at)
                VALUES (1, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    username=excluded.username,
                    password_hash=excluded.password_hash,
                    session_secret=excluded.session_secret,
                    updated_at=excluded.updated_at
                """,
                (username, password_hash, session_secret, now),
            )
