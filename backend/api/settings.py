"""Settings, event destinations, retention policies, and audit log routes (/api/v1/settings)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.api.deps import get_app_settings, get_telemetry, get_vault, record_audit
from backend.authentication.secrets import redact_dict
from backend.authentication.security import get_current_user, require_roles
from backend.database.models import AuditLog, EventDestination, SystemSetting, User
from backend.database.session import get_db
from backend.schemas.dto import DestinationCreateRequest
from engine.events.dispatchers import dispatch_to_destination

router = APIRouter(prefix="/api/v1/settings", tags=["settings"])


@router.get("")
async def get_settings_overview(
    request: Request,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    settings = get_app_settings(request)
    telemetry = get_telemetry(request)
    rows = (await db.execute(select(SystemSetting))).scalars().all()
    kv = {r.key: r.value_json for r in rows}
    return {
        "runtime_mode": settings.engine_mode,
        "data_dir": str(settings.data_dir),
        "max_upload_mb": settings.max_upload_mb,
        "gpus": telemetry.read_gpus(),
        "settings": kv,
    }


@router.put("")
async def update_settings(
    body: dict,
    admin: User = Depends(require_roles("admin")),
    db: AsyncSession = Depends(get_db),
):
    for k, v in body.items():
        row = (await db.execute(select(SystemSetting).where(SystemSetting.key == k))).scalar_one_or_none()
        if row:
            row.value_json = v
        else:
            db.add(SystemSetting(key=k, value_json=v))
    await record_audit(db, user=admin, action="update_settings", resource_type="settings", details={"keys": list(body.keys())})
    await db.commit()
    return {"updated": True}


@router.get("/destinations")
async def list_destinations(_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(EventDestination))).scalars().all()
    return [
        {
            "id": d.id,
            "name": d.name,
            "dest_type": d.dest_type,
            "config": redact_dict(d.config_json or {}),
            "enabled": d.enabled,
            "has_secrets": bool(d.encrypted_secrets),
        }
        for d in rows
    ]


@router.post("/destinations", status_code=201)
async def create_destination(
    body: DestinationCreateRequest,
    request: Request,
    admin: User = Depends(require_roles("admin", "operator")),
    db: AsyncSession = Depends(get_db),
):
    vault = get_vault(request)
    enc = vault.encrypt_dict(body.secrets) if body.secrets else ""
    dest = EventDestination(
        name=body.name,
        dest_type=body.dest_type,
        config_json=body.config,
        encrypted_secrets=enc,
        enabled=body.enabled,
    )
    db.add(dest)
    await record_audit(db, user=admin, action="create_destination", resource_type="event_destination", resource_id=dest.id)
    await db.commit()
    return {"id": dest.id, "name": dest.name, "dest_type": dest.dest_type, "enabled": dest.enabled}


@router.post("/destinations/{dest_id}/test")
async def test_destination(
    dest_id: str,
    request: Request,
    _admin: User = Depends(require_roles("admin", "operator")),
    db: AsyncSession = Depends(get_db),
):
    dest = (await db.execute(select(EventDestination).where(EventDestination.id == dest_id))).scalar_one_or_none()
    if not dest:
        raise HTTPException(status_code=404, detail="Destination not found.")
    vault = get_vault(request)
    cfg = dict(dest.config_json or {})
    if dest.encrypted_secrets:
        cfg.update(vault.decrypt_dict(dest.encrypted_secrets))
    ok, msg = await dispatch_to_destination(
        {"dest_type": dest.dest_type, "config": cfg},
        {"event_id": "test-event", "event_type": "destination_test", "severity": "info"},
        max_retries=1,
    )
    return {"delivered": ok, "message": msg}


@router.delete("/destinations/{dest_id}")
async def delete_destination(
    dest_id: str,
    admin: User = Depends(require_roles("admin")),
    db: AsyncSession = Depends(get_db),
):
    dest = (await db.execute(select(EventDestination).where(EventDestination.id == dest_id))).scalar_one_or_none()
    if not dest:
        raise HTTPException(status_code=404, detail="Destination not found.")
    await db.delete(dest)
    await record_audit(db, user=admin, action="delete_destination", resource_type="event_destination", resource_id=dest_id)
    await db.commit()
    return {"deleted": True}


@router.get("/audit-logs")
async def list_audit_logs(
    _admin: User = Depends(require_roles("admin")),
    db: AsyncSession = Depends(get_db),
):
    rows = (await db.execute(select(AuditLog).order_by(desc(AuditLog.timestamp)).limit(200))).scalars().all()
    return [
        {
            "id": a.id,
            "username": a.username,
            "action": a.action,
            "resource_type": a.resource_type,
            "resource_id": a.resource_id,
            "details": redact_dict(a.details_json or {}),
            "ip_address": a.ip_address,
            "timestamp": a.timestamp.isoformat() if a.timestamp else None,
        }
        for a in rows
    ]
