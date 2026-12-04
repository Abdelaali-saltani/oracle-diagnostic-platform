"""Person 2 diagnostic rules R1-R5."""

from backend.diagnostics.rules.blocking_sessions import BlockingSessionsRule
from backend.diagnostics.rules.high_cpu import HighCpuRule
from backend.diagnostics.rules.invalid_objects import InvalidObjectsRule
from backend.diagnostics.rules.long_running_queries import LongRunningQueryRule
from backend.diagnostics.rules.tablespace_capacity import TablespaceCapacityRule

__all__ = [
    "HighCpuRule",
    "TablespaceCapacityRule",
    "InvalidObjectsRule",
    "BlockingSessionsRule",
    "LongRunningQueryRule",
]
