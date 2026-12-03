"""Approval REST endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from backend.approvals.approval_manager import (
    approve as approve_recommendation,
    list_decisions,
    list_pending_approvals,
)
from backend.approvals.approval_manager import reject as reject_recommendation
from backend.security import AuthenticatedUser, require_admin, require_viewer

router = APIRouter(prefix="/api/approvals", tags=["approvals"])


class DecisionIn(BaseModel):
    comment: str = Field(default="", max_length=500)


@router.get("/pending")
def pending_approvals(
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    _: AuthenticatedUser = Depends(require_viewer),
) -> list[dict[str, Any]]:
    return list_pending_approvals(limit=limit, offset=offset)


@router.get("/history")
def approval_history(
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    _: AuthenticatedUser = Depends(require_viewer),
) -> list[dict[str, Any]]:
    return list_decisions(limit=limit, offset=offset)


@router.post("/{recommendation_id}/approve")
def approve(
    recommendation_id: int,
    body: DecisionIn | None = None,
    user: AuthenticatedUser = Depends(require_admin),
) -> dict[str, Any]:
    comment = body.comment if body is not None else ""
    return approve_recommendation(recommendation_id, user.username, comment)


@router.post("/{recommendation_id}/reject")
def reject(
    recommendation_id: int,
    body: DecisionIn,
    user: AuthenticatedUser = Depends(require_admin),
) -> dict[str, Any]:
    return reject_recommendation(recommendation_id, user.username, body.comment)
