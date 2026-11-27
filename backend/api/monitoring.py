"""System monitoring and metrics overview endpoints (/api/v1/monitoring)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.api.deps import get_orchestrator, get_telemetry
from backend.authentication.security import get_current_user
from backend.database.models import Camera, Event, PipelineDeployment, User
from backend.database.session import get_db

router = APIRouter(prefix="/api/v1/monitoring", tags=["monitoring"])


@router.get("/overview")
async def monitoring_overview(
    request: Request,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    telemetry = get_telemetry(request)
    orch = get_orchestrator(request)

    total_cams = (await db.execute(select(func.count()).select_from(Camera))).scalar_one()
    online_cams = (
        await db.execute(select(func.count()).select_from(Camera).where(Camera.status == "online"))
    ).scalar_one()
    recent_events = (await db.execute(select(func.count()).select_from(Event))).scalar_one()

    snap = telemetry.collect_snapshot(orch.get_all_worker_metrics())
    snap["cameras"] = {
        "total": total_cams,
        "online": online_cams,
        "offline": max(0, total_cams - online_cams),
    }
    snap["total_events"] = recent_events
    return snap


@router.get("/metrics-history")
async def metrics_history(request: Request, _user: User = Depends(get_current_user)):
    telemetry = get_telemetry(request)
    return list(telemetry.history)
