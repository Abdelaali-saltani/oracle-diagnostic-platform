"""Human approval workflow for corrective recommendations (Person 3).

Corrective recommendations are advisory only.  This module records the human
decision and *never* executes SQL: ``approvals.execution_performed`` and
``recommendations.automatic_execution`` stay permanently ``0`` (also enforced
by database CHECK constraints).

The ``{id}`` in ``/api/approvals/{id}/approve`` is the recommendation id, since
pending approvals do not have an approval row yet.
"""

from __future__ import annotations

import sqlite3
from typing import Any

from backend.database.sqlite_db import audit, fetch_all, fetch_one, get_connection
from backend.time_utils import utcnow_iso

DECISIONS = ("APPROVED", "REJECTED")

_RECOMMENDATION_SELECT = """
SELECT r.id, r.incident_id, r.kind, r.probable_cause, r.recommended_action,
       r.risk, r.risk_explanation, r.requires_approval, r.status,
       r.automatic_execution, r.created_at,
       i.incident_type, i.severity, i.fingerprint,
       i.status AS incident_status, i.description AS incident_description
FROM recommendations r
JOIN incidents i ON i.id = r.incident_id
"""


class ApprovalError(Exception):
    """Base class for approval-domain errors."""


class NotFound(ApprovalError):
    """Raised when a recommendation does not exist."""


class AlreadyDecided(ApprovalError):
    """Raised when a recommendation already has a human decision."""


class NotApprovable(ApprovalError):
    """Raised when a recommendation does not require approval."""


class ValidationError(ApprovalError):
    """Raised when a decision is missing required information."""


def _validate_paging(limit: int, offset: int) -> tuple[int, int]:
    try:
        limit = int(limit)
        offset = int(offset)
    except (TypeError, ValueError) as exc:
        raise ValueError("limit and offset must be integers") from exc
    if not 1 <= limit <= 1000:
        raise ValueError("limit must be between 1 and 1000")
    if offset < 0:
        raise ValueError("offset must be >= 0")
    return limit, offset


def list_pending_approvals(limit: int = 100, offset: int = 0) -> list[dict[str, Any]]:
    """Return corrective recommendations awaiting a human decision."""
    limit, offset = _validate_paging(limit, offset)
    return fetch_all(
        _RECOMMENDATION_SELECT
        + " WHERE r.requires_approval = 1 AND r.status = 'PENDING'"
        " ORDER BY r.created_at DESC, r.id DESC LIMIT ? OFFSET ?",
        (limit, offset),
    )


def list_decisions(limit: int = 100, offset: int = 0) -> list[dict[str, Any]]:
    """Return recorded human decisions, newest first."""
    limit, offset = _validate_paging(limit, offset)
    return fetch_all(
        "SELECT a.id AS approval_id, a.decision, a.decided_by, a.comment, "
        "a.decided_at, a.execution_performed, "
        "r.id AS recommendation_id, r.incident_id, r.kind, "
        "r.recommended_action, r.risk, "
        "i.incident_type, i.severity, i.fingerprint "
        "FROM approvals a "
        "JOIN recommendations r ON r.id = a.recommendation_id "
        "JOIN incidents i ON i.id = r.incident_id "
        "ORDER BY a.decided_at DESC, a.id DESC LIMIT ? OFFSET ?",
        (limit, offset),
    )


def get_approval(recommendation_id: int) -> dict[str, Any]:
    """Return a recommendation plus its decision (``None`` while pending)."""
    row = fetch_one(
        _RECOMMENDATION_SELECT + " WHERE r.id = ?", (int(recommendation_id),)
    )
    if row is None:
        raise NotFound(f"recommendation {recommendation_id} not found")

    decision = fetch_one(
        "SELECT id AS approval_id, decision, decided_by, comment, decided_at, "
        "execution_performed FROM approvals WHERE recommendation_id = ?",
        (int(recommendation_id),),
    )
    row["decision"] = decision
    row["decided"] = decision is not None
    row["pending"] = row["status"] == "PENDING"
    return row


def approve(
    recommendation_id: int, decided_by: str, comment: str = ""
) -> dict[str, Any]:
    """Record an approval decision; never executes the recommendation."""
    return _decide(recommendation_id, "APPROVED", decided_by, comment)


def reject(recommendation_id: int, decided_by: str, comment: str) -> dict[str, Any]:
    """Record a rejection decision.  A written reason is mandatory."""
    comment = (comment or "").strip()
    if not comment:
        raise ValidationError("A comment is required to reject a recommendation")
    return _decide(recommendation_id, "REJECTED", decided_by, comment)


def _decide(
    recommendation_id: int,
    decision: str,
    decided_by: str,
    comment: str = "",
) -> dict[str, Any]:
    decision = (decision or "").upper()
    if decision not in DECISIONS:
        raise ValueError(f"unsupported decision: {decision!r}")

    decided_by = (decided_by or "").strip()
    if not decided_by:
        raise ValidationError("decided_by is required")
    comment = (comment or "").strip()
    now = utcnow_iso()

    try:
        with get_connection() as conn:
            row = conn.execute(
                "SELECT id, status, requires_approval FROM recommendations "
                "WHERE id = ?",
                (int(recommendation_id),),
            ).fetchone()
            if row is None:
                raise NotFound(f"recommendation {recommendation_id} not found")

            if int(row["requires_approval"]) != 1:
                raise NotApprovable(
                    f"recommendation {recommendation_id} does not require approval"
                )

            existing = conn.execute(
                "SELECT id FROM approvals WHERE recommendation_id = ?",
                (int(recommendation_id),),
            ).fetchone()
            if existing is not None or row["status"] != "PENDING":
                raise AlreadyDecided(
                    f"recommendation {recommendation_id} already has a decision"
                )

            conn.execute(
                "INSERT INTO approvals("
                "recommendation_id, decision, decided_by, comment, decided_at, "
                "execution_performed) VALUES (?, ?, ?, ?, ?, 0)",
                (int(recommendation_id), decision, decided_by, comment, now),
            )
            conn.execute(
                "UPDATE recommendations SET status = ? WHERE id = ?",
                (decision, int(recommendation_id)),
            )
            audit(
                conn,
                decided_by,
                f"APPROVAL_{decision}",
                "recommendation",
                int(recommendation_id),
                {"decision": decision, "comment": comment},
            )
    except sqlite3.IntegrityError as exc:  # unique recommendation_id race
        raise AlreadyDecided(
            f"recommendation {recommendation_id} already has a decision"
        ) from exc

    return get_approval(recommendation_id)


# ----------------------------------------------------------------------
# Module-level convenience wrappers (mission function names)
# ----------------------------------------------------------------------
list_pending = list_pending_approvals
approve_recommendation = approve
reject_recommendation = reject
