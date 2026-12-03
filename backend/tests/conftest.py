"""Shared pytest fixtures for the Person 3 application layer.

Every test runs against a temporary SQLite database.  No test depends on the
runtime ``data/incidents.db`` file and no test requires a live Oracle
connection.
"""

from __future__ import annotations

import pytest

from backend.database import sqlite_db


@pytest.fixture
def temp_db(tmp_path, monkeypatch):
    """Point SQLITE_PATH at a temporary file and initialize the schema."""
    db_path = tmp_path / "incidents.db"
    monkeypatch.setenv("SQLITE_PATH", str(db_path))
    sqlite_db.initialize_database()
    return db_path
