"""Diagnostic rules (Person 2)."""

from __future__ import annotations

from backend.diagnostics.rules.blocking_sessions import BlockingSessionsRule
from backend.diagnostics.rules.high_cpu import HighCpuRule
from backend.diagnostics.rules.invalid_objects import InvalidObjectsRule
from backend.diagnostics.rules.long_running_queries import LongRunningQueryRule
from backend.diagnostics.rules.tablespace_capacity import TablespaceCapacityRule

ALL_RULES = (
    HighCpuRule,
    TablespaceCapacityRule,
    InvalidObjectsRule,
    BlockingSessionsRule,
    LongRunningQueryRule,
)

__all__ = [
    "ALL_RULES",
    "BlockingSessionsRule",
    "HighCpuRule",
    "InvalidObjectsRule",
    "LongRunningQueryRule",
    "TablespaceCapacityRule",
]
