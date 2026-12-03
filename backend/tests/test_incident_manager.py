"""Incident lifecycle tests (Stage 3).

Covers creation, de-duplication, occurrence counting, evidence preservation,
recurrence, status transitions, false positives, auto-clear safety and the
recommendation bridge to Person 2's existing engine.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import pytest

from backend.database import sqlite_db
from backend.incidents.incident_manager import (
    IncidentManager,
    InvalidFinding,
    InvalidTransition,
    NotFound,
    ValidationError,
)
from backend.recommendations.recommendation_engine import RecommendationEngine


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
    description: str = "Sustained high CPU on ORCL."
    evidence: dict = field(default_factory=lambda: {"samples": [85, 88, 91]})
    probable_causes: list = field(default_factory=lambda: ["Expensive SQL"])
    recommendations: list = field(default_factory=list)
    automatic_execution: bool = False
    rule_id: str = "R1"
    fingerprint: str = "HIGH_CPU:ORCL"
    detected_at: str = "2026-01-01T00:00:00+00:00"


def make_finding(**overrides) -> FakeFinding:
    values = {
        "recommendations": [
            FakeRecommendation(),
            FakeRecommendation(
                kind="CORRECTIVE",
                recommended_action="Tune the top CPU statement in a change window.",
                risk="MEDIUM",
                risk_explanation="Plan changes can affect other queries.",
                requires_approval=True,
            ),
        ]
    }
    values.update(overrides)
    return FakeFinding(**values)


@pytest.fixture
def manager(temp_db):
    return IncidentManager()


# ----------------------------------------------------------------------
# Creation and de-duplication
# ----------------------------------------------------------------------
def test_new_finding_creates_incident(manager):
    incident_id = manager.process_finding(make_finding())
    incident = manager.get_incident(incident_id)

    assert incident["status"] == "OPEN"
    assert incident["occurrence_count"] == 1
    assert incident["severity"] == "WARNING"
    assert incident["fingerprint"] == "HIGH_CPU:ORCL"
    assert incident["automatic_execution"] == 0
    assert incident["evidence"]["first"]["samples"] == [85, 88, 91]
    assert incident["evidence"]["current"]["samples"] == [85, 88, 91]
    assert len(incident["recommendations"]) == 2
    assert incident["status_history"][0]["new_status"] == "OPEN"


def test_redetection_updates_counts_and_preserves_first_evidence(manager):
    first_id = manager.process_finding(
        make_finding(evidence={"value": 1}, detected_at="2026-01-01T00:00:00+00:00")
    )
    second_id = manager.process_finding(
        make_finding(
            evidence={"value": 2},
            severity="CRITICAL",
            detected_at="2026-01-01T00:01:00+00:00",
        )
    )

    incident = manager.get_incident(first_id)
    assert second_id == first_id
    assert incident["occurrence_count"] == 2
    assert incident["severity"] == "CRITICAL"
    assert incident["evidence"]["first"]["value"] == 1
    assert incident["evidence"]["current"]["value"] == 2
    assert incident["last_detected_at"] == "2026-01-01T00:01:00+00:00"
    assert len(incident["status_history"]) == 1
    assert len(incident["recommendations"]) == 2


def test_resolved_recurrence_creates_a_new_incident(manager):
    first_id = manager.process_finding(make_finding())
    manager.resolve_incident(first_id, "admin", "Fixed manually")

    second_id = manager.process_finding(
        make_finding(detected_at="2026-01-02T00:00:00+00:00")
    )

    assert second_id != first_id
    assert manager.get_incident(first_id)["status"] == "RESOLVED"
    assert manager.get_incident(second_id)["status"] == "OPEN"


def test_mapping_findings_are_accepted(manager):
    finding = {
        "incident_type": "HIGH_CPU",
        "severity": "WARNING",
        "description": "Mapping input",
        "evidence": {"a": 1},
        "probable_causes": ["cause"],
        "recommendations": [],
        "automatic_execution": False,
        "rule_id": "R1",
        "fingerprint": "HIGH_CPU:ORCL",
        "detected_at": "2026-01-01T00:00:00+00:00",
    }
    incident_id = manager.process_finding(finding)
    assert manager.get_incident(incident_id)["description"] == "Mapping input"


def test_person2_recommendation_engine_output_is_stored(manager):
    recommendations = RecommendationEngine().recommend("HIGH_CPU")
    incident_id = manager.process_finding(
        make_finding(recommendations=recommendations)
    )
    stored = manager.get_incident(incident_id)["recommendations"]

    corrective = [rec for rec in stored if rec["kind"] == "CORRECTIVE"]
    investigate = [rec for rec in stored if rec["kind"] == "INVESTIGATE"]

    assert corrective
    assert investigate
    assert all(rec["requires_approval"] == 1 for rec in corrective)
    assert all(rec["status"] == "PENDING" for rec in corrective)
    assert all(rec["requires_approval"] == 0 for rec in investigate)
    assert all(rec["status"] == "NOT_REQUIRED" for rec in investigate)


def test_recommendations_are_not_duplicated_on_redetection(manager):
    incident_id = manager.process_finding(make_finding())
    manager.process_finding(make_finding())
    assert len(manager.get_incident(incident_id)["recommendations"]) == 2


# ----------------------------------------------------------------------
# Status lifecycle
# ----------------------------------------------------------------------
def test_full_status_lifecycle(manager):
    incident_id = manager.process_finding(make_finding())

    assert manager.acknowledge_incident(incident_id, "admin")["status"] == "ACKNOWLEDGED"
    assert (
        manager.start_investigation(incident_id, "admin")["status"]
        == "UNDER_INVESTIGATION"
    )
    resolved = manager.resolve_incident(incident_id, "admin", "Committed by owner")

    assert resolved["status"] == "RESOLVED"
    assert resolved["resolved_at"] is not None
    assert resolved["resolution_source"] == "MANUAL"
    assert [h["new_status"] for h in resolved["status_history"]] == [
        "OPEN",
        "ACKNOWLEDGED",
        "UNDER_INVESTIGATION",
        "RESOLVED",
    ]


def test_invalid_transition_is_rejected(manager):
    incident_id = manager.process_finding(make_finding())
    manager.resolve_incident(incident_id, "admin")

    with pytest.raises(InvalidTransition):
        manager.acknowledge_incident(incident_id, "admin")


def test_unknown_incident_raises_not_found(manager):
    with pytest.raises(NotFound):
        manager.get_incident(99999)
    with pytest.raises(NotFound):
        manager.acknowledge_incident(99999, "admin")
    with pytest.raises(NotFound):
        manager.resolve_incident(99999, "admin")


def test_false_positive_requires_a_comment(manager):
    incident_id = manager.process_finding(make_finding())

    with pytest.raises(ValidationError):
        manager.mark_false_positive(incident_id, "admin", "")
    with pytest.raises(ValidationError):
        manager.mark_false_positive(incident_id, "admin", "   ")

    updated = manager.mark_false_positive(
        incident_id, "admin", "Intentionally small test tablespace"
    )
    assert updated["false_positive"] == 1
    assert updated["false_positive_comment"] == "Intentionally small test tablespace"
    assert updated["status"] == "OPEN"


# ----------------------------------------------------------------------
# Auto-clear safety
# ----------------------------------------------------------------------
def test_auto_clear_needs_the_configured_clear_cycles(manager):
    incident_id = manager.process_finding(make_finding())

    for cycle in (1, 2):
        resolved = manager.auto_clear(
            ["HIGH_CPU"], detected_fingerprints=[], cycles_required=3
        )
        assert resolved == []
        incident = manager.get_incident(incident_id)
        assert incident["status"] == "OPEN"
        assert incident["clear_cycles"] == cycle

    resolved = manager.auto_clear(
        ["HIGH_CPU"], detected_fingerprints=[], cycles_required=3
    )
    assert resolved == [incident_id]
    incident = manager.get_incident(incident_id)
    assert incident["status"] == "RESOLVED"
    assert incident["resolution_source"] == "AUTO_CLEARED"


def test_auto_clear_never_happens_when_the_rule_was_not_evaluated(manager):
    incident_id = manager.process_finding(make_finding())

    for _ in range(5):
        assert (
            manager.auto_clear(
                [], detected_fingerprints=[], cycles_required=3
            )
            == []
        )

    incident = manager.get_incident(incident_id)
    assert incident["status"] == "OPEN"
    assert incident["clear_cycles"] == 0


def test_auto_clear_skips_other_incident_types(manager):
    incident_id = manager.process_finding(make_finding())

    for _ in range(5):
        assert (
            manager.auto_clear(
                ["INVALID_OBJECTS"], detected_fingerprints=[], cycles_required=1
            )
            == []
        )

    assert manager.get_incident(incident_id)["status"] == "OPEN"


def test_redetection_resets_the_clear_streak(manager):
    incident_id = manager.process_finding(make_finding())

    manager.auto_clear(["HIGH_CPU"], [], cycles_required=5)
    manager.auto_clear(["HIGH_CPU"], [], cycles_required=5)
    assert manager.get_incident(incident_id)["clear_cycles"] == 2

    manager.process_finding(make_finding(detected_at="2026-01-02T00:00:00+00:00"))
    assert manager.get_incident(incident_id)["clear_cycles"] == 0


def test_evaluate_cycle_auto_clears_only_evaluated_types(manager):
    incident_id = manager.process_finding(make_finding())

    manager.evaluate_cycle(
        [], evaluated_incident_types=["HIGH_CPU"], cycles_required=1
    )
    assert manager.get_incident(incident_id)["status"] == "RESOLVED"


def test_evaluate_cycle_persists_findings_and_returns_counts(manager):
    summary = manager.evaluate_cycle(
        [make_finding()], evaluated_incident_types=["HIGH_CPU"]
    )
    assert len(summary["created"]) == 1
    assert summary["detected"] == ["HIGH_CPU:ORCL"]

    summary = manager.evaluate_cycle(
        [make_finding()], evaluated_incident_types=["HIGH_CPU"]
    )
    assert summary["created"] == []
    assert len(summary["updated"]) == 1


# ----------------------------------------------------------------------
# Invalid input and audit
# ----------------------------------------------------------------------
def test_automatic_execution_true_is_rejected(manager):
    with pytest.raises(InvalidFinding):
        manager.process_finding(make_finding(automatic_execution=True))
    assert sqlite_db.fetch_one("SELECT COUNT(*) AS count FROM incidents")["count"] == 0


def test_recommendation_automatic_execution_true_is_rejected(manager):
    with pytest.raises(InvalidFinding):
        manager.process_finding(
            make_finding(
                recommendations=[FakeRecommendation(automatic_execution=True)]
            )
        )


def test_missing_fingerprint_is_rejected(manager):
    with pytest.raises(InvalidFinding):
        manager.process_finding(make_finding(fingerprint=""))


def test_every_action_writes_an_audit_record(manager):
    incident_id = manager.process_finding(make_finding())
    manager.acknowledge_incident(incident_id, "admin")
    manager.start_investigation(incident_id, "admin")
    manager.resolve_incident(incident_id, "admin")
    manager.mark_false_positive(incident_id, "admin", "Known test data")

    actions = {
        row["action"]
        for row in sqlite_db.fetch_all("SELECT action FROM audit_logs")
    }
    assert {
        "INCIDENT_CREATED",
        "STATUS_CHANGED",
        "FALSE_POSITIVE_MARKED",
    } <= actions


# ----------------------------------------------------------------------
# Listing and filtering
# ----------------------------------------------------------------------
def test_list_incidents_filters_and_pagination(manager):
    high_cpu = manager.process_finding(
        make_finding(detected_at="2026-01-01T00:00:00+00:00")
    )
    tablespace = manager.process_finding(
        make_finding(
            incident_type="TABLESPACE_NEAR_CAPACITY",
            severity="CRITICAL",
            fingerprint="TABLESPACE_NEAR_CAPACITY:DIAG_TS",
            rule_id="R2",
            detected_at="2026-01-02T00:00:00+00:00",
        )
    )
    invalid = manager.process_finding(
        make_finding(
            incident_type="INVALID_OBJECTS",
            severity="INFO",
            fingerprint="INVALID_OBJECTS:DIAG_TEST",
            rule_id="R3",
            detected_at="2026-01-03T00:00:00+00:00",
        )
    )
    manager.resolve_incident(high_cpu, "admin")

    default_rows = manager.list_incidents()
    assert {row["id"] for row in default_rows} == {tablespace, invalid}

    critical_rows = manager.list_incidents(severity="CRITICAL")
    assert [row["id"] for row in critical_rows] == [tablespace]

    resolved_rows = manager.list_incidents(status="RESOLVED")
    assert [row["id"] for row in resolved_rows] == [high_cpu]

    all_rows = manager.list_incidents(include_resolved=True)
    assert len(all_rows) == 3
    assert all_rows[0]["id"] == invalid

    page = manager.list_incidents(limit=1, offset=0, include_resolved=True)
    assert len(page) == 1

    with pytest.raises(ValueError):
        manager.list_incidents(status="NOT_A_STATUS")
    with pytest.raises(ValueError):
        manager.list_incidents(limit=0)
