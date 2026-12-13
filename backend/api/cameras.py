"""Camera management, credential encryption, RTSP testing, and ROI routes (/api/v1/cameras)."""

from __future__ import annotations

import io
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from PIL import Image, ImageDraw
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.api.deps import get_app_settings, get_orchestrator, get_vault, record_audit
from backend.authentication.security import get_current_user, require_roles
from backend.database.models import (
    AIModel,
    Camera,
    CameraGroup,
    CameraLogicAssignment,
    Pipeline,
    PipelineDeployment,
    ROIConfig,
    User,
)
from backend.database.session import get_db
from backend.schemas.dto import CameraCreate, CameraGroupCreate, CameraUpdate, ROIUpdateRequest
from engine.sources.rtsp import (
    inject_rtsp_credentials,
    probe_rtsp_connectivity,
    redact_rtsp_url,
    strip_rtsp_credentials,
)

router = APIRouter(prefix="/api/v1/cameras", tags=["cameras"])


def _serialize_camera(cam: Camera) -> dict:
    return {
        "id": cam.id,
        "name": cam.name,
        "rtsp_url": redact_rtsp_url(cam.rtsp_url),
        "has_credentials": bool(cam.encrypted_credentials),
        "location": cam.location,
        "description": cam.description,
        "width": cam.width,
        "height": cam.height,
        "expected_fps": cam.expected_fps,
        "transport_protocol": cam.transport_protocol,
        "reconnect_interval_sec": cam.reconnect_interval_sec,
        "latency_ms": cam.latency_ms,
        "enabled": cam.enabled,
        "group_id": cam.group_id,
        "assigned_pipeline_id": cam.assigned_pipeline_id,
        "assigned_models": cam.assigned_models_json or [],
        "status": cam.status,
        "current_fps": cam.current_fps,
        "last_frame_at": cam.last_frame_at.isoformat() if cam.last_frame_at else None,
        "created_at": cam.created_at.isoformat() if cam.created_at else None,
    }


@router.get("/groups")
async def list_groups(_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    groups = (await db.execute(select(CameraGroup))).scalars().all()
    return [{"id": g.id, "name": g.name, "description": g.description} for g in groups]


@router.post("/groups", status_code=201)
async def create_group(
    body: CameraGroupCreate,
    user: User = Depends(require_roles("admin", "operator")),
    db: AsyncSession = Depends(get_db),
):
    existing = (await db.execute(select(CameraGroup).where(CameraGroup.name == body.name))).scalar_one_or_none()
    if existing:
        raise HTTPException(status_code=409, detail="Camera group already exists.")
    grp = CameraGroup(name=body.name, description=body.description)
    db.add(grp)
    await record_audit(db, user=user, action="create_camera_group", resource_type="camera_group", resource_id=grp.id)
    await db.commit()
    return {"id": grp.id, "name": grp.name, "description": grp.description}


@router.get("")
async def list_cameras(_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    cams = (await db.execute(select(Camera))).scalars().all()
    return [_serialize_camera(c) for c in cams]


@router.post("", status_code=201)
async def create_camera(
    body: CameraCreate,
    request: Request,
    user: User = Depends(require_roles("admin", "operator")),
    db: AsyncSession = Depends(get_db),
):
    clean_url, url_user, url_pass = strip_rtsp_credentials(body.rtsp_url)
    username = body.username or url_user
    password = body.password or url_pass
    vault = get_vault(request)
    enc = vault.encrypt_dict({"username": username, "password": password}) if (username or password) else ""

    cam = Camera(
        name=body.name,
        rtsp_url=clean_url,
        encrypted_credentials=enc,
        location=body.location,
        description=body.description,
        width=body.width,
        height=body.height,
        expected_fps=body.expected_fps,
        transport_protocol=body.transport_protocol,
        reconnect_interval_sec=body.reconnect_interval_sec,
        latency_ms=body.latency_ms,
        enabled=body.enabled,
        group_id=body.group_id,
        assigned_models_json=body.assigned_models,
    )
    db.add(cam)
    await record_audit(
        db,
        user=user,
        action="create_camera",
        resource_type="camera",
        resource_id=cam.id,
        details={"name": cam.name, "rtsp_url": redact_rtsp_url(clean_url)},
    )
    await db.commit()
    return _serialize_camera(cam)


@router.get("/{camera_id}")
async def get_camera(camera_id: str, _user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    cam = (await db.execute(select(Camera).where(Camera.id == camera_id))).scalar_one_or_none()
    if not cam:
        raise HTTPException(status_code=404, detail="Camera not found.")
    rois = (await db.execute(select(ROIConfig).where(ROIConfig.camera_id == camera_id))).scalars().all()
    assigns = (
        await db.execute(
            select(CameraLogicAssignment)
            .where(CameraLogicAssignment.camera_id == camera_id)
            .order_by(CameraLogicAssignment.updated_at, CameraLogicAssignment.id)
        )
    ).scalars().all()

    data = _serialize_camera(cam)
    data["rois"] = [
        {
            "id": r.id,
            "name": r.name,
            "roi_type": r.roi_type,
            "points": r.points_json,
            "color": r.color,
            "assigned_logic_ids": r.assigned_logic_ids_json,
            "direction_metadata": r.direction_metadata_json,
        }
        for r in rois
    ]
    data["logic_assignments"] = [
        {
            "logic_id": a.logic_id,
            "enabled": a.enabled,
            "parameters": a.parameters_json,
            "priority": a.priority,
        }
        for a in assigns
    ]
    return data


@router.put("/{camera_id}")
async def update_camera(
    camera_id: str,
    body: CameraUpdate,
    request: Request,
    user: User = Depends(require_roles("admin", "operator")),
    db: AsyncSession = Depends(get_db),
):
    cam = (await db.execute(select(Camera).where(Camera.id == camera_id))).scalar_one_or_none()
    if not cam:
        raise HTTPException(status_code=404, detail="Camera not found.")

    vault = get_vault(request)
    if body.rtsp_url is not None:
        clean_url, url_u, url_p = strip_rtsp_credentials(body.rtsp_url)
        cam.rtsp_url = clean_url
        if url_u or url_p:
            cam.encrypted_credentials = vault.encrypt_dict({"username": url_u, "password": url_p})

    if body.username is not None or body.password is not None:
        existing = vault.decrypt_dict(cam.encrypted_credentials) if cam.encrypted_credentials else {}
        if body.username is not None:
            existing["username"] = body.username
        if body.password is not None:
            existing["password"] = body.password
        cam.encrypted_credentials = vault.encrypt_dict(existing)

    for field_name in (
        "name",
        "location",
        "description",
        "width",
        "height",
        "expected_fps",
        "transport_protocol",
        "reconnect_interval_sec",
        "latency_ms",
        "enabled",
        "group_id",
    ):
        val = getattr(body, field_name)
        if val is not None:
            setattr(cam, field_name, val)

    if body.assigned_models is not None:
        cam.assigned_models_json = body.assigned_models

    await record_audit(db, user=user, action="update_camera", resource_type="camera", resource_id=cam.id)
    await db.commit()
    return _serialize_camera(cam)


@router.delete("/{camera_id}")
async def delete_camera(
    camera_id: str,
    user: User = Depends(require_roles("admin", "operator")),
    db: AsyncSession = Depends(get_db),
):
    cam = (await db.execute(select(Camera).where(Camera.id == camera_id))).scalar_one_or_none()
    if not cam:
        raise HTTPException(status_code=404, detail="Camera not found.")
    await db.delete(cam)
    await record_audit(db, user=user, action="delete_camera", resource_type="camera", resource_id=camera_id)
    await db.commit()
    return {"deleted": True}


@router.post("/{camera_id}/test")
async def test_camera(
    camera_id: str,
    request: Request,
    _user: User = Depends(require_roles("admin", "operator")),
    db: AsyncSession = Depends(get_db),
):
    cam = (await db.execute(select(Camera).where(Camera.id == camera_id))).scalar_one_or_none()
    if not cam:
        raise HTTPException(status_code=404, detail="Camera not found.")
    vault = get_vault(request)
    creds = vault.decrypt_dict(cam.encrypted_credentials) if cam.encrypted_credentials else {}
    full_url = inject_rtsp_credentials(cam.rtsp_url, creds.get("username"), creds.get("password"))
    probe = await probe_rtsp_connectivity(full_url)
    cam.status = "online" if probe.reachable else "offline"
    await db.commit()
    return {
        "camera_id": cam.id,
        "reachable": probe.reachable,
        "latency_ms": probe.latency_ms,
        "redacted_url": probe.redacted_url,
        "rtsp_status": probe.rtsp_status,
        "error": probe.error,
    }


@router.post("/{camera_id}/quick-deploy")
async def quick_deploy_camera_ai(
    camera_id: str,
    request: Request,
    user: User = Depends(require_roles("admin", "operator")),
    db: AsyncSession = Depends(get_db),
):
    """Create/update a single-camera DeepStream AI pipeline for this camera and deploy its worker."""
    cam = (await db.execute(select(Camera).where(Camera.id == camera_id))).scalar_one_or_none()
    if not cam:
        raise HTTPException(status_code=404, detail="Camera not found.")

    models = (await db.execute(select(AIModel))).scalars().all()
    primary = next((m for m in models if m.role == "primary"), models[0] if models else None)
    model_id = primary.id if primary else "deepstream_trafficcamnet"

    pipeline_id = f"cam_ai_{cam.id[:8]}"
    cfg = {
        "schema_version": "1.0",
        "pipeline_id": pipeline_id,
        "name": f"AI Detection — {cam.name}",
        "description": f"Auto-configured DeepStream AI pipeline for {cam.name}",
        "settings": {
            "gpu_id": 0,
            "batch_size": 1,
            "mux_width": cam.width or 1280,
            "mux_height": cam.height or 720,
            "restart_policy": "on-failure",
            "max_queue_size": 32,
            "backpressure_policy": "drop_oldest",
        },
        "nodes": [
            {
                "id": "cam_src",
                "type": "rtsp_camera",
                "label": cam.name,
                "position": {"x": 60, "y": 140},
                "config": {"camera_id": cam.id},
            },
            {
                "id": "mux_1",
                "type": "streammux",
                "label": "Stream Mux",
                "position": {"x": 280, "y": 140},
                "config": {"batch_size": 1},
            },
            {
                "id": "pgie_1",
                "type": "object_detector",
                "label": f"Detector ({model_id})",
                "position": {"x": 510, "y": 140},
                "config": {"model_id": model_id, "batch_size": 1, "interval": 0},
            },
            {
                "id": "tracker_1",
                "type": "tracker",
                "label": "NvDCF Tracker",
                "position": {"x": 740, "y": 140},
                "config": {"tracker_type": "NvDCF", "tracker_width": 640, "tracker_height": 384},
            },
            {
                "id": "preview_out",
                "type": "live_preview",
                "label": "Live Dual-Feed Preview",
                "position": {"x": 980, "y": 140},
                "config": {},
            },
        ],
        "edges": [
            {"id": "e1", "source": "cam_src", "target": "mux_1"},
            {"id": "e2", "source": "mux_1", "target": "pgie_1"},
            {"id": "e3", "source": "pgie_1", "target": "tracker_1"},
            {"id": "e4", "source": "tracker_1", "target": "preview_out"},
        ],
    }

    pl = (await db.execute(select(Pipeline).where(Pipeline.id == pipeline_id))).scalar_one_or_none()
    if pl is None:
        pl = Pipeline(
            id=pipeline_id,
            name=cfg["name"],
            description=cfg["description"],
            config_json=cfg,
            is_template=False,
            version=1,
        )
        db.add(pl)
    else:
        pl.name = cfg["name"]
        pl.config_json = cfg
        pl.version += 1

    cam.assigned_pipeline_id = pipeline_id
    settings = get_app_settings(request)
    dep = PipelineDeployment(
        pipeline_id=pipeline_id,
        pipeline_version=pl.version,
        config_snapshot_json=cfg,
        status="starting",
        runtime_mode=settings.engine_mode,
        restart_policy="on-failure",
    )
    db.add(dep)
    await record_audit(db, user=user, action="quick_deploy_camera", resource_type="camera", resource_id=cam.id)
    await db.commit()

    if hasattr(request.app.state, "direct_preview"):
        request.app.state.direct_preview.stop_camera(cam.id)

    orch = get_orchestrator(request)
    managed = await orch.deploy_pipeline(pipeline_id, dep.id)
    return {
        "pipeline_id": pipeline_id,
        "deployment_id": dep.id,
        "worker_pid": managed.process.pid,
        "model_id": model_id,
        "runtime_mode": settings.engine_mode,
    }


@router.get("/{camera_id}/snapshot")
async def get_snapshot(
    camera_id: str,
    request: Request,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    cam = (await db.execute(select(Camera).where(Camera.id == camera_id))).scalar_one_or_none()
    if not cam:
        raise HTTPException(status_code=404, detail="Camera not found.")

    orch = get_orchestrator(request)
    frame_bytes = await orch.fetch_camera_frame(camera_id)
    if frame_bytes:
        return Response(content=frame_bytes, media_type="image/jpeg")

    # Fallback placeholder snapshot annotated with camera info when pipeline is not currently streaming
    img = Image.new("RGB", (640, 360), (16, 22, 31))
    draw = ImageDraw.Draw(img)
    draw.rectangle([1, 1, 638, 358], outline="#1E2936", width=2)
    draw.text((24, 150), f"Camera: {cam.name} ({cam.id})", fill="#E6EDF3")
    draw.text((24, 175), "No active pipeline frame yet — deploy a pipeline or configure ROIs on canvas.", fill="#94A3B8")
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=80)
    return Response(content=buf.getvalue(), media_type="image/jpeg")


@router.get("/{camera_id}/rois")
async def list_rois(camera_id: str, _user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    rois = (await db.execute(select(ROIConfig).where(ROIConfig.camera_id == camera_id))).scalars().all()
    return [
        {
            "id": r.id,
            "name": r.name,
            "roi_type": r.roi_type,
            "points": r.points_json,
            "color": r.color,
            "assigned_logic_ids": r.assigned_logic_ids_json,
            "direction_metadata": r.direction_metadata_json,
        }
        for r in rois
    ]


@router.put("/{camera_id}/rois")
async def replace_rois(
    camera_id: str,
    body: ROIUpdateRequest,
    user: User = Depends(require_roles("admin", "operator")),
    db: AsyncSession = Depends(get_db),
):
    cam = (await db.execute(select(Camera).where(Camera.id == camera_id))).scalar_one_or_none()
    if not cam:
        raise HTTPException(status_code=404, detail="Camera not found.")

    existing = (await db.execute(select(ROIConfig).where(ROIConfig.camera_id == camera_id))).scalars().all()
    for r in existing:
        await db.delete(r)

    created = []
    for item in body.rois:
        rid = item.id or str(uuid4())
        r = ROIConfig(
            id=rid,
            camera_id=camera_id,
            name=item.name,
            roi_type=item.roi_type,
            points_json=item.points,
            color=item.color,
            assigned_logic_ids_json=item.assigned_logic_ids,
            direction_metadata_json=item.direction_metadata,
        )
        db.add(r)
        created.append(
            {
                "id": r.id,
                "name": r.name,
                "roi_type": r.roi_type,
                "points": r.points_json,
                "color": r.color,
                "assigned_logic_ids": r.assigned_logic_ids_json,
                "direction_metadata": r.direction_metadata_json,
            }
        )

    await record_audit(db, user=user, action="update_rois", resource_type="camera", resource_id=camera_id)
    await db.commit()
    return {"camera_id": camera_id, "rois": created}
