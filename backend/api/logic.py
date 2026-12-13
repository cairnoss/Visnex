"""Custom logic module upload, manifest management, approval, rollback, and camera assignment routes."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.api.deps import get_app_settings, get_orchestrator, record_audit
from backend.authentication.security import get_current_user, require_roles
from backend.database.models import Camera, CameraLogicAssignment, LogicModule, LogicVersion, User
from backend.database.session import get_db
from backend.schemas.dto import LogicAssignmentUpdate
from backend.services.storage import safe_extract_zip, save_upload_file
from engine.plugins.loader import PluginLoader
from plugin_sdk.manifest import PluginManifest, validate_config_against_manifest

router = APIRouter(prefix="/api/v1/logic", tags=["logic"])


@router.get("")
async def list_logic(_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    mods = (await db.execute(select(LogicModule))).scalars().all()
    vers = (await db.execute(select(LogicVersion))).scalars().all()
    ver_by_mod: dict[str, list[dict]] = {}
    for v in vers:
        ver_by_mod.setdefault(v.logic_id, []).append(
            {
                "id": v.id,
                "version": v.version,
                "checksum_sha256": v.checksum_sha256,
                "manifest": v.manifest_json,
                "created_at": v.created_at.isoformat() if v.created_at else None,
            }
        )
    out = []
    for m in mods:
        versions = ver_by_mod.get(m.id, [])
        active_manifest = next((v["manifest"] for v in versions if v["version"] == m.active_version), {})
        out.append(
            {
                "id": m.id,
                "name": m.name,
                "description": m.description,
                "execution_mode": m.execution_mode,
                "attach_point": m.attach_point,
                "trust_level": m.trust_level,
                "approved": m.approved,
                "approved_by": m.approved_by,
                "active_version": m.active_version,
                "is_builtin": m.is_builtin,
                "manifest": active_manifest,
                "versions": versions,
            }
        )
    return out


@router.post("/upload", status_code=201)
async def upload_logic(
    request: Request,
    manifest_file: UploadFile | None = File(None),
    code_file: UploadFile | None = File(None),
    archive_file: UploadFile | None = File(None),
    user: User = Depends(require_roles("admin", "operator")),
    db: AsyncSession = Depends(get_db),
):
    """Upload a Mode A/B logic module (.py + manifest.json, or .zip). Never executes code in API process."""
    settings = get_app_settings(request)
    staging = settings.plugins_dir / "_staging"
    staging.mkdir(parents=True, exist_ok=True)

    if archive_file is not None:
        zip_path = await save_upload_file(archive_file, staging, allowed_extensions={".zip"}, max_mb=50)
        extract_dir = staging / zip_path.stem
        safe_extract_zip(zip_path, extract_dir)
        zip_path.unlink(missing_ok=True)
        m_path = extract_dir / "manifest.json"
        if not m_path.exists():
            raise HTTPException(status_code=400, detail="Archive must contain manifest.json at root.")
        manifest = PluginManifest.model_validate_json(m_path.read_text(encoding="utf-8"))
        py_src = (extract_dir / manifest.entrypoint).resolve()
        if not py_src.exists() or extract_dir.resolve() not in py_src.parents:
            raise HTTPException(status_code=400, detail=f"Entrypoint '{manifest.entrypoint}' missing in archive.")
        target_dir = settings.plugins_dir / manifest.id / manifest.version
        target_dir.mkdir(parents=True, exist_ok=True)
        for item in extract_dir.iterdir():
            dest = target_dir / item.name
            if item.is_file():
                dest.write_bytes(item.read_bytes())
    else:
        if manifest_file is None or code_file is None:
            raise HTTPException(status_code=400, detail="Provide either archive_file (.zip) or both manifest_file and code_file.")
        m_bytes = await manifest_file.read()
        try:
            manifest = PluginManifest.model_validate_json(m_bytes.decode("utf-8"))
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Invalid manifest.json: {exc}") from exc

        target_dir = settings.plugins_dir / manifest.id / manifest.version
        await save_upload_file(
            code_file,
            target_dir,
            allowed_extensions={".py"},
            max_mb=10,
            override_filename=manifest.entrypoint,
        )
        (target_dir / "manifest.json").write_text(
            json.dumps(manifest.model_dump(mode="json"), indent=2), encoding="utf-8"
        )

    entrypoint_path = target_dir / manifest.entrypoint
    checksum = PluginLoader.compute_sha256(entrypoint_path)

    # Mode B probes ALWAYS require explicit administrator approval
    is_admin = user.role == "admin"
    auto_approve = is_admin and manifest.execution_mode == "metadata"

    mod = (await db.execute(select(LogicModule).where(LogicModule.id == manifest.id))).scalar_one_or_none()
    if mod is None:
        mod = LogicModule(
            id=manifest.id,
            name=manifest.name,
            description=manifest.description,
            execution_mode=manifest.execution_mode,
            attach_point=manifest.attach_point,
            trust_level=manifest.trust_level,
            approved=auto_approve,
            approved_by=user.username if auto_approve else None,
            active_version=manifest.version,
            is_builtin=False,
        )
        db.add(mod)
    else:
        mod.name = manifest.name
        mod.description = manifest.description
        mod.execution_mode = manifest.execution_mode
        mod.attach_point = manifest.attach_point
        mod.trust_level = manifest.trust_level
        mod.active_version = manifest.version
        if manifest.execution_mode == "probe":
            mod.approved = False
            mod.approved_by = None

    existing_ver = (
        await db.execute(
            select(LogicVersion).where(
                LogicVersion.logic_id == manifest.id, LogicVersion.version == manifest.version
            )
        )
    ).scalar_one_or_none()
    if existing_ver:
        existing_ver.plugin_dir = str(target_dir.resolve())
        existing_ver.entrypoint_path = str(entrypoint_path.resolve())
        existing_ver.manifest_json = manifest.model_dump(mode="json")
        existing_ver.checksum_sha256 = checksum
    else:
        db.add(
            LogicVersion(
                logic_id=manifest.id,
                version=manifest.version,
                plugin_dir=str(target_dir.resolve()),
                entrypoint_path=str(entrypoint_path.resolve()),
                manifest_json=manifest.model_dump(mode="json"),
                checksum_sha256=checksum,
            )
        )

    await record_audit(
        db,
        user=user,
        action="upload_logic",
        resource_type="logic_module",
        resource_id=manifest.id,
        details={"version": manifest.version, "execution_mode": manifest.execution_mode},
    )
    await db.commit()
    return {"id": mod.id, "version": mod.active_version, "approved": mod.approved, "execution_mode": mod.execution_mode}


@router.put("/{logic_id}/manifest")
async def update_manifest(
    logic_id: str,
    body: dict,
    user: User = Depends(require_roles("admin", "operator")),
    db: AsyncSession = Depends(get_db),
):
    mod = (await db.execute(select(LogicModule).where(LogicModule.id == logic_id))).scalar_one_or_none()
    if not mod:
        raise HTTPException(status_code=404, detail="Logic module not found.")
    manifest = PluginManifest.model_validate(body)
    if manifest.id != logic_id:
        raise HTTPException(status_code=400, detail="Manifest id cannot differ from logic_id.")
    ver = (
        await db.execute(
            select(LogicVersion).where(LogicVersion.logic_id == logic_id, LogicVersion.version == mod.active_version)
        )
    ).scalar_one()
    ver.manifest_json = manifest.model_dump(mode="json")
    Path(ver.plugin_dir, "manifest.json").write_text(json.dumps(ver.manifest_json, indent=2), encoding="utf-8")
    mod.name = manifest.name
    mod.description = manifest.description
    mod.attach_point = manifest.attach_point
    await record_audit(db, user=user, action="update_manifest", resource_type="logic_module", resource_id=logic_id)
    await db.commit()
    return {"updated": True, "manifest": ver.manifest_json}


@router.post("/{logic_id}/approve")
async def approve_logic(
    logic_id: str,
    admin: User = Depends(require_roles("admin")),
    db: AsyncSession = Depends(get_db),
):
    mod = (await db.execute(select(LogicModule).where(LogicModule.id == logic_id))).scalar_one_or_none()
    if not mod:
        raise HTTPException(status_code=404, detail="Logic module not found.")
    mod.approved = True
    mod.approved_by = admin.username
    await record_audit(db, user=admin, action="approve_logic", resource_type="logic_module", resource_id=logic_id)
    await db.commit()
    return {"id": mod.id, "approved": True, "approved_by": admin.username}


@router.post("/{logic_id}/rollback/{version}")
async def rollback_logic(
    logic_id: str,
    version: str,
    admin: User = Depends(require_roles("admin")),
    db: AsyncSession = Depends(get_db),
):
    mod = (await db.execute(select(LogicModule).where(LogicModule.id == logic_id))).scalar_one_or_none()
    ver = (
        await db.execute(
            select(LogicVersion).where(LogicVersion.logic_id == logic_id, LogicVersion.version == version)
        )
    ).scalar_one_or_none()
    if not mod or not ver:
        raise HTTPException(status_code=404, detail="Logic module or target version not found.")
    mod.active_version = version
    await record_audit(db, user=admin, action="rollback_logic", resource_type="logic_module", resource_id=logic_id, details={"version": version})
    await db.commit()
    return {"id": mod.id, "active_version": version}


@router.get("/assignments")
async def list_assignments(_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(CameraLogicAssignment))).scalars().all()
    return [
        {
            "id": r.id,
            "camera_id": r.camera_id,
            "logic_id": r.logic_id,
            "enabled": r.enabled,
            "parameters": r.parameters_json,
            "priority": r.priority,
        }
        for r in rows
    ]


@router.put("/assignments/{camera_id}")
async def update_camera_assignments(
    camera_id: str,
    body: LogicAssignmentUpdate,
    request: Request,
    user: User = Depends(require_roles("admin", "operator")),
    db: AsyncSession = Depends(get_db),
):
    cam = (await db.execute(select(Camera).where(Camera.id == camera_id))).scalar_one_or_none()
    if not cam:
        raise HTTPException(status_code=404, detail="Camera not found.")

    old = (
        await db.execute(select(CameraLogicAssignment).where(CameraLogicAssignment.camera_id == camera_id))
    ).scalars().all()
    retained_ids = {item.logic_id for item in body.assignments}
    removed = {row.logic_id: row.parameters_json for row in old if row.logic_id not in retained_ids}
    for row in old:
        await db.delete(row)

    orch = get_orchestrator(request)
    saved = []
    for item in body.assignments:
        mod = (await db.execute(select(LogicModule).where(LogicModule.id == item.logic_id))).scalar_one_or_none()
        if not mod:
            raise HTTPException(status_code=404, detail=f"Logic module '{item.logic_id}' not found.")
        ver = (
            await db.execute(
                select(LogicVersion).where(
                    LogicVersion.logic_id == mod.id, LogicVersion.version == mod.active_version
                )
            )
        ).scalar_one()
        manifest = PluginManifest.model_validate(ver.manifest_json)
        try:
            validated_params = validate_config_against_manifest(manifest, item.parameters)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=f"Invalid parameters for '{item.logic_id}': {exc}") from exc

        row = CameraLogicAssignment(
            camera_id=camera_id,
            logic_id=item.logic_id,
            enabled=item.enabled,
            parameters_json=validated_params,
            priority=item.priority,
        )
        db.add(row)
        saved.append({"logic_id": row.logic_id, "enabled": row.enabled, "parameters": validated_params, "priority": row.priority})
        await orch.hot_reload_logic(camera_id, row.logic_id, validated_params, row.enabled)

    await record_audit(db, user=user, action="assign_logic", resource_type="camera", resource_id=camera_id)
    await db.commit()
    for logic_id, parameters in removed.items():
        await orch.hot_reload_logic(camera_id, logic_id, parameters, enabled=False)
    return {"camera_id": camera_id, "assignments": saved}
