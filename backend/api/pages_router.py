"""Jinja2/Bootstrap dashboard pages (Person 3).

Every page requires the same HTTP Basic authentication as the API; there is no
unauthenticated page.  Values are rendered with Jinja2 auto-escaping and the
small amount of JavaScript only uses ``textContent`` for dynamic database
values.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal, Mapping

from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates

from backend import pipeline
from backend.approvals.approval_manager import list_decisions, list_pending_approvals
from backend.database.sqlite_db import fetch_one
from backend.incidents.incident_manager import IncidentManager, NotFound
from backend.security import AuthenticatedUser, require_viewer

BASE_DIR = Path(__file__).resolve().parent.parent
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))

router = APIRouter(tags=["pages"])
manager = IncidentManager()

Status = Literal["OPEN", "ACKNOWLEDGED", "UNDER_INVESTIGATION", "RESOLVED"]
Severity = Literal["INFO", "WARNING", "CRITICAL"]


def _render(
    request: Request,
    name: str,
    user: AuthenticatedUser,
    active_page: str,
    context: dict[str, Any] | None = None,
    status_code: int = 200,
):
    payload = {
        "request": request,
        "user": user,
        "active_page": active_page,
        "is_admin": user.is_admin,
    }
    payload.update(context or {})
    return templates.TemplateResponse(
        request=request, name=name, context=payload, status_code=status_code
    )


def _error(
    request: Request,
    user: AuthenticatedUser,
    active_page: str,
    status_code: int,
    message: str,
):
    return _render(
        request,
        "error.html",
        user,
        active_page,
        {"status_code": status_code, "message": message},
        status_code=status_code,
    )


def _field(obj: Any, name: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _count(sql: str) -> int:
    try:
        row = fetch_one(sql)
        return int(row["value"]) if row else 0
    except Exception:  # pragma: no cover - dashboard must still render
        return 0


def _pretty(value: Any) -> str:
    try:
        return json.dumps(value, indent=2, default=str)
    except (TypeError, ValueError):  # pragma: no cover - defensive
        return str(value)


def _metric_scalar(value: Any) -> Any:
    """Return the most recent value when a metric stores a sample list."""
    if isinstance(value, (list, tuple)):
        if not value:
            return None
        latest = value[-1]
        if isinstance(latest, Mapping):
            return latest.get("value", latest.get("used_pct"))
        return latest
    return value


def _cpu_history(metric: Any) -> list[Any]:
    metadata = _field(metric, "metadata", {}) or {}
    samples = metadata.get("samples") if isinstance(metadata, Mapping) else None
    if isinstance(samples, list):
        history = []
        for sample in samples:
            if isinstance(sample, Mapping):
                value = sample.get("value", sample.get("usage_pct"))
            else:
                value = sample
            try:
                history.append(float(value))
            except (TypeError, ValueError):
                continue
        if history:
            return history

    value = _field(metric, "value")
    if isinstance(value, (list, tuple)):
        history = []
        for item in value:
            item = item.get("value") if isinstance(item, Mapping) else item
            try:
                history.append(float(item))
            except (TypeError, ValueError):
                continue
        return history

    configured = metadata.get("history") if isinstance(metadata, Mapping) else None
    return list(configured) if isinstance(configured, list) else []


def _tablespace_rows(metrics: Mapping[str, Any]) -> list[dict[str, Any]]:
    from backend.settings import get_settings

    settings = get_settings()

    def status_for(used_pct: Any) -> str:
        try:
            value = float(used_pct)
        except (TypeError, ValueError):
            return "UNAVAILABLE"
        if value >= settings.ts_crit_pct:
            return "CRITICAL"
        if value >= settings.ts_warn_pct:
            return "WARNING"
        return "OK"

    rows: list[dict[str, Any]] = []
    for key, metric in metrics.items():
        value = _field(metric, "value")
        if key == "storage.tablespaces" and isinstance(value, (list, tuple)):
            for item in value:
                if not isinstance(item, Mapping):
                    continue
                contents = str(item.get("contents") or "").upper()
                if contents in {"TEMPORARY", "UNDO"}:
                    continue
                name = item.get("name") or item.get("tablespace_name")
                if not name:
                    continue
                used_pct = item.get("used_pct", item.get("used_percent"))
                rows.append(
                    {
                        "name": name,
                        "value": _metric_scalar(used_pct),
                        "unit": "%",
                        "status": status_for(used_pct),
                        "used_bytes": item.get("used_bytes"),
                        "max_bytes": item.get("max_bytes"),
                    }
                )
            continue

        lowered = key.lower()
        if "tablespace" in lowered or lowered.startswith("ts.") or "ts_" in lowered:
            scalar = _metric_scalar(value)
            rows.append(
                {
                    "name": key,
                    "value": scalar,
                    "unit": _field(metric, "unit", "%") or "%",
                    "status": _field(metric, "status", "OK"),
                }
            )
    return rows


@router.get("/")
def overview(
    request: Request,
    user: AuthenticatedUser = Depends(require_viewer),
):
    scheduler = getattr(request.app.state, "scheduler", None)
    scheduler_status = scheduler.status() if scheduler is not None else None
    last_run = scheduler.last_run() if scheduler is not None else None

    metrics_payload = pipeline.latest_metrics()
    metrics = (metrics_payload or {}).get("metrics") or {}
    latest_result = pipeline.latest.get("result")

    cpu_name = "cpu.instance_usage_pct" if "cpu.instance_usage_pct" in metrics else None
    if cpu_name is None:
        cpu_name = "cpu.host_utilization_pct" if "cpu.host_utilization_pct" in metrics else None
    if cpu_name is None:
        cpu_name = next((key for key in metrics if "cpu" in key.lower()), None)

    cpu_metric = metrics.get(cpu_name) if cpu_name else None
    cpu_value = _metric_scalar(_field(cpu_metric, "value"))
    if isinstance(cpu_value, (int, float)):
        cpu_value = round(float(cpu_value), 2)
    cpu_history = _cpu_history(cpu_metric)

    tablespaces = _tablespace_rows(metrics)

    open_count = _count(
        "SELECT COUNT(*) AS value FROM incidents WHERE status <> 'RESOLVED'"
    )
    critical_count = _count(
        "SELECT COUNT(*) AS value FROM incidents "
        "WHERE status <> 'RESOLVED' AND severity = 'CRITICAL'"
    )
    resolved_count = _count(
        "SELECT COUNT(*) AS value FROM incidents WHERE status = 'RESOLVED'"
    )

    if metrics:
        oracle_state = (
            "connected"
            if _field(latest_result, "status") == "SUCCESS"
            else "degraded"
        )
    else:
        oracle_state = "unavailable"

    overview_data = {
        "available": bool(metrics),
        "refresh_ms": 15000,
        "cpu_history": cpu_history,
        "tablespace_labels": [row["name"] for row in tablespaces],
        "tablespace_values": [row["value"] for row in tablespaces],
    }

    return _render(
        request,
        "overview.html",
        user,
        "overview",
        {
            "scheduler_status": scheduler_status,
            "last_run": last_run,
            "metrics_available": bool(metrics),
            "oracle_state": oracle_state,
            "cpu_name": cpu_name,
            "cpu_value": cpu_value,
            "cpu_status": _field(cpu_metric, "status", "UNAVAILABLE"),
            "tablespaces": tablespaces,
            "open_count": open_count,
            "critical_count": critical_count,
            "resolved_count": resolved_count,
            "recent_incidents": manager.list_incidents(limit=10, include_resolved=True),
            "overview_data": overview_data,
        },
    )


@router.get("/incidents")
def incidents(
    request: Request,
    status: Status | None = None,
    severity: Severity | None = None,
    incident_type: str | None = None,
    user: AuthenticatedUser = Depends(require_viewer),
):
    incidents_list = manager.list_incidents(
        status=status,
        severity=severity,
        incident_type=incident_type,
        limit=200,
    )
    return _render(
        request,
        "incidents.html",
        user,
        "incidents",
        {
            "incidents": incidents_list,
            "filters": {
                "status": status or "",
                "severity": severity or "",
                "incident_type": incident_type or "",
            },
        },
    )


@router.get("/incidents/{incident_id}")
def incident_details(
    request: Request,
    incident_id: int,
    user: AuthenticatedUser = Depends(require_viewer),
):
    try:
        incident = manager.get_incident(incident_id)
    except NotFound:
        return _error(
            request, user, "incidents", 404, f"Incident {incident_id} was not found."
        )

    decisions = {
        decision["recommendation_id"]: decision
        for decision in incident.get("decisions", [])
    }
    return _render(
        request,
        "incident_details.html",
        user,
        "incidents",
        {
            "incident": incident,
            "decisions": decisions,
            "first_evidence_json": _pretty(incident["evidence"].get("first", {})),
            "current_evidence_json": _pretty(incident["evidence"].get("current", {})),
        },
    )


@router.get("/history")
def history(
    request: Request,
    user: AuthenticatedUser = Depends(require_viewer),
):
    rows = manager.list_incidents(limit=200, include_resolved=True)
    incidents_full = manager.get_incidents([row["id"] for row in rows])
    return _render(
        request,
        "history.html",
        user,
        "history",
        {
            "incidents": incidents_full,
            "resolved_count": sum(
                1 for item in incidents_full if item["status"] == "RESOLVED"
            ),
            "false_positive_count": sum(
                1 for item in incidents_full if item["false_positive"]
            ),
            "recurrence_count": sum(
                1 for item in incidents_full if item["occurrence_count"] > 1
            ),
        },
    )


@router.get("/login")
def login(request: Request):
    if getattr(request, "session", None) and request.session.get("username"):
        return RedirectResponse(url="/", status_code=303)
    return templates.TemplateResponse(
        request=request,
        name="login.html",
        context={"request": request, "error": None},
    )


@router.post("/login")
async def login_submit(request: Request):
    form = await request.form()
    username = str(form.get("username") or "")
    password = str(form.get("password") or "")

    from backend.security import authenticate

    user = authenticate(username, password)
    if user is None:
        return templates.TemplateResponse(
            request=request,
            name="login.html",
            context={"request": request, "error": "Invalid username or password."},
            status_code=401,
        )

    request.session.clear()
    request.session["username"] = user.username
    request.session["role"] = user.role
    return RedirectResponse(url="/", status_code=303)


@router.get("/logout")
def logout(request: Request):
    request.session.clear()
    response = RedirectResponse(url="/login", status_code=303)
    response.delete_cookie("ods_logout")
    return response


@router.get("/approvals")
def approvals(
    request: Request,
    user: AuthenticatedUser = Depends(require_viewer),
):
    return _render(
        request,
        "approvals.html",
        user,
        "approvals",
        {
            "pending": list_pending_approvals(limit=200),
            "decisions": list_decisions(limit=200),
        },
    )
