"""Structured logs query endpoint (/api/v1/logs)."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Query, Request

from backend.api.deps import get_log_hub
from backend.authentication.security import get_current_user
from backend.database.models import User

router = APIRouter(prefix="/api/v1/logs", tags=["logs"])


@router.get("")
async def get_logs(
    request: Request,
    level: Optional[str] = Query(None),
    camera_id: Optional[str] = Query(None),
    pipeline_id: Optional[str] = Query(None),
    limit: int = Query(200, ge=1, le=1000),
    _user: User = Depends(get_current_user),
):
    hub = get_log_hub(request)
    return hub.query(level=level, camera_id=camera_id, pipeline_id=pipeline_id, limit=limit)
