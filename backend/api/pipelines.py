"""Pipeline CRUD, validation, deployment orchestration, and rollback routes (/api/v1/pipelines)."""

from __future__ import annotations

from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import delete, desc, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from backend.api.deps import get_app_settings, get_orchestrator, record_audit
from backend.authentication.security import get_current_user, require_roles
from backend.database.models import Camera, LogicModule, NativePlugin, Pipeline, PipelineDeployment, User
from backend.database.session import get_db
from backend.schemas.dto import PipelineUpsertRequest
from engine.pipeline.validator import PipelineValidator
from engine.schemas import PipelineConfig

router = APIRouter(prefix="/api/v1", tags=["pipelines"])


@router.get("/pipelines")
async def list_pipelines(_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(Pipeline))).scalars().all()
    return [
        {
            "id": p.id,
            "name": p.name,
            "description": p.description,
            "schema_version": p.schema_version,
            "config": p.config_json,
            "is_template": p.is_template,
            "version": p.version,
            "updated_at": p.updated_at.isoformat() if p.updated_at else None,
        }
        for p in rows
    ]


@router.post("/pipelines", status_code=201)
async def create_pipeline(
    body: PipelineUpsertRequest,
    user: User = Depends(require_roles("admin", "operator")),
    db: AsyncSession = Depends(get_db),
):
    pid = body.pipeline_id or f"pl_{uuid4().hex[:8]}"
    existing = (await db.execute(select(Pipeline).where(Pipeline.id == pid))).scalar_one_or_none()
    if existing:
        raise HTTPException(status_code=409, detail=f"Pipeline '{pid}' already exists.")
    cfg = dict(body.config)
    cfg["pipeline_id"] = pid
    cfg["name"] = body.name
    pl = Pipeline(
        id=pid,
        name=body.name,
        description=body.description,
        config_json=cfg,
        is_template=body.is_template,
        version=1,
    )
    db.add(pl)
    await record_audit(db, user=user, action="create_pipeline", resource_type="pipeline", resource_id=pid)
    await db.commit()
    return {"id": pl.id, "name": pl.name, "version": pl.version, "config": pl.config_json}


@router.put("/pipelines/{pipeline_id}")
async def update_pipeline(
    pipeline_id: str,
    body: PipelineUpsertRequest,
    user: User = Depends(require_roles("admin", "operator")),
    db: AsyncSession = Depends(get_db),
):
    pl = (await db.execute(select(Pipeline).where(Pipeline.id == pipeline_id))).scalar_one_or_none()
    if not pl:
        raise HTTPException(status_code=404, detail="Pipeline not found.")
    if pl.is_template:
        raise HTTPException(status_code=409, detail="Create a copy before editing a template pipeline.")
    cfg = dict(body.config)
    cfg["pipeline_id"] = pipeline_id
    cfg["name"] = body.name
    pl.name = body.name
    pl.description = body.description
    pl.config_json = cfg
    pl.version += 1
    await record_audit(db, user=user, action="update_pipeline", resource_type="pipeline", resource_id=pipeline_id)
    await db.commit()
    return {"id": pl.id, "name": pl.name, "version": pl.version, "config": pl.config_json}


@router.post("/pipelines/{pipeline_id}/duplicate", status_code=201)
async def duplicate_pipeline(
    pipeline_id: str,
    user: User = Depends(require_roles("admin", "operator")),
    db: AsyncSession = Depends(get_db),
):
    src = (await db.execute(select(Pipeline).where(Pipeline.id == pipeline_id))).scalar_one_or_none()
    if not src:
        raise HTTPException(status_code=404, detail="Pipeline not found.")
    new_id = f"{pipeline_id}_copy_{uuid4().hex[:4]}"
    cfg = dict(src.config_json)
    cfg["pipeline_id"] = new_id
    cfg["name"] = f"{src.name} (Copy)"
    dup = Pipeline(
        id=new_id,
        name=cfg["name"],
        description=src.description,
        config_json=cfg,
        is_template=False,
        version=1,
    )
    db.add(dup)
    await record_audit(db, user=user, action="duplicate_pipeline", resource_type="pipeline", resource_id=new_id)
    await db.commit()
    return {"id": dup.id, "name": dup.name, "config": dup.config_json}


@router.delete("/pipelines/{pipeline_id}")
async def delete_pipeline(
    pipeline_id: str,
    request: Request,
    user: User = Depends(require_roles("admin", "operator")),
    db: AsyncSession = Depends(get_db),
):
    pl = (await db.execute(select(Pipeline).where(Pipeline.id == pipeline_id))).scalar_one_or_none()
    if not pl:
        raise HTTPException(status_code=404, detail="Pipeline not found.")

    pl_name = pl.name
    orch = get_orchestrator(request)
    await orch.stop_pipeline(pipeline_id)

    await db.execute(update(Camera).where(Camera.assigned_pipeline_id == pipeline_id).values(assigned_pipeline_id=None))
    await db.execute(delete(PipelineDeployment).where(PipelineDeployment.pipeline_id == pipeline_id))
    await db.execute(delete(Pipeline).where(Pipeline.id == pipeline_id))

    await record_audit(
        db,
        user=user,
        action="delete_pipeline",
        resource_type="pipeline",
        resource_id=pipeline_id,
        details={"name": pl_name},
    )
    await db.commit()
    return {"deleted": True, "pipeline_id": pipeline_id}


@router.post("/pipelines/validate")
async def validate_pipeline(
    body: dict,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    try:
        cfg = PipelineConfig.model_validate(body)
    except Exception as exc:
        return {"valid": False, "errors": [str(exc)], "warnings": []}

    approved_probes = {
        m.id
        for m in (
            await db.execute(select(LogicModule).where(LogicModule.execution_mode == "probe", LogicModule.approved == True))  # noqa: E712
        )
        .scalars()
        .all()
    }
    approved_native = {
        p.gst_element_name
        for p in (await db.execute(select(NativePlugin).where(NativePlugin.approved == True))).scalars().all()  # noqa: E712
    }
    res = PipelineValidator().validate(
        cfg,
        approved_probe_ids=approved_probes,
        approved_native_plugins=approved_native,
        require_approvals=True,
    )
    return res.to_dict()


@router.post("/pipelines/{pipeline_id}/deploy")
async def deploy_pipeline(
    pipeline_id: str,
    request: Request,
    user: User = Depends(require_roles("admin", "operator")),
    db: AsyncSession = Depends(get_db),
):
    pl = (await db.execute(select(Pipeline).where(Pipeline.id == pipeline_id))).scalar_one_or_none()
    if not pl:
        raise HTTPException(status_code=404, detail="Pipeline not found.")

    cfg = PipelineConfig.model_validate(pl.config_json)
    approved_probes = {
        m.id
        for m in (
            await db.execute(select(LogicModule).where(LogicModule.execution_mode == "probe", LogicModule.approved == True))  # noqa: E712
        )
        .scalars()
        .all()
    }
    approved_native = {
        p.gst_element_name
        for p in (await db.execute(select(NativePlugin).where(NativePlugin.approved == True))).scalars().all()  # noqa: E712
    }
    val = PipelineValidator().validate(
        cfg,
        approved_probe_ids=approved_probes,
        approved_native_plugins=approved_native,
        require_approvals=True,
    )
    if not val.valid:
        raise HTTPException(status_code=400, detail={"message": "Pipeline validation failed", "errors": val.errors})

    settings = get_app_settings(request)
    dep = PipelineDeployment(
        pipeline_id=pl.id,
        pipeline_version=pl.version,
        config_snapshot_json=pl.config_json,
        status="starting",
        runtime_mode=settings.engine_mode,
        restart_policy=cfg.settings.restart_policy,
    )
    db.add(dep)
    await record_audit(db, user=user, action="deploy_pipeline", resource_type="pipeline", resource_id=pl.id)
    await db.commit()

    orch = get_orchestrator(request)
    managed = await orch.deploy_pipeline(pl.id, dep.id)
    return {
        "deployment_id": dep.id,
        "pipeline_id": pl.id,
        "status": "running",
        "worker_pid": managed.process.pid,
        "control_port": managed.control_port,
        "runtime_mode": settings.engine_mode,
    }


@router.post("/pipelines/{pipeline_id}/stop")
async def stop_pipeline(
    pipeline_id: str,
    request: Request,
    user: User = Depends(require_roles("admin", "operator")),
    db: AsyncSession = Depends(get_db),
):
    orch = get_orchestrator(request)
    await orch.stop_pipeline(pipeline_id)
    await record_audit(db, user=user, action="stop_pipeline", resource_type="pipeline", resource_id=pipeline_id)
    await db.commit()
    return {"pipeline_id": pipeline_id, "status": "stopped"}


@router.post("/pipelines/{pipeline_id}/restart")
async def restart_pipeline(
    pipeline_id: str,
    request: Request,
    user: User = Depends(require_roles("admin", "operator")),
    db: AsyncSession = Depends(get_db),
):
    orch = get_orchestrator(request)
    await orch.stop_pipeline(pipeline_id)
    return await deploy_pipeline(pipeline_id, request, user, db)


@router.post("/pipelines/{pipeline_id}/rollback")
async def rollback_pipeline(
    pipeline_id: str,
    request: Request,
    user: User = Depends(require_roles("admin", "operator")),
    db: AsyncSession = Depends(get_db),
):
    deps = (
        await db.execute(
            select(PipelineDeployment)
            .where(PipelineDeployment.pipeline_id == pipeline_id)
            .order_by(desc(PipelineDeployment.started_at))
        )
    ).scalars().all()
    if len(deps) < 2:
        raise HTTPException(status_code=400, detail="No previous deployment snapshot available for rollback.")
    prev = deps[1]
    pl = (await db.execute(select(Pipeline).where(Pipeline.id == pipeline_id))).scalar_one()
    pl.config_json = prev.config_snapshot_json
    pl.version += 1
    await db.commit()
    return await restart_pipeline(pipeline_id, request, user, db)


@router.get("/deployments")
async def list_deployments(request: Request, _user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    deps = (
        await db.execute(select(PipelineDeployment).order_by(desc(PipelineDeployment.started_at)).limit(50))
    ).scalars().all()
    orch = get_orchestrator(request)
    live_metrics = {m["deployment_id"]: m for m in orch.get_all_worker_metrics()}
    result = []
    for d in deps:
        is_active = d.id in live_metrics
        if is_active:
            effective_status = live_metrics[d.id]["status"]
        elif d.status in {"running", "starting"}:
            effective_status = "stopped"
        else:
            effective_status = d.status
        result.append(
            {
                "id": d.id,
                "pipeline_id": d.pipeline_id,
                "pipeline_version": d.pipeline_version,
                "status": effective_status,
                "is_active": is_active,
                "runtime_mode": d.runtime_mode,
                "worker_pid": d.worker_pid,
                "control_port": d.control_port,
                "restart_count": live_metrics[d.id]["restart_count"] if is_active else d.restart_count,
                "restart_policy": d.restart_policy,
                "last_error": d.last_error,
                "metrics": live_metrics.get(d.id, d.metrics_json),
                "started_at": d.started_at.isoformat() if d.started_at else None,
                "stopped_at": d.stopped_at.isoformat() if d.stopped_at else None,
            }
        )
    return result


@router.delete("/deployments/{deployment_id}")
async def delete_deployment(
    deployment_id: str,
    request: Request,
    user: User = Depends(require_roles("admin", "operator")),
    db: AsyncSession = Depends(get_db),
):
    dep = (
        await db.execute(select(PipelineDeployment).where(PipelineDeployment.id == deployment_id))
    ).scalar_one_or_none()
    if not dep:
        raise HTTPException(status_code=404, detail="Deployment not found.")

    pipeline_id = dep.pipeline_id
    pipeline_version = dep.pipeline_version

    orch = get_orchestrator(request)
    worker = orch.workers.get(pipeline_id)
    if worker and worker.deployment_id == deployment_id:
        await orch.stop_pipeline(pipeline_id)

    await db.execute(delete(PipelineDeployment).where(PipelineDeployment.id == deployment_id))
    await record_audit(
        db,
        user=user,
        action="delete_deployment",
        resource_type="deployment",
        resource_id=deployment_id,
        details={"pipeline_id": pipeline_id, "pipeline_version": pipeline_version},
    )
    await db.commit()
    return {"deleted": True, "deployment_id": deployment_id, "pipeline_id": pipeline_id}


@router.delete("/deployments")
async def cleanup_deployments(
    request: Request,
    include_running: bool = Query(False),
    user: User = Depends(require_roles("admin", "operator")),
    db: AsyncSession = Depends(get_db),
):
    orch = get_orchestrator(request)
    active_ids = {w.deployment_id for w in orch.workers.values()}

    if include_running:
        for pid in list(orch.workers.keys()):
            await orch.stop_pipeline(pid)
        res = await db.execute(delete(PipelineDeployment))
    elif active_ids:
        res = await db.execute(delete(PipelineDeployment).where(PipelineDeployment.id.not_in(active_ids)))
    else:
        res = await db.execute(delete(PipelineDeployment))

    deleted_count = int(res.rowcount or 0)
    await record_audit(
        db,
        user=user,
        action="cleanup_deployments",
        resource_type="deployment",
        details={"deleted_count": deleted_count, "include_running": include_running},
    )
    await db.commit()
    return {"deleted_count": deleted_count}
