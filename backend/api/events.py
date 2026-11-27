"""Event history, filtering, acknowledgement, snapshot retrieval, and worker ingest routes."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.responses import FileResponse
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.api.deps import get_app_settings, record_audit
from backend.authentication.security import get_current_user, require_roles
from backend.database.models import Event, User
from backend.database.session import get_db

router = APIRouter(prefix="/api/v1/events", tags=["events"])


@router.get("")
async def list_events(
    camera_id: Optional[str] = Query(None),
    pipeline_id: Optional[str] = Query(None),
    event_type: Optional[str] = Query(None),
    severity: Optional[str] = Query(None),
    acknowledged: Optional[bool] = Query(None),
    limit: int = Query(100, ge=1, le=500),
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(Event).order_by(desc(Event.timestamp)).limit(limit)
    if camera_id:
        stmt = stmt.where(Event.camera_id == camera_id)
    if pipeline_id:
        stmt = stmt.where(Event.pipeline_id == pipeline_id)
    if event_type:
        stmt = stmt.where(Event.event_type == event_type)
    if severity:
        stmt = stmt.where(Event.severity == severity)
    if acknowledged is not None:
        stmt = stmt.where(Event.acknowledged == acknowledged)

    rows = (await db.execute(stmt)).scalars().all()
    return [
        {
            "event_id": e.id,
            "event_type": e.event_type,
            "camera_id": e.camera_id,
            "pipeline_id": e.pipeline_id,
            "logic_id": e.logic_id,
            "timestamp": e.timestamp.isoformat() if e.timestamp else None,
            "severity": e.severity,
            "tracking_id": e.tracking_id,
            "metadata": e.metadata_json,
            "snapshot_url": f"/api/v1/events/{e.id}/snapshot" if e.snapshot_path else None,
            "acknowledged": e.acknowledged,
            "acknowledged_by": e.acknowledged_by,
        }
        for e in rows
    ]


@router.post("/ingest", status_code=202)
async def ingest_event(
    body: dict,
    request: Request,
    x_worker_token: str | None = Header(default=None),
    db: AsyncSession = Depends(get_db),
):
    settings = get_app_settings(request)
    if x_worker_token != settings.internal_worker_token:
        raise HTTPException(status_code=401, detail="Invalid worker ingest token.")

    eid = str(body.get("event_id") or "")
    ts_raw = body.get("timestamp")
    ts = datetime.fromisoformat(ts_raw) if isinstance(ts_raw, str) else datetime.now(timezone.utc)
    snap_path = None
    if body.get("snapshot_url"):
        candidate = settings.snapshots_dir / f"{eid}.jpg"
        if candidate.exists():
            snap_path = str(candidate.resolve())

    ev = Event(
        id=eid,
        event_type=str(body.get("event_type", "analytics_event")),
        camera_id=str(body.get("camera_id", "")),
        pipeline_id=str(body.get("pipeline_id", "")),
        logic_id=str(body.get("logic_id", "")),
        timestamp=ts,
        severity=str(body.get("severity", "info")),
        tracking_id=body.get("tracking_id"),
        metadata_json=body.get("metadata") or {},
        snapshot_path=snap_path,
    )
    db.add(ev)
    await db.commit()

    # Fan out to live WebSocket event subscribers
    subs = getattr(request.app.state, "event_subscribers", set())
    payload = {
        "event_id": ev.id,
        "event_type": ev.event_type,
        "camera_id": ev.camera_id,
        "pipeline_id": ev.pipeline_id,
        "logic_id": ev.logic_id,
        "timestamp": ev.timestamp.isoformat(),
        "severity": ev.severity,
        "tracking_id": ev.tracking_id,
        "metadata": ev.metadata_json,
        "snapshot_url": f"/api/v1/events/{ev.id}/snapshot" if snap_path else None,
        "acknowledged": False,
    }
    for q in list(subs):
        try:
            q.put_nowait(payload)
        except Exception:
            pass
    return {"accepted": True, "event_id": ev.id}


@router.post("/{event_id}/acknowledge")
async def acknowledge_event(
    event_id: str,
    user: User = Depends(require_roles("admin", "operator")),
    db: AsyncSession = Depends(get_db),
):
    ev = (await db.execute(select(Event).where(Event.id == event_id))).scalar_one_or_none()
    if not ev:
        raise HTTPException(status_code=404, detail="Event not found.")
    ev.acknowledged = True
    ev.acknowledged_by = user.username
    ev.acknowledged_at = datetime.now(timezone.utc)
    await record_audit(db, user=user, action="acknowledge_event", resource_type="event", resource_id=event_id)
    await db.commit()
    return {"event_id": ev.id, "acknowledged": True, "acknowledged_by": user.username}


@router.get("/{event_id}/snapshot")
async def get_event_snapshot(
    event_id: str,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    ev = (await db.execute(select(Event).where(Event.id == event_id))).scalar_one_or_none()
    if not ev or not ev.snapshot_path or not Path(ev.snapshot_path).exists():
        raise HTTPException(status_code=404, detail="Snapshot not found.")
    return FileResponse(ev.snapshot_path, media_type="image/jpeg")
