"""Native C/C++ GStreamer plugin upload and administrator approval routes (/api/v1/native-plugins)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.api.deps import get_app_settings, record_audit
from backend.authentication.security import get_current_user, require_roles
from backend.database.models import NativePlugin, User
from backend.database.session import get_db
from backend.services.storage import save_upload_file

router = APIRouter(prefix="/api/v1/native-plugins", tags=["native-plugins"])


@router.get("")
async def list_native_plugins(_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(NativePlugin))).scalars().all()
    return [
        {
            "id": p.id,
            "name": p.name,
            "gst_element_name": p.gst_element_name,
            "so_path": p.so_path,
            "approved": p.approved,
            "approved_by": p.approved_by,
            "compatible_deepstream": p.compatible_deepstream,
        }
        for p in rows
    ]


@router.post("/upload", status_code=201)
async def upload_native_plugin(
    request: Request,
    name: str = Form(...),
    gst_element_name: str = Form(...),
    compatible_deepstream: str = Form("8.0"),
    plugin_file: UploadFile = File(...),
    admin: User = Depends(require_roles("admin")),
    db: AsyncSession = Depends(get_db),
):
    settings = get_app_settings(request)
    saved = await save_upload_file(
        plugin_file,
        settings.native_plugins_dir,
        allowed_extensions={".so"},
        max_mb=100,
    )
    plugin = NativePlugin(
        name=name,
        gst_element_name=gst_element_name,
        so_path=str(saved.resolve()),
        approved=False,
        compatible_deepstream=compatible_deepstream,
    )
    db.add(plugin)
    await record_audit(db, user=admin, action="upload_native_plugin", resource_type="native_plugin", resource_id=gst_element_name)
    await db.commit()
    return {"id": plugin.id, "gst_element_name": plugin.gst_element_name, "approved": plugin.approved}


@router.post("/{plugin_id}/approve")
async def approve_native_plugin(
    plugin_id: str,
    admin: User = Depends(require_roles("admin")),
    db: AsyncSession = Depends(get_db),
):
    plugin = (await db.execute(select(NativePlugin).where(NativePlugin.id == plugin_id))).scalar_one_or_none()
    if not plugin:
        raise HTTPException(status_code=404, detail="Native plugin not found.")
    plugin.approved = True
    plugin.approved_by = admin.username
    await record_audit(db, user=admin, action="approve_native_plugin", resource_type="native_plugin", resource_id=plugin.id)
    await db.commit()
    return {"id": plugin.id, "approved": True, "approved_by": admin.username}
