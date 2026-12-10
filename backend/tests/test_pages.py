"""Dashboard page tests (Stage 7): auth, rendering, escaping and role UI."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from backend import pipeline
from backend.incidents.incident_manager import IncidentManager
from backend.models import CollectionResult, Metric, MetricStatus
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
                "kind": "CORRECTIVE",
                "probable_causes": ["Expensive SQL"],
                "recommended_action": "Tune the statement in a change window.",
                "risk": "MEDIUM",
                "risk_explanation": "Plan changes may affect other queries.",
                "requires_approval": True,
            }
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
    pipeline.reset_latest()

    from backend.main import app

    with TestClient(app, raise_server_exceptions=False) as test_client:
        test_client.post(
            "/login",
            data={"username": "viewer", "password": "viewer-pass"},
            follow_redirects=False,
        )
        yield test_client

    pipeline.reset_latest()


def test_every_page_requires_authentication(client):
    client.get("/logout", follow_redirects=False)
    for path in ("/", "/incidents", "/history", "/approvals"):
        response = client.get(path, follow_redirects=False)
        assert response.status_code == 303, path
        assert response.headers["location"] == "/login", path


def test_overview_renders_for_viewer(client):
    response = client.get("/", auth=VIEWER)

    assert response.status_code == 200
    assert "Overview" in response.text
    assert "viewer" in response.text
    assert "VIEWER" in response.text
    assert "/static/vendor/bootstrap.min.css" in response.text
    assert "/static/js/app.js" in response.text
    assert "admin-pass" not in response.text


def test_overview_admin_sees_collect_button(client):
    client.post("/login", data={"username": "admin", "password": "admin-pass"}, follow_redirects=False)
    admin_page = client.get("/")
    client.post("/login", data={"username": "viewer", "password": "viewer-pass"}, follow_redirects=False)
    viewer_page = client.get("/")

    assert "Run monitoring cycle now" in admin_page.text
    assert "Run monitoring cycle now" not in viewer_page.text


def test_incidents_page_renders_and_filters(client):
    _seed()
    _seed(
        incident_type="TABLESPACE_NEAR_CAPACITY",
        severity="CRITICAL",
        fingerprint="TABLESPACE_NEAR_CAPACITY:DIAG_TS",
        description="DIAG_TS is nearly full.",
    )

    response = client.get("/incidents", auth=VIEWER)
    assert response.status_code == 200
    assert "HIGH_CPU" in response.text
    assert "TABLESPACE_NEAR_CAPACITY" in response.text

    filtered = client.get("/incidents?severity=CRITICAL", auth=VIEWER)
    assert filtered.status_code == 200
    assert "TABLESPACE_NEAR_CAPACITY" in filtered.text
    assert "Sustained high CPU on ORCL." not in filtered.text


def test_detail_page_hides_admin_controls_from_viewer(client):
    incident_id = _seed()
    response = client.get(f"/incidents/{incident_id}", auth=VIEWER)

    assert response.status_code == 200
    assert "FIRST evidence" in response.text
    assert "CURRENT evidence" in response.text
    assert "Recommendations" in response.text
    assert "Administrator actions" not in response.text
    assert 'data-incident-action="acknowledge"' not in response.text


def test_detail_page_shows_admin_controls_to_admin(client):
    incident_id = _seed()
    client.post("/login", data={"username": "admin", "password": "admin-pass"}, follow_redirects=False)
    response = client.get(f"/incidents/{incident_id}")

    assert response.status_code == 200
    assert "Administrator actions" in response.text
    assert 'data-incident-action="acknowledge"' in response.text
    assert 'data-incident-action="investigate"' in response.text
    assert 'data-incident-action="resolve"' in response.text
    assert 'data-incident-action="false-positive"' in response.text


def test_detail_page_is_escaped(client):
    incident_id = _seed(
        description='<script>alert("xss")</script>',
        evidence={"html": '<img src=x onerror="alert(1)">'},
    )
    response = client.get(f"/incidents/{incident_id}", auth=VIEWER)

    assert response.status_code == 200
    assert "<script>alert" not in response.text
    assert "&lt;script&gt;alert" in response.text
    assert "<img src=x" not in response.text


def test_missing_incident_renders_the_error_page(client):
    response = client.get("/incidents/99999", auth=VIEWER)

    assert response.status_code == 404
    assert "was not found" in response.text
    assert "Return to overview" in response.text


def test_history_page_shows_resolved_false_positive_and_recurrence(client):
    incident_id = _seed()
    client.post(f"/api/incidents/{incident_id}/resolve", auth=ADMIN, json={})

    false_positive_id = _seed(
        incident_type="INVALID_OBJECTS",
        severity="INFO",
        fingerprint="INVALID_OBJECTS:DIAG_TEST",
        description="Test schema contains invalid objects.",
    )
    client.post(
        f"/api/incidents/{false_positive_id}/false-positive",
        auth=ADMIN,
        json={"note": "Known test schema"},
    )

    response = client.get("/history", auth=VIEWER)
    assert response.status_code == 200
    assert "Incident history" in response.text
    assert "RESOLVED" in response.text
    assert "MANUAL" in response.text
    assert "False positive" in response.text
    assert "Known test schema" in response.text


def test_approvals_page_role_controls(client):
    _seed()

    viewer_page = client.get("/approvals", auth=VIEWER)
    assert viewer_page.status_code == 200
    assert "Pending recommendations" in viewer_page.text
    assert 'data-decision="approve"' not in viewer_page.text

    client.post("/login", data={"username": "admin", "password": "admin-pass"}, follow_redirects=False)
    admin_page = client.get("/approvals")

    assert admin_page.status_code == 200
    assert 'data-decision="approve"' in admin_page.text
    assert 'data-decision="reject"' in admin_page.text
    assert "decision-modal" in admin_page.text


def test_static_assets_are_served_locally(client):
    for path in (
        "/static/css/app.css",
        "/static/js/app.js",
        "/static/vendor/bootstrap.min.css",
        "/static/vendor/bootstrap.bundle.min.js",
        "/static/vendor/chart.umd.js",
    ):
        response = client.get(path)
        assert response.status_code == 200, path


def test_overview_displays_latest_instance_cpu_sample(client):
    collection = CollectionResult(cycle_id="cpu-test")
    collection.add(
        Metric(
            name="cpu.instance_usage_pct",
            value=[0.04, 0.07],
            status=MetricStatus.OK,
            unit="%",
        )
    )
    collection.add(
        Metric(
            name="cpu.host_utilization_pct",
            value=None,
            status=MetricStatus.UNAVAILABLE,
            unit="%",
        )
    )
    pipeline.latest["collection"] = collection
    pipeline.latest["result"] = {"status": "PARTIAL"}

    response = client.get("/", auth=VIEWER)

    assert response.status_code == 200
    assert 'id="cpu-value"' in response.text
    assert "0.07" in response.text
    assert "cpu.instance_usage_pct" in response.text


def test_overview_prefers_oracle_process_cpu(client):
    collection = CollectionResult(cycle_id="process-cpu-test")
    collection.add(
        Metric(
            name="cpu.instance_usage_pct",
            value=[0.04, 0.07],
            status=MetricStatus.OK,
            unit="%",
        )
    )
    collection.add(
        Metric(
            name="cpu.oracle_process_usage_pct",
            value=[74.0, 82.5],
            status=MetricStatus.OK,
            unit="%",
            metadata={"latest_sample_pct": 82.5, "samples": [{"value": 74.0}, {"value": 82.5}]},
        )
    )
    pipeline.latest["collection"] = collection
    pipeline.latest["result"] = {"status": "SUCCESS"}

    response = client.get("/", auth=VIEWER)

    assert response.status_code == 200
    assert 'data-level="warning"' in response.text
    assert "82.5" in response.text
    assert "cpu.oracle_process_usage_pct" in response.text
