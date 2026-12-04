"""Incident REST endpoints."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from backend.incidents.incident_manager import IncidentManager
from backend.security import AuthenticatedUser, require_admin, require_viewer

router = APIRouter(prefix="/api/incidents", tags=["incidents"])
manager = IncidentManager()

Status = Literal["OPEN", "ACKNOWLEDGED", "UNDER_INVESTIGATION", "RESOLVED"]
Severity = Literal["INFO", "WARNING", "CRITICAL"]


class NoteIn(BaseModel):
    """Optional human note attached to a lifecycle action."""

    note: str = Field(default="", max_length=300)


@router.get("")
def list_incidents(
    status: Status | None = None,
    severity: Severity | None = None,
    incident_type: str | None = None,
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    _: AuthenticatedUser = Depends(require_viewer),
) -> list[dict[str, Any]]:
    return manager.list_incidents(
        status=status,
        severity=severity,
        incident_type=incident_type,
        limit=limit,
        offset=offset,
    )


@router.get("/history")
def incident_history(
    limit: int = Query(200, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    _: AuthenticatedUser = Depends(require_viewer),
) -> list[dict[str, Any]]:
    """All incidents, resolved included, with their full history."""
    rows = manager.list_incidents(limit=limit, offset=offset, include_resolved=True)
    return manager.get_incidents([row["id"] for row in rows])


@router.get("/{incident_id}")
def get_incident(
    incident_id: int,
    _: AuthenticatedUser = Depends(require_viewer),
) -> dict[str, Any]:
    return manager.get_incident(incident_id)


@router.post("/{incident_id}/acknowledge")
def acknowledge_incident(
    incident_id: int,
    body: NoteIn | None = None,
    user: AuthenticatedUser = Depends(require_admin),
) -> dict[str, Any]:
    note = body.note if body is not None else ""
    return manager.acknowledge_incident(incident_id, user.username, note)


@router.post("/{incident_id}/investigate")
def investigate_incident(
    incident_id: int,
    body: NoteIn | None = None,
    user: AuthenticatedUser = Depends(require_admin),
) -> dict[str, Any]:
    note = body.note if body is not None else ""
    return manager.start_investigation(incident_id, user.username, note)


@router.post("/{incident_id}/resolve")
def resolve_incident(
    incident_id: int,
    body: NoteIn | None = None,
    user: AuthenticatedUser = Depends(require_admin),
) -> dict[str, Any]:
    note = body.note if body is not None else ""
    return manager.resolve_incident(incident_id, user.username, note)


@router.post("/{incident_id}/false-positive")
def mark_false_positive(
    incident_id: int,
    body: NoteIn,
    user: AuthenticatedUser = Depends(require_admin),
) -> dict[str, Any]:
    return manager.mark_false_positive(incident_id, user.username, body.note)
