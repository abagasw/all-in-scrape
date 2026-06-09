from __future__ import annotations

import json
import sqlite3
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def current_month() -> str:
    return date.today().strftime("%Y-%m")


class Store:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.init()

    def connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.db_path)
        connection.row_factory = sqlite3.Row
        return connection

    def init(self) -> None:
        with self.connect() as db:
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS tokens (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    token TEXT NOT NULL,
                    active INTEGER NOT NULL DEFAULT 1,
                    daily_run_limit INTEGER NOT NULL DEFAULT 20,
                    runs_today INTEGER NOT NULL DEFAULT 0,
                    monthly_credit_limit REAL NOT NULL DEFAULT 5.0,
                    credit_used_month REAL NOT NULL DEFAULT 0.0,
                    credit_month TEXT NOT NULL DEFAULT '',
                    run_day TEXT NOT NULL DEFAULT '',
                    notes TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS jobs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    connector_key TEXT NOT NULL,
                    actor_id TEXT NOT NULL,
                    token_id INTEGER,
                    status TEXT NOT NULL,
                    input_json TEXT NOT NULL,
                    session_id TEXT NOT NULL DEFAULT '',
                    estimated_cost REAL NOT NULL DEFAULT 0.0,
                    output_path TEXT,
                    manifest_path TEXT,
                    extracted_urls_path TEXT,
                    apify_run_id TEXT,
                    result_count INTEGER NOT NULL DEFAULT 0,
                    error TEXT,
                    created_at TEXT NOT NULL,
                    started_at TEXT,
                    finished_at TEXT
                );
                """
            )
            self._ensure_column(db, "tokens", "monthly_credit_limit", "REAL NOT NULL DEFAULT 5.0")
            self._ensure_column(db, "tokens", "credit_used_month", "REAL NOT NULL DEFAULT 0.0")
            self._ensure_column(db, "tokens", "credit_month", "TEXT NOT NULL DEFAULT ''")
            self._migrate_daily_credit_columns(db)
            self._ensure_column(db, "jobs", "estimated_cost", "REAL NOT NULL DEFAULT 0.0")
            self._ensure_column(db, "jobs", "extracted_urls_path", "TEXT")

    def _ensure_column(self, db: sqlite3.Connection, table: str, column: str, definition: str) -> None:
        columns = {row["name"] for row in db.execute(f"PRAGMA table_info({table})").fetchall()}
        if column not in columns:
            db.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")

    def _migrate_daily_credit_columns(self, db: sqlite3.Connection) -> None:
        columns = {row["name"] for row in db.execute("PRAGMA table_info(tokens)").fetchall()}
        if "daily_credit_limit" in columns:
            db.execute(
                """
                UPDATE tokens
                SET monthly_credit_limit = daily_credit_limit
                WHERE monthly_credit_limit = 5.0
                """
            )
        if "credit_used_today" in columns:
            db.execute(
                """
                UPDATE tokens
                SET credit_used_month = credit_used_today,
                    credit_month = CASE WHEN credit_month = '' THEN ? ELSE credit_month END
                WHERE credit_used_month = 0.0
                """,
                (current_month(),),
            )

    def add_token(
        self,
        name: str,
        token: str,
        daily_run_limit: int,
        monthly_credit_limit: float = 5.0,
        notes: str = "",
    ) -> int:
        with self.connect() as db:
            cursor = db.execute(
                """
                INSERT INTO tokens (
                    name, token, daily_run_limit, monthly_credit_limit, credit_month, notes, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (name, token, daily_run_limit, monthly_credit_limit, current_month(), notes, utc_now()),
            )
            return int(cursor.lastrowid)

    def tokens(self) -> list[dict[str, Any]]:
        with self.connect() as db:
            rows = db.execute("SELECT * FROM tokens ORDER BY id DESC").fetchall()
        return [self._mask_token(dict(row)) for row in rows]

    def token_for_run(self, estimated_cost: float = 0.0) -> dict[str, Any] | None:
        today = date.today().isoformat()
        month = current_month()
        with self.connect() as db:
            db.execute(
                """
                UPDATE tokens SET runs_today = 0, run_day = ?
                WHERE run_day != ?
                """,
                (today, today),
            )
            db.execute(
                """
                UPDATE tokens
                SET credit_used_month = 0.0, credit_month = ?
                WHERE credit_month != ?
                """,
                (month, month),
            )
            rows = db.execute(
                """
                SELECT * FROM tokens
                WHERE active = 1
                  AND runs_today < daily_run_limit
                  AND credit_used_month + ? <= monthly_credit_limit
                ORDER BY credit_used_month ASC, runs_today ASC, id ASC
                """,
                (estimated_cost,),
            ).fetchall()
            return dict(rows[0]) if rows else None

    def mark_token_used(self, token_id: int, estimated_cost: float = 0.0) -> None:
        today = date.today().isoformat()
        month = current_month()
        with self.connect() as db:
            db.execute(
                """
                UPDATE tokens
                SET runs_today = CASE WHEN run_day = ? THEN runs_today + 1 ELSE 1 END,
                    run_day = ?,
                    credit_used_month = CASE WHEN credit_month = ? THEN credit_used_month + ? ELSE ? END,
                    credit_month = ?
                WHERE id = ?
                """,
                (today, today, month, estimated_cost, estimated_cost, month, token_id),
            )

    def update_token(
        self,
        token_id: int,
        *,
        name: str,
        daily_run_limit: int,
        monthly_credit_limit: float,
        notes: str = "",
    ) -> None:
        with self.connect() as db:
            db.execute(
                """
                UPDATE tokens
                SET name = ?, daily_run_limit = ?, monthly_credit_limit = ?, notes = ?
                WHERE id = ?
                """,
                (name, daily_run_limit, monthly_credit_limit, notes, token_id),
            )

    def set_token_active(self, token_id: int, active: bool) -> None:
        with self.connect() as db:
            db.execute("UPDATE tokens SET active = ? WHERE id = ?", (1 if active else 0, token_id))

    def reset_token_usage(self, token_id: int) -> None:
        today = date.today().isoformat()
        month = current_month()
        with self.connect() as db:
            db.execute(
                """
                UPDATE tokens
                SET runs_today = 0, credit_used_month = 0.0, run_day = ?, credit_month = ?
                WHERE id = ?
                """,
                (today, month, token_id),
            )

    def delete_token(self, token_id: int) -> None:
        with self.connect() as db:
            db.execute("DELETE FROM tokens WHERE id = ?", (token_id,))

    def create_job(
        self,
        connector_key: str,
        actor_id: str,
        input_payload: dict[str, Any],
        session_id: str = "",
        estimated_cost: float = 0.0,
    ) -> int:
        with self.connect() as db:
            cursor = db.execute(
                """
                INSERT INTO jobs (
                    connector_key, actor_id, status, input_json, session_id, estimated_cost, created_at
                )
                VALUES (?, ?, 'queued', ?, ?, ?, ?)
                """,
                (
                    connector_key,
                    actor_id,
                    json.dumps(input_payload, ensure_ascii=False),
                    session_id,
                    estimated_cost,
                    utc_now(),
                ),
            )
            return int(cursor.lastrowid)

    def update_job(self, job_id: int, **fields: Any) -> None:
        if not fields:
            return
        assignments = ", ".join(f"{key} = ?" for key in fields.keys())
        values = [*fields.values(), job_id]
        with self.connect() as db:
            db.execute(f"UPDATE jobs SET {assignments} WHERE id = ?", values)

    def get_job(self, job_id: int) -> dict[str, Any] | None:
        with self.connect() as db:
            row = db.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        return dict(row) if row else None

    def get_token(self, token_id: int) -> dict[str, Any] | None:
        with self.connect() as db:
            row = db.execute("SELECT * FROM tokens WHERE id = ?", (token_id,)).fetchone()
        return self._mask_token(dict(row)) if row else None

    def jobs(self, limit: int = 50) -> list[dict[str, Any]]:
        with self.connect() as db:
            rows = db.execute(
                "SELECT * FROM jobs ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(row) for row in rows]

    def _mask_token(self, row: dict[str, Any]) -> dict[str, Any]:
        token = row.get("token") or ""
        row["token_masked"] = f"{token[:10]}...{token[-4:]}" if len(token) > 16 else "***"
        row.pop("token", None)
        return row
