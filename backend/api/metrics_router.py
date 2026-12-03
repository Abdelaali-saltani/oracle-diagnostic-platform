"""Metrics read/collect endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request

from backend import pipeline
from backend.security import AuthenticatedUser, require_admin, require_viewer

router = APIRouter(prefix="/api/metrics", tags=["metrics"])


@router.get("/latest")
def latest_metrics(
    _: AuthenticatedUser = Depends(require_viewer),
) -> dict[str, Any]:
    """Return the most recent collection, or a degraded result summary."""
    payload = pipeline.latest_metrics()
    if payload is None:
        raise HTTPException(status_code=404, detail="No metrics have been collected yet")

    if pipeline.latest.get("collection") is None:
        return {
            "available": False,
            "metrics": {},
            "result": pipeline.latest.get("result"),
            "message": "The last monitoring cycle did not produce metrics",
        }
    return payload


@router.post("/collect")
def collect_now(
    request: Request,
    _: AuthenticatedUser = Depends(require_admin),
) -> dict[str, Any]:
    """Trigger one monitoring cycle synchronously; 409 when one is running."""
    scheduler = getattr(request.app.state, "scheduler", None)
    if scheduler is None:
        raise HTTPException(status_code=503, detail="The monitoring scheduler is unavailable")

    if not scheduler.trigger():
        raise HTTPException(
            status_code=409, detail="A monitoring cycle is already running"
        )

    return {
        "ran": True,
        "cycle": scheduler.last_result,
        "metrics": pipeline.latest_metrics(),
    }
