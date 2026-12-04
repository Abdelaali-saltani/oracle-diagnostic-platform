"""REST API tests (Stage 6): auth, roles, status codes and safety."""

from __future__ import annotations

import json
from typing import Any

import pytest
from fastapi.testclient import TestClient

from backend import pipeline
from backend.api import incidents_router
from backend.database import sqlite_db
from backend.incidents.incident_manager import IncidentManager
from backend.models import Metric
from backend.scheduler import MonitoringScheduler
from backend.security import hash_password

ADMIN = ("admin", "admin-pass")
VIEWER = ("viewer", "viewer-pass")


def _finding(**overrides) -> dict[str, Any]:
    finding = {
        "incident_type": "HIGH_CPU",
        "severity": "WARNING",
        "description": "Sustained high CPU on ORCL.",
        "evidence": {"value": 91, "threshold": 80},
        "probable_causes": ["Expensive SQL"],
        "recommendations": [
            {
                "kind": "INVESTIGATE",
                "probable_causes": ["Expensive SQL"],
                "recommended_action": "Inspect the top CPU statement.",
                "risk": "LOW",
                "risk_explanation": "Read-only analysis.",
                "requires_approval": False,
            },
            {
                "kind": "CORRECTIVE",
                "probable_causes": ["Expensive SQL"],
                "recommended_action": "Tune the statement in a change window.",
                "risk": "MEDIUM",
                "risk_explanation": "Plan changes may affect other queries.",
                "requires_approval": True,
            },
        ],
        "automatic_execution": False,
        "rule_id": "R1",
        "fingerprint": "HIGH_CPU:ORCL",
        "detected_at": "2026-01-01T00:00:00+00:00",
        "db_id": "FREE",
    }
    finding.update(overrides)
    return finding


def _seed(**overrides) -> int:
    return IncidentManager().process_finding(_finding(**overrides))


def _corrective_id(incident_id: int) -> int:
    incident = IncidentManager().get_incident(incident_id)
    return next(
        rec["id"] for rec in incident["recommendations"] if rec["kind"] == "CORRECTIVE"
    )


def _investigate_id(incident_id: int) -> int:
    incident = IncidentManager().get_incident(incident_id)
    return next(
        rec["id"] for rec in incident["recommendations"] if rec["kind"] == "INVESTIGATE"
    )


@pytest.fixture
def client(temp_db, monkeypatch):
    monkeypatch.setenv("MONITORING_ENABLED", "false")
    monkeypatch.setenv("ADMIN_USERNAME", "admin")
    monkeypatch.setenv(
        "ADMIN_PASSWORD_HASH", hash_password("admin-pass", iterations=2_000)
    )
    monkeypatch.setenv("VIEWER_USERNAME", "viewer")
    monkeypatch.setenv(
        "VIEWER_PASSWORD_HASH", hash_password("viewer-pass", iterations=2_000)
    )
    monkeypatch.setenv("AUTO_CLEAR_CYCLES", "3")
    pipeline.reset_latest()

    from backend.main import app

    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client

    pipeline.reset_latest()


def _last_collection_run() -> dict:
    return sqlite_db.fetch_one(
        "SELECT * FROM collection_runs ORDER BY id DESC LIMIT 1"
    )


def _denied_audits() -> list[dict]:
    return sqlite_db.fetch_all(
        "SELECT * FROM audit_logs WHERE outcome = 'DENIED' ORDER BY id"
    )


def _status_metric(
    name: str,
    value: Any,
    *,
    status: str = "OK",
    error: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> Metric:
    return Metric(
        name=name,
        value=value,
        status=status,
        metadata=metadata or {},
        error=error,
    )


def _cached_status_metrics() -> dict[str, Metric]:
    return {
        "db.status": _status_metric(
            "db.status",
            {
                "database_name": "ORCL",
                "open_mode": "READ WRITE",
                "instance_status": "OPEN",
            },
            metadata={
                "db.name": "ORCL",
                "db.startup_time": "2026-11-26T13:52:24",
            },
        ),
        "instance.status": _status_metric(
            "instance.status",
            "OPEN",
            metadata={"instance_name": "orcl", "startup_time": "2026-11-26T13:52:24"},
        ),
    }


# ----------------------------------------------------------------------
# Health and authentication
# ----------------------------------------------------------------------
def test_health_is_public(client):
    response = client.get("/api/health")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] in {"ok", "degraded"}
    assert body["sqlite_connected"] is True
    assert body["sqlite"]["connected"] is True
    assert body["oracle_connected"] is False
    assert body["scheduler_running"] is False
    assert "last_run" in body


def test_protected_endpoint_requires_authentication(client):
    response = client.get("/api/incidents")

    assert response.status_code == 401
    assert response.headers["www-authenticate"].startswith("Basic")


def test_invalid_credentials_are_rejected(client):
    assert client.get("/api/incidents", auth=("admin", "wrong")).status_code == 401
    assert client.get("/api/incidents", auth=("nobody", "wrong")).status_code == 401


def test_viewer_can_read(client):
    incident_id = _seed()

    assert client.get("/api/incidents", auth=VIEWER).status_code == 200
    assert client.get(f"/api/incidents/{incident_id}", auth=VIEWER).status_code == 200
    assert client.get("/api/incidents/history", auth=VIEWER).status_code == 200
    assert client.get("/api/approvals/pending", auth=VIEWER).status_code == 200
    assert client.get("/api/approvals/history", auth=VIEWER).status_code == 200


def test_viewer_cannot_mutate(client):
    incident_id = _seed()
    recommendation_id = _corrective_id(incident_id)

    assert (
        client.post(
            f"/api/incidents/{incident_id}/acknowledge", auth=VIEWER, json={}
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/incidents/{incident_id}/investigate", auth=VIEWER, json={}
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/incidents/{incident_id}/resolve", auth=VIEWER, json={}
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/incidents/{incident_id}/false-positive",
            auth=VIEWER,
            json={"note": "not allowed"},
        ).status_code
        == 403
    )
    assert client.post("/api/metrics/collect", auth=VIEWER).status_code == 403
    assert (
        client.post(
            f"/api/approvals/{recommendation_id}/approve", auth=VIEWER, json={}
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/approvals/{recommendation_id}/reject",
            auth=VIEWER,
            json={"comment": "not allowed"},
        ).status_code
        == 403
    )


def test_denied_admin_action_does_not_execute(client):
    incident_id = _seed()

    response = client.post(
        f"/api/incidents/{incident_id}/acknowledge",
        auth=VIEWER,
        json={"note": "viewer must not change this"},
    )

    assert response.status_code == 403
    incident = IncidentManager().get_incident(incident_id)
    assert incident["status"] == "OPEN"
    assert all(
        row["new_status"] != "ACKNOWLEDGED" for row in incident["status_history"]
    )


def test_denied_admin_action_is_audited(client):
    incident_id = _seed()

    response = client.post(
        f"/api/incidents/{incident_id}/acknowledge",
        auth=VIEWER,
        json={},
    )

    assert response.status_code == 403
    audits = _denied_audits()
    assert len(audits) == 1
    audit = audits[0]
    assert audit["actor"] == "viewer"
    assert audit["action"] == "ADMIN_REQUIRED"
    assert audit["outcome"] == "DENIED"
    assert audit["entity_type"] == "HTTP_ROUTE"
    details = json.loads(audit["details_json"])
    assert details["attempted_action"] == (
        f"POST /api/incidents/{incident_id}/acknowledge"
    )
    assert details["method"] == "POST"
    assert details["path"] == f"/api/incidents/{incident_id}/acknowledge"
    assert details["required_role"] == "ADMIN"
    assert details["user_role"] == "VIEWER"


def test_admin_action_succeeds_without_denied_audit(client):
    incident_id = _seed()

    response = client.post(
        f"/api/incidents/{incident_id}/acknowledge",
        auth=ADMIN,
        json={"note": "administrator approved"},
    )

    assert response.status_code == 200
    assert response.json()["status"] == "ACKNOWLEDGED"
    assert _denied_audits() == []


# ----------------------------------------------------------------------
# Incident lifecycle
# ----------------------------------------------------------------------
def test_admin_can_run_the_full_lifecycle(client):
    incident_id = _seed()

    acknowledged = client.post(
        f"/api/incidents/{incident_id}/acknowledge",
        auth=ADMIN,
        json={"note": "Looking into it"},
    )
    assert acknowledged.status_code == 200
    assert acknowledged.json()["status"] == "ACKNOWLEDGED"

    investigating = client.post(
        f"/api/incidents/{incident_id}/investigate",
        auth=ADMIN,
        json={"note": "Checking execution plans"},
    )
    assert investigating.status_code == 200
    assert investigating.json()["status"] == "UNDER_INVESTIGATION"

    resolved = client.post(
        f"/api/incidents/{incident_id}/resolve",
        auth=ADMIN,
        json={"note": "Committed by owner"},
    )
    assert resolved.status_code == 200
    body = resolved.json()
    assert body["status"] == "RESOLVED"
    assert body["resolution_source"] == "MANUAL"

    again = client.post(f"/api/incidents/{incident_id}/resolve", auth=ADMIN, json={})
    assert again.status_code == 409


def test_acknowledge_accepts_an_empty_body(client):
    incident_id = _seed()
    response = client.post(
        f"/api/incidents/{incident_id}/acknowledge", auth=ADMIN
    )
    assert response.status_code == 200
    assert response.json()["status"] == "ACKNOWLEDGED"


def test_history_route_is_not_shadowed_by_the_id_route(client):
    incident_id = _seed()
    client.post(f"/api/incidents/{incident_id}/resolve", auth=ADMIN, json={})

    response = client.get("/api/incidents/history", auth=VIEWER)
    assert response.status_code == 200
    assert [row["id"] for row in response.json()] == [incident_id]


def test_false_positive_requires_a_comment(client):
    incident_id = _seed()

    empty = client.post(
        f"/api/incidents/{incident_id}/false-positive",
        auth=ADMIN,
        json={"note": ""},
    )
    assert empty.status_code == 422

    valid = client.post(
        f"/api/incidents/{incident_id}/false-positive",
        auth=ADMIN,
        json={"note": "Known test data"},
    )
    assert valid.status_code == 200
    assert valid.json()["false_positive"] == 1
    assert valid.json()["false_positive_comment"] == "Known test data"


def test_incident_filters(client):
    high_cpu = _seed()
    tablespace = _seed(
        incident_type="TABLESPACE_NEAR_CAPACITY",
        severity="CRITICAL",
        fingerprint="TABLESPACE_NEAR_CAPACITY:DIAG_TS",
        rule_id="R2",
    )
    client.post(f"/api/incidents/{high_cpu}/resolve", auth=ADMIN, json={})

    unresolved = client.get("/api/incidents", auth=VIEWER).json()
    assert [row["id"] for row in unresolved] == [tablespace]

    critical = client.get("/api/incidents?severity=CRITICAL", auth=VIEWER).json()
    assert [row["id"] for row in critical] == [tablespace]

    resolved = client.get("/api/incidents?status=RESOLVED", auth=VIEWER).json()
    assert [row["id"] for row in resolved] == [high_cpu]

    by_type = client.get(
        "/api/incidents?status=RESOLVED&incident_type=HIGH_CPU", auth=VIEWER
    ).json()
    assert [row["id"] for row in by_type] == [high_cpu]


# ----------------------------------------------------------------------
# Missing resources and bad input
# ----------------------------------------------------------------------
def test_missing_resources_return_404(client):
    assert client.get("/api/incidents/99999", auth=VIEWER).status_code == 404
    assert (
        client.post("/api/incidents/99999/acknowledge", auth=ADMIN, json={}).status_code
        == 404
    )
    assert (
        client.post("/api/approvals/99999/approve", auth=ADMIN, json={}).status_code
        == 404
    )


def test_invalid_input_returns_422(client):
    assert client.get("/api/incidents?status=NOPE", auth=VIEWER).status_code == 422
    assert client.get("/api/incidents?limit=0", auth=VIEWER).status_code == 422
    assert (
        client.post("/api/incidents/1/false-positive", auth=ADMIN).status_code == 422
    )
    assert (
        client.post("/api/approvals/1/reject", auth=ADMIN).status_code == 422
    )


def test_unexpected_exception_returns_generic_500(client, monkeypatch):
    incident_id = _seed()

    def boom(*args, **kwargs):
        raise RuntimeError("secret internal detail")

    monkeypatch.setattr(incidents_router.manager, "get_incident", boom)
    response = client.get(f"/api/incidents/{incident_id}", auth=VIEWER)

    assert response.status_code == 500
    assert response.json() == {"detail": "Internal server error"}
    assert "secret" not in response.text


# ----------------------------------------------------------------------
# Approvals
# ----------------------------------------------------------------------
def test_rejection_requires_a_comment(client):
    incident_id = _seed()
    recommendation_id = _corrective_id(incident_id)

    empty = client.post(
        f"/api/approvals/{recommendation_id}/reject",
        auth=ADMIN,
        json={"comment": ""},
    )
    assert empty.status_code == 422

    valid = client.post(
        f"/api/approvals/{recommendation_id}/reject",
        auth=ADMIN,
        json={"comment": "Too risky for this window"},
    )
    assert valid.status_code == 200
    assert valid.json()["status"] == "REJECTED"
    assert valid.json()["decision"]["decision"] == "REJECTED"


def test_duplicate_decision_returns_409(client):
    incident_id = _seed()
    recommendation_id = _corrective_id(incident_id)

    first = client.post(
        f"/api/approvals/{recommendation_id}/approve",
        auth=ADMIN,
        json={"comment": "Approved"},
    )
    assert first.status_code == 200

    second = client.post(
        f"/api/approvals/{recommendation_id}/approve", auth=ADMIN, json={}
    )
    assert second.status_code == 409

    reject_after = client.post(
        f"/api/approvals/{recommendation_id}/reject",
        auth=ADMIN,
        json={"comment": "Changed my mind"},
    )
    assert reject_after.status_code == 409


def test_investigation_recommendation_is_not_approvable(client):
    incident_id = _seed()
    investigation_id = _investigate_id(incident_id)

    response = client.post(
        f"/api/approvals/{investigation_id}/approve", auth=ADMIN, json={}
    )
    assert response.status_code == 409


def test_pending_and_history_lists(client):
    incident_id = _seed()
    recommendation_id = _corrective_id(incident_id)

    pending = client.get("/api/approvals/pending", auth=VIEWER).json()
    assert [row["id"] for row in pending] == [recommendation_id]

    client.post(f"/api/approvals/{recommendation_id}/approve", auth=ADMIN, json={})

    assert client.get("/api/approvals/pending", auth=VIEWER).json() == []
    history = client.get("/api/approvals/history", auth=VIEWER).json()
    assert len(history) == 1
    assert history[0]["recommendation_id"] == recommendation_id


def test_approval_never_executes_sql(client):
    incident_id = _seed()
    recommendation_id = _corrective_id(incident_id)

    response = client.post(
        f"/api/approvals/{recommendation_id}/approve",
        auth=ADMIN,
        json={"comment": "Approved for documentation only"},
    )
    assert response.status_code == 200
    assert response.json()["decision"]["execution_performed"] == 0
    assert response.json()["automatic_execution"] == 0

    assert all(
        row["execution_performed"] == 0
        for row in sqlite_db.fetch_all("SELECT execution_performed FROM approvals")
    )
    assert all(
        row["automatic_execution"] == 0
        for row in sqlite_db.fetch_all("SELECT automatic_execution FROM recommendations")
    )


# ----------------------------------------------------------------------
# Metrics and monitoring
# ----------------------------------------------------------------------
def test_metrics_latest_returns_404_before_the_first_cycle(client):
    assert client.get("/api/metrics/latest", auth=VIEWER).status_code == 404


def test_metrics_latest_after_a_cycle(client):
    pipeline.latest["collection"] = {
        "cycle_id": "cycle-1",
        "metrics": {"cpu.instance_usage_pct": {"value": 91.0, "status": "OK"}},
    }

    response = client.get("/api/metrics/latest", auth=VIEWER)
    assert response.status_code == 200
    assert response.json()["cycle_id"] == "cycle-1"


def test_metrics_latest_reports_a_degraded_result(client):
    pipeline.latest["result"] = {"status": "FAILED", "error_message": "no database"}

    response = client.get("/api/metrics/latest", auth=VIEWER)
    assert response.status_code == 200
    body = response.json()
    assert body["available"] is False
    assert body["result"]["status"] == "FAILED"


def test_database_status_requires_authentication(client):
    response = client.get("/api/database/status")

    assert response.status_code == 401
    assert response.headers["www-authenticate"].startswith("Basic")


def test_database_status_returns_cached_metrics(client, monkeypatch):
    from backend.database import oracle_connection

    def unexpected_oracle_call(*args, **kwargs):
        raise AssertionError("The status endpoint must not query Oracle")

    monkeypatch.setattr(oracle_connection, "check_health", unexpected_oracle_call)
    monkeypatch.setattr(oracle_connection, "run_query", unexpected_oracle_call)
    pipeline.latest["metrics"] = _cached_status_metrics()

    response = client.get("/api/database/status", auth=VIEWER)

    assert response.status_code == 200
    assert response.json() == {
        "connected": True,
        "database": "ORCL",
        "open_mode": "READ WRITE",
        "instance_status": "OPEN",
        "error": None,
    }


def test_database_status_reports_missing_metrics(client):
    response = client.get("/api/database/status", auth=VIEWER)

    assert response.status_code == 200
    assert response.json() == {
        "connected": False,
        "database": None,
        "open_mode": None,
        "instance_status": None,
        "error": (
            "db.status metric is missing; instance.status metric is missing"
        ),
    }


def test_database_status_reports_a_missing_instance_metric(client):
    metrics = _cached_status_metrics()
    metrics.pop("instance.status")
    pipeline.latest["metrics"] = metrics

    response = client.get("/api/database/status", auth=VIEWER)

    assert response.status_code == 200
    assert response.json() == {
        "connected": False,
        "database": "ORCL",
        "open_mode": "READ WRITE",
        "instance_status": None,
        "error": "instance.status metric is missing",
    }


def test_database_status_reports_collector_failure(client):
    pipeline.latest["metrics"] = {
        "db.status": Metric.failed("db.status", "ORA-12541: no listener"),
        "instance.status": Metric.failed(
            "instance.status", "ORA-12541: no listener"
        ),
    }

    response = client.get("/api/database/status", auth=VIEWER)

    assert response.status_code == 200
    assert response.json() == {
        "connected": False,
        "database": None,
        "open_mode": None,
        "instance_status": None,
        "error": "ORA-12541: no listener",
    }


def test_collect_triggers_one_cycle(client):
    scheduler = MonitoringScheduler(
        lambda: {
            "status": "SUCCESS",
            "cycle_id": "api-cycle",
            "findings": [_finding()],
            "evaluated_incident_types": ["HIGH_CPU"],
            "metrics_ok": 2,
            "metrics_failed": 0,
            "oracle_ok": True,
        },
        interval_s=60,
        enabled=False,
    )
    client.app.state.scheduler = scheduler

    response = client.post("/api/metrics/collect", auth=ADMIN)
    assert response.status_code == 200
    body = response.json()
    assert body["ran"] is True
    assert body["cycle"]["status"] == "SUCCESS"

    run = _last_collection_run()
    assert run["status"] == "SUCCESS"
    assert run["findings_count"] == 1


def test_collect_returns_409_when_a_cycle_is_running(client):
    class BusyScheduler:
        last_result = None

        @staticmethod
        def trigger():
            return False

        @staticmethod
        def status():
            return {"thread_alive": False, "cycle_in_progress": True}

        @staticmethod
        def last_run():
            return None

    client.app.state.scheduler = BusyScheduler()

    response = client.post("/api/metrics/collect", auth=ADMIN)
    assert response.status_code == 409


def test_docs_and_openapi_are_available(client):
    assert client.get("/docs").status_code == 200
    assert client.get("/openapi.json").status_code == 200
