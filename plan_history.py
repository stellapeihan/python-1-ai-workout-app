"""SQLite-backed, browser-scoped workout plan history."""

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Generator


RETENTION_DAYS = 90


@contextmanager
def _database(database_path: str) -> Generator[sqlite3.Connection, None, None]:
    Path(database_path).parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(database_path)
    connection.row_factory = sqlite3.Row
    try:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS plan_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                browser_id TEXT NOT NULL,
                created_at TEXT NOT NULL,
                event_type TEXT NOT NULL CHECK (event_type IN ('generated', 'adjusted')),
                plan_json TEXT NOT NULL
            )
            """
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS plan_history_browser_created "
            "ON plan_history (browser_id, created_at DESC)"
        )
        cutoff = (datetime.now(timezone.utc) - timedelta(days=RETENTION_DAYS)).isoformat(
            timespec="seconds"
        )
        connection.execute("DELETE FROM plan_history WHERE created_at < ?", (cutoff,))
        connection.commit()
        yield connection
        connection.commit()
    finally:
        connection.close()


def save_plan_history(
    database_path: str,
    browser_id: str,
    plan: dict,
    event_type: str = "generated",
) -> None:
    created_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    plan_json = json.dumps(plan, ensure_ascii=False)
    with _database(database_path) as connection:
        connection.execute(
            """
            INSERT INTO plan_history (browser_id, created_at, event_type, plan_json)
            VALUES (?, ?, ?, ?)
            """,
            (browser_id, created_at, event_type, plan_json),
        )


def get_plan_history(database_path: str, browser_id: str) -> list[dict]:
    with _database(database_path) as connection:
        rows = connection.execute(
            """
            SELECT id, created_at, event_type, plan_json
            FROM plan_history
            WHERE browser_id = ?
            ORDER BY created_at DESC, id DESC
            """,
            (browser_id,),
        ).fetchall()
    return [
        {
            "id": row["id"],
            "created_at": row["created_at"],
            "event_type": row["event_type"],
            "plan": json.loads(row["plan_json"]),
        }
        for row in rows
    ]


def delete_plan_history(database_path: str, browser_id: str) -> None:
    with _database(database_path) as connection:
        connection.execute("DELETE FROM plan_history WHERE browser_id = ?", (browser_id,))
