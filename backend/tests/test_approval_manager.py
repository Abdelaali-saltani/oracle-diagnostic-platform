"""Approval workflow tests (Stage 4)."""

from __future__ import annotations

from dataclasses import dataclass, field

import pytest

from backend.approvals import approval_manager
from backend.approvals.approval_manager import (
    AlreadyDecided,
    NotApprovable,
    NotFound,
    ValidationError,
    approve,
    get_approval,
    list_decisions,
    list_pending_approvals,
    reject,
)
from backend.database import sqlite_db
from backend.incidents.incident_manager import IncidentManager


@dataclass
class FakeRecommendation:
    kind: str = "INVESTIGATE"
    probable_causes: tuple[str, ...] = ("Test cause",)
    recommended_action: str = "Inspect the execution plan."
    risk: str = "LOW"
    risk_explanation: str = "Read-only analysis."
    requires_approval: bool = False
    automatic_execution: bool = False


@dataclass
class FakeFinding:
    incident_type: str = "HIGH_CPU"
    severity: str = "WARNING"
    description: str = "Sustained high CPU."
    evidence: dict = field(default_factory=lambda: {"samples": [90, 92]})
    probable_causes: list = field(default_factory=lambda: ["Expensive SQL"])
    recommendations: list = field(default_factory=list)
    automatic_execution: bool = False
    rule_id: str = "R1"
    fingerprint: str = "HIGH_CPU:ORCL"
    detected_at: str = "2026-01-01T00:00:00+00:00"


def _recommendations() -> list[FakeRecommendation]:
    return [
        FakeRecommendation(),
        FakeRecommendation(
            kind="CORRECTIVE",
            recommended_action="Tune the top CPU statement in a change window.",
            risk="MEDIUM",
            risk_explanation="Plan changes can affect other queries.",
            requires_approval=True,
        ),
    ]


def _make_incident(fingerprint: str = "HIGH_CPU:ORCL") -> tuple[int, int, int]:
    manager = IncidentManager()
    incident_id = manager.process_finding(
        FakeFinding(fingerprint=fingerprint, recommendations=_recommendations())
    )
    recommendations = manager.get_incident(incident_id)["recommendations"]
    corrective = next(rec for rec in recommendations if rec["kind"] == "CORRECTIVE")
    investigate = next(rec for rec in recommendations if rec["kind"] == "INVESTIGATE")
    return incident_id, corrective["id"], investigate["id"]


@pytest.fixture
def pending(temp_db):
    return _make_incident()


# ----------------------------------------------------------------------
# Pending queue
# ----------------------------------------------------------------------
def test_pending_list_contains_only_corrective_recommendations(pending):
    _, corrective_id, investigate_id = pending
    rows = list_pending_approvals()

    assert [row["id"] for row in rows] == [corrective_id]
    assert rows[0]["requires_approval"] == 1
    assert rows[0]["status"] == "PENDING"
    assert investigate_id not in {row["id"] for row in rows}


def test_get_pending_approval(pending):
    _, corrective_id, _ = pending
    detail = get_approval(corrective_id)

    assert detail["pending"] is True
    assert detail["decided"] is False
    assert detail["decision"] is None
    assert detail["incident_type"] == "HIGH_CPU"


# ----------------------------------------------------------------------
# Decisions
# ----------------------------------------------------------------------
def test_approve_records_the_decision(pending):
    _, corrective_id, _ = pending
    result = approve(corrective_id, "admin", "Reviewed the plan.")

    assert result["status"] == "APPROVED"
    assert result["pending"] is False
    assert result["decided"] is True
    decision = result["decision"]
    assert decision["decision"] == "APPROVED"
    assert decision["decided_by"] == "admin"
    assert decision["comment"] == "Reviewed the plan."
    assert decision["execution_performed"] == 0
    assert result["automatic_execution"] == 0


def test_reject_requires_a_comment(pending):
    _, corrective_id, _ = pending

    with pytest.raises(ValidationError):
        reject(corrective_id, "admin", "")
    with pytest.raises(ValidationError):
        reject(corrective_id, "admin", "   ")

    assert get_approval(corrective_id)["status"] == "PENDING"
    assert len(list_pending_approvals()) == 1


def test_reject_records_the_decision(pending):
    _, corrective_id, _ = pending
    result = reject(corrective_id, "admin", "Too risky for this window")

    assert result["status"] == "REJECTED"
    assert result["decision"]["decision"] == "REJECTED"
    assert result["decision"]["comment"] == "Too risky for this window"
    assert result["decision"]["execution_performed"] == 0


def test_a_recommendation_can_only_be_decided_once(pending):
    _, corrective_id, _ = pending
    approve(corrective_id, "admin")

    with pytest.raises(AlreadyDecided):
        approve(corrective_id, "viewer")
    with pytest.raises(AlreadyDecided):
        reject(corrective_id, "admin", "Changed my mind")

    assert get_approval(corrective_id)["status"] == "APPROVED"
    assert len(list_decisions()) == 1


def test_deciding_by_requires_an_actor(pending):
    _, corrective_id, _ = pending
    with pytest.raises(ValidationError):
        approve(corrective_id, "   ")
    assert get_approval(corrective_id)["status"] == "PENDING"


def test_investigation_recommendations_cannot_be_approved(pending):
    _, _, investigate_id = pending
    with pytest.raises(NotApprovable):
        approve(investigate_id, "admin")


def test_unknown_recommendations_raise_not_found(temp_db):
    with pytest.raises(NotFound):
        approve(99999, "admin")
    with pytest.raises(NotFound):
        reject(99999, "admin", "Unknown")
    with pytest.raises(NotFound):
        get_approval(99999)


def test_pending_queue_drops_decided_items(pending):
    _, corrective_id, _ = pending
    approve(corrective_id, "admin")
    assert list_pending_approvals() == []


def test_decision_does_not_change_the_incident(pending):
    incident_id, corrective_id, _ = pending
    approve(corrective_id, "admin")
    incident = IncidentManager().get_incident(incident_id)
    assert incident["status"] == "OPEN"
    assert incident["automatic_execution"] == 0


def test_approval_is_scoped_to_one_recommendation(temp_db):
    _, first_corrective, _ = _make_incident("HIGH_CPU:ORCL")
    _, second_corrective, _ = _make_incident("TABLESPACE_NEAR_CAPACITY:DIAG_TS")

    approve(first_corrective, "admin")

    assert get_approval(first_corrective)["status"] == "APPROVED"
    assert get_approval(second_corrective)["status"] == "PENDING"
    assert [row["id"] for row in list_pending_approvals()] == [second_corrective]


# ----------------------------------------------------------------------
# Audit and listing
# ----------------------------------------------------------------------
def test_decisions_are_audited(pending):
    _, corrective_id, _ = pending
    approve(corrective_id, "admin", "Looks safe")

    actions = {
        row["action"] for row in sqlite_db.fetch_all("SELECT action FROM audit_logs")
    }
    assert "APPROVAL_APPROVED" in actions

    audit_row = sqlite_db.fetch_one(
        "SELECT * FROM audit_logs WHERE action = 'APPROVAL_APPROVED'"
    )
    assert audit_row["actor"] == "admin"
    assert audit_row["entity_type"] == "recommendation"
    assert audit_row["entity_id"] == corrective_id


def test_rejections_are_audited(pending):
    _, corrective_id, _ = pending
    reject(corrective_id, "admin", "Not now")

    audit_row = sqlite_db.fetch_one(
        "SELECT * FROM audit_logs WHERE action = 'APPROVAL_REJECTED'"
    )
    assert audit_row is not None
    assert audit_row["outcome"] == "SUCCESS"


def test_list_decisions(pending):
    _, corrective_id, _ = pending
    approve(corrective_id, "admin", "Approved")

    rows = list_decisions()
    assert len(rows) == 1
    assert rows[0]["recommendation_id"] == corrective_id
    assert rows[0]["decision"] == "APPROVED"
    assert rows[0]["execution_performed"] == 0
    assert rows[0]["incident_type"] == "HIGH_CPU"


@pytest.mark.parametrize(
    "call",
    [
        lambda: list_pending_approvals(limit=0),
        lambda: list_pending_approvals(limit=1001),
        lambda: list_pending_approvals(limit=1, offset=-1),
        lambda: list_decisions(limit=0),
        lambda: list_decisions(limit=1, offset=-1),
    ],
)
def test_invalid_pagination_is_rejected(call):
    with pytest.raises(ValueError):
        call()


def test_module_level_aliases_exist():
    assert approval_manager.list_pending is list_pending_approvals
    assert approval_manager.approve_recommendation is approve
    assert approval_manager.reject_recommendation is reject
