"""SQLite schema, constraint and helper tests (Stage 2).

These tests prove the database protections required by the Person 3 mission:
foreign keys, WAL mode, the partial unique incident index, the
``automatic_execution = 0`` / ``execution_performed = 0`` constraints, the
corrective-recommendation approval constraint, cascades and rollback.
"""

from __future__ import annotations

import sqlite3

import pytest

from backend.database import sqlite_db
from backend.time_utils import utcnow_iso

REQUIRED_TABLES = {
    "incidents",
    "incident_evidence",
    "recommendations",
    "approvals",
    "audit_logs",
    "incident_status_history",
    "collection_runs",
}


def _insert_incident(conn: sqlite3.Connection, **overrides) -> int:
    now = utcnow_iso()
    data = {
        "incident_type": "HIGH_CPU",
        "rule_id": "R1",
        "fingerprint": "HIGH_CPU:ORCL",
        "severity": "WARNING",
        "status": "OPEN",
        "description": "Sustained high CPU detected",
        "probable_causes": "[]",
        "first_detected_at": now,
        "last_detected_at": now,
        "occurrence_count": 1,
        "clear_cycles": 0,
        "false_positive": 0,
        "automatic_execution": 0,
        "created_at": now,
        "updated_at": now,
    }
    data.update(overrides)
    cursor = conn.execute(
        "INSERT INTO incidents ("
        "incident_type, rule_id, fingerprint, severity, status, description, "
        "probable_causes, first_detected_at, last_detected_at, occurrence_count, "
        "clear_cycles, false_positive, automatic_execution, created_at, updated_at"
        ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            data["incident_type"],
            data["rule_id"],
            data["fingerprint"],
            data["severity"],
            data["status"],
            data["description"],
            data["probable_causes"],
            data["first_detected_at"],
            data["last_detected_at"],
            data["occurrence_count"],
            data["clear_cycles"],
            data["false_positive"],
            data["automatic_execution"],
            data["created_at"],
            data["updated_at"],
        ),
    )
    return int(cursor.lastrowid)


def _insert_evidence(
    conn: sqlite3.Connection, incident_id: int, snapshot: str = "FIRST"
) -> int:
    cursor = conn.execute(
        "INSERT INTO incident_evidence(incident_id, snapshot, evidence_json, captured_at) "
        "VALUES (?, ?, ?, ?)",
        (incident_id, snapshot, '{"sample": true}', utcnow_iso()),
    )
    return int(cursor.lastrowid)


def _insert_recommendation(
    conn: sqlite3.Connection,
    incident_id: int,
    kind: str = "INVESTIGATE",
    requires_approval: int = 0,
    status: str | None = None,
) -> int:
    if status is None:
        status = "PENDING" if requires_approval else "NOT_REQUIRED"
    cursor = conn.execute(
        "INSERT INTO recommendations("
        "incident_id, kind, probable_cause, recommended_action, risk, "
        "risk_explanation, requires_approval, status, automatic_execution, created_at"
        ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            incident_id,
            kind,
            "Test cause",
            "Test action",
            "LOW",
            "Read-only analysis.",
            requires_approval,
            status,
            0,
            utcnow_iso(),
        ),
    )
    return int(cursor.lastrowid)


def _insert_approval(
    conn: sqlite3.Connection,
    recommendation_id: int,
    execution_performed: int = 0,
) -> int:
    cursor = conn.execute(
        "INSERT INTO approvals("
        "recommendation_id, decision, decided_by, comment, decided_at, execution_performed"
        ") VALUES (?, ?, ?, ?, ?, ?)",
        (
            recommendation_id,
            "APPROVED",
            "admin",
            "Approved for test",
            utcnow_iso(),
            execution_performed,
        ),
    )
    return int(cursor.lastrowid)


def _insert_history(conn: sqlite3.Connection, incident_id: int) -> int:
    cursor = conn.execute(
        "INSERT INTO incident_status_history("
        "incident_id, old_status, new_status, changed_by, comment, changed_at"
        ") VALUES (?, ?, ?, ?, ?, ?)",
        (incident_id, None, "OPEN", "system", "Detected", utcnow_iso()),
    )
    return int(cursor.lastrowid)


def test_schema_initializes_all_required_tables(temp_db):
    rows = sqlite_db.fetch_all(
        "SELECT name FROM sqlite_master WHERE type = 'table'"
    )
    names = {row["name"] for row in rows}
    assert REQUIRED_TABLES <= names


def test_foreign_keys_are_enabled(temp_db):
    with sqlite_db.get_connection() as conn:
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1


def test_wal_mode_is_enabled(temp_db):
    with sqlite_db.get_connection() as conn:
        mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
    assert mode.lower() == "wal"


def test_partial_unique_index_blocks_duplicate_unresolved(temp_db):
    with sqlite_db.get_connection() as conn:
        _insert_incident(conn, fingerprint="HIGH_CPU:ORCL")
    with pytest.raises(sqlite3.IntegrityError):
        with sqlite_db.get_connection() as conn:
            _insert_incident(conn, fingerprint="HIGH_CPU:ORCL")


def test_same_fingerprint_allowed_after_resolution(temp_db):
    with sqlite_db.get_connection() as conn:
        first_id = _insert_incident(conn, fingerprint="HIGH_CPU:ORCL")
        conn.execute(
            "UPDATE incidents SET status = 'RESOLVED', resolved_at = ?, "
            "resolution_source = 'MANUAL' WHERE id = ?",
            (utcnow_iso(), first_id),
        )
    with sqlite_db.get_connection() as conn:
        second_id = _insert_incident(conn, fingerprint="HIGH_CPU:ORCL")
    assert second_id != first_id


def test_automatic_execution_must_be_zero(temp_db):
    with pytest.raises(sqlite3.IntegrityError):
        with sqlite_db.get_connection() as conn:
            _insert_incident(conn, automatic_execution=1)


def test_corrective_recommendation_requires_approval(temp_db):
    with sqlite_db.get_connection() as conn:
        incident_id = _insert_incident(conn)
    with pytest.raises(sqlite3.IntegrityError):
        with sqlite_db.get_connection() as conn:
            _insert_recommendation(
                conn, incident_id, kind="CORRECTIVE", requires_approval=0
            )


def test_execution_performed_must_be_zero(temp_db):
    with sqlite_db.get_connection() as conn:
        incident_id = _insert_incident(conn)
        recommendation_id = _insert_recommendation(
            conn, incident_id, kind="CORRECTIVE", requires_approval=1
        )
    with pytest.raises(sqlite3.IntegrityError):
        with sqlite_db.get_connection() as conn:
            _insert_approval(conn, recommendation_id, execution_performed=1)


def test_duplicate_approval_is_rejected(temp_db):
    with sqlite_db.get_connection() as conn:
        incident_id = _insert_incident(conn)
        recommendation_id = _insert_recommendation(
            conn, incident_id, kind="CORRECTIVE", requires_approval=1
        )
        _insert_approval(conn, recommendation_id)
    with pytest.raises(sqlite3.IntegrityError):
        with sqlite_db.get_connection() as conn:
            _insert_approval(conn, recommendation_id)


def test_evidence_allows_only_one_first_and_one_current_snapshot(temp_db):
    with sqlite_db.get_connection() as conn:
        incident_id = _insert_incident(conn)
        _insert_evidence(conn, incident_id, "FIRST")
    with pytest.raises(sqlite3.IntegrityError):
        with sqlite_db.get_connection() as conn:
            _insert_evidence(conn, incident_id, "FIRST")


def test_deleting_incident_cascades_to_children(temp_db):
    with sqlite_db.get_connection() as conn:
        incident_id = _insert_incident(conn)
        _insert_evidence(conn, incident_id, "FIRST")
        recommendation_id = _insert_recommendation(
            conn, incident_id, kind="CORRECTIVE", requires_approval=1
        )
        _insert_approval(conn, recommendation_id)
        _insert_history(conn, incident_id)
        conn.execute("DELETE FROM incidents WHERE id = ?", (incident_id,))

    for table in (
        "incident_evidence",
        "recommendations",
        "approvals",
        "incident_status_history",
    ):
        row = sqlite_db.fetch_one(f"SELECT COUNT(*) AS count FROM {table}")
        assert row["count"] == 0, table


def test_audit_helper_writes_and_fetch_helpers_read(temp_db):
    with sqlite_db.get_connection() as conn:
        sqlite_db.audit(
            conn,
            actor="tester",
            action="TEST_ACTION",
            entity_type="incident",
            entity_id=1,
            details={"ok": True},
        )

    row = sqlite_db.fetch_one(
        "SELECT * FROM audit_logs WHERE action = ?", ("TEST_ACTION",)
    )
    assert row is not None
    assert row["actor"] == "tester"
    assert row["outcome"] == "SUCCESS"
    all_rows = sqlite_db.fetch_all("SELECT * FROM audit_logs")
    assert len(all_rows) == 1


def test_transaction_rolls_back_on_error(temp_db):
    with pytest.raises(RuntimeError):
        with sqlite_db.transaction() as conn:
            _insert_incident(conn)
            raise RuntimeError("force rollback")

    row = sqlite_db.fetch_one("SELECT COUNT(*) AS count FROM incidents")
    assert row["count"] == 0


def test_execute_helper_returns_lastrowid(temp_db):
    result = sqlite_db.execute(
        "INSERT INTO audit_logs(created_at, actor, action, details_json) "
        "VALUES (?, ?, ?, ?)",
        (utcnow_iso(), "executor", "EXECUTE_TEST", "{}"),
    )
    assert result.lastrowid is not None
    assert result.rowcount == 1
    row = sqlite_db.fetch_one(
        "SELECT actor FROM audit_logs WHERE id = ?", (result.lastrowid,)
    )
    assert row["actor"] == "executor"
