"""SQLite persistence helper for the Person 3 application database.

Design rules enforced here:
* one short-lived connection per operation (never shared across threads);
* ``PRAGMA foreign_keys = ON`` and WAL journal mode on every connection;
* parameterized SQL only;
* commit on success, rollback on failure, always close;
* every important action can be appended to ``audit_logs``.
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator, Mapping, Sequence

from backend.settings import get_settings
from backend.time_utils import utcnow_iso

SCHEMA_PATH = Path(__file__).with_name("schema.sql")
CONNECTION_TIMEOUT_SECONDS = 10.0

Params = Sequence[Any] | Mapping[str, Any]


@dataclass(frozen=True)
class ExecuteResult:
    """Outcome of a single write statement."""

    lastrowid: int | None
    rowcount: int


def get_database_path() -> Path:
    """Return the configured SQLite file path, creating its directory."""
    path = Path(get_settings().sqlite_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


@contextmanager
def get_connection() -> Iterator[sqlite3.Connection]:
    """Yield a configured connection, commit on success, rollback on error."""
    path = get_database_path()
    conn = sqlite3.connect(str(path), timeout=CONNECTION_TIMEOUT_SECONDS)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA busy_timeout = 10000")
        conn.execute("PRAGMA journal_mode = WAL")
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


# Backwards/alternate name used by some roadmap snippets.
get_conn = get_connection


@contextmanager
def transaction() -> Iterator[sqlite3.Connection]:
    """Explicit transaction helper; same guarantees as :func:`get_connection`."""
    with get_connection() as conn:
        yield conn


def initialize_database() -> Path:
    """Create the data directory, execute ``schema.sql`` and return the path."""
    path = get_database_path()
    schema = SCHEMA_PATH.read_text(encoding="utf-8")
    with get_connection() as conn:
        conn.executescript(schema)
    return path


# Alternate name used by the roadmap.
init_db = initialize_database


def _as_dict(row: sqlite3.Row | None) -> dict | None:
    return dict(row) if row is not None else None


def fetch_one(sql: str, params: Params = ()) -> dict | None:
    """Run a parameterized SELECT and return the first row as a dict."""
    with get_connection() as conn:
        return _as_dict(conn.execute(sql, params).fetchone())


def fetch_all(sql: str, params: Params = ()) -> list[dict]:
    """Run a parameterized SELECT and return all rows as dicts."""
    with get_connection() as conn:
        return [dict(row) for row in conn.execute(sql, params).fetchall()]


def execute(sql: str, params: Params = ()) -> ExecuteResult:
    """Run one parameterized write statement and commit it."""
    with get_connection() as conn:
        cursor = conn.execute(sql, params)
        return ExecuteResult(lastrowid=cursor.lastrowid, rowcount=cursor.rowcount)


def insert_audit(
    conn: sqlite3.Connection,
    actor: str,
    action: str,
    entity_type: str | None = None,
    entity_id: int | None = None,
    details: Mapping[str, Any] | None = None,
    outcome: str = "SUCCESS",
) -> None:
    """Append an audit row using the caller's connection (same transaction)."""
    conn.execute(
        "INSERT INTO audit_logs"
        "(created_at, actor, action, entity_type, entity_id, details_json, outcome) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            utcnow_iso(),
            actor,
            action,
            entity_type,
            entity_id,
            json.dumps(details or {}, default=str),
            outcome,
        ),
    )


def audit(
    conn: sqlite3.Connection,
    actor: str,
    action: str,
    entity_type: str | None = None,
    entity_id: int | None = None,
    details: Mapping[str, Any] | None = None,
    outcome: str = "SUCCESS",
) -> None:
    """Public audit helper; writes within the caller's open transaction."""
    insert_audit(conn, actor, action, entity_type, entity_id, details, outcome)


def audit_action(
    actor: str,
    action: str,
    entity_type: str | None = None,
    entity_id: int | None = None,
    details: Mapping[str, Any] | None = None,
    outcome: str = "SUCCESS",
) -> None:
    """Convenience audit helper that opens and commits its own connection."""
    with get_connection() as conn:
        insert_audit(conn, actor, action, entity_type, entity_id, details, outcome)
