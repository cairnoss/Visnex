"""AI model registry, upload, validation, nvinfer config generation, and TensorRT build routes (/api/v1/models)."""

from __future__ import annotations

import json
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.api.deps import get_app_settings, get_engine_builder, record_audit
from backend.authentication.security import get_current_user, require_roles
from backend.database.models import AIModel, ModelVersion, User
from backend.database.session import get_db
from backend.services.storage import save_upload_file
from engine.inference.config_generator import NvInferConfigSpec, write_nvinfer_config
from engine.inference.tensorrt_builder import validate_model_artifact

router = APIRouter(prefix="/api/v1/models", tags=["models"])


@router.get("")
async def list_models(
    request: Request,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    builder = get_engine_builder(request)
    models = (await db.execute(select(AIModel))).scalars().all()
    versions = (await db.execute(select(ModelVersion))).scalars().all()
    by_model: dict[str, list[dict]] = {}
    for v in versions:
        by_model.setdefault(v.model_id, []).append(
            {
                "id": v.id,
                "version": v.version,
                "precision": v.precision,
                "validation_status": v.validation_status,
                "engine_build_status": v.engine_build_status,
                "onnx_path": v.onnx_path,
                "engine_path": v.engine_path,
                "config_path": v.config_path,
                "labels_path": v.labels_path,
                "metadata": v.metadata_json,
            }
        )
    return [
        {
            "id": m.id,
            "name": m.name,
            "model_type": m.model_type,
            "role": m.role,
            "framework": m.framework,
            "active_version": m.active_version,
            "labels": m.labels_json,
            "config": m.config_json,
            "build_job": builder.get_job(m.id),
            "versions": by_model.get(m.id, []),
        }
        for m in models
    ]


@router.post("/upload", status_code=201)
async def upload_model(
    request: Request,
    name: str = Form(...),
    version: str = Form("1.0.0"),
    model_type: str = Form("detection"),
    role: str = Form("primary"),
    precision: str = Form("fp16"),
    metadata_json: str = Form("{}"),
    model_file: UploadFile = File(...),
    config_file: UploadFile | None = File(None),
    labels_file: UploadFile | None = File(None),
    parser_lib: UploadFile | None = File(None),
    user: User = Depends(require_roles("admin", "operator")),
    db: AsyncSession = Depends(get_db),
):
    settings = get_app_settings(request)
    try:
        meta = json.loads(metadata_json)
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=400, detail=f"Invalid metadata_json: {exc}") from exc

    existing = (await db.execute(select(AIModel).where(AIModel.name == name))).scalar_one_or_none()
    model_id = existing.id if existing else str(uuid4())
    version_dir = settings.models_dir / model_id / version

    saved_model = await save_upload_file(
        model_file,
        version_dir,
        allowed_extensions={".onnx", ".engine", ".plan", ".trt"},
        max_mb=settings.max_upload_mb,
    )
    saved_cfg = (
        await save_upload_file(
            config_file,
            version_dir,
            allowed_extensions={".txt", ".cfg", ".ini", ".yml", ".yaml"},
            max_mb=10,
        )
        if config_file
        else None
    )
    saved_labels = (
        await save_upload_file(labels_file, version_dir, allowed_extensions={".txt"}, max_mb=5)
        if labels_file
        else None
    )
    saved_parser = (
        await save_upload_file(parser_lib, version_dir, allowed_extensions={".so"}, max_mb=100)
        if parser_lib
        else None
    )

    val = validate_model_artifact(saved_model, saved_cfg, saved_labels)
    labels_list = (
        [ln.strip() for ln in saved_labels.read_text(encoding="utf-8").splitlines() if ln.strip()]
        if saved_labels and saved_labels.exists()
        else list(meta.get("labels", []))
    )

    # Auto-generate DeepStream nvinfer config if none uploaded
    if saved_cfg is None:
        spec = NvInferConfigSpec(
            gie_unique_id=1 if role == "primary" else 2,
            role=role,
            model_type=model_type,
            onnx_file=str(saved_model.resolve()) if val.framework == "onnx" else None,
            model_engine_file=str(saved_model.resolve()) if val.framework == "tensorrt" else None,
            labelfile_path=str(saved_labels.resolve()) if saved_labels else None,
            batch_size=int(meta.get("batch_size", 1)),
            interval=int(meta.get("interval", 0)),
            precision=precision,
            infer_dims=str(meta.get("infer_dims", "3;640;640")),
            num_detected_classes=max(1, len(labels_list) or int(meta.get("num_detected_classes", 80))),
            confidence_threshold=float(meta.get("confidence_threshold", 0.4)),
            nms_iou_threshold=float(meta.get("nms_iou_threshold", 0.45)),
            custom_lib_path=str(saved_parser.resolve()) if saved_parser else None,
            parse_bbox_func_name=meta.get("parse_bbox_func_name"),
        )
        saved_cfg = write_nvinfer_config(spec, version_dir / "nvinfer_config.txt")

    if existing is None:
        existing = AIModel(
            id=model_id,
            name=name,
            model_type=model_type,
            role=role,
            framework=val.framework,
            active_version=version,
            labels_json=labels_list,
            config_json=meta,
        )
        db.add(existing)
    else:
        existing.active_version = version
        existing.labels_json = labels_list or existing.labels_json

    mv = ModelVersion(
        model_id=model_id,
        version=version,
        onnx_path=str(saved_model.resolve()) if val.framework == "onnx" else None,
        engine_path=str(saved_model.resolve()) if val.framework == "tensorrt" else None,
        config_path=str(saved_cfg.resolve()),
        labels_path=str(saved_labels.resolve()) if saved_labels else None,
        parser_lib_path=str(saved_parser.resolve()) if saved_parser else None,
        precision=precision,
        validation_status="valid" if val.valid else "invalid",
        engine_build_status="ready" if val.framework == "tensorrt" else "not_built",
        metadata_json={"warnings": val.warnings, "errors": val.errors, "details": val.details, **meta},
    )
    db.add(mv)
    await record_audit(db, user=user, action="upload_model", resource_type="ai_model", resource_id=model_id)
    await db.commit()
    return {"id": model_id, "version": version, "validation": {"valid": val.valid, "errors": val.errors, "warnings": val.warnings}}


@router.post("/{model_id}/validate")
async def validate_model(
    model_id: str,
    _user: User = Depends(require_roles("admin", "operator")),
    db: AsyncSession = Depends(get_db),
):
    model = (await db.execute(select(AIModel).where(AIModel.id == model_id))).scalar_one_or_none()
    if not model:
        raise HTTPException(status_code=404, detail="Model not found.")
    mv = (
        await db.execute(
            select(ModelVersion).where(
                ModelVersion.model_id == model_id, ModelVersion.version == model.active_version
            )
        )
    ).scalar_one_or_none()
    if not mv:
        raise HTTPException(status_code=404, detail="Active model version not found.")

    artifact = Path(mv.onnx_path or mv.engine_path or "")
    res = validate_model_artifact(
        artifact,
        Path(mv.config_path) if mv.config_path else None,
        Path(mv.labels_path) if mv.labels_path else None,
    )
    mv.validation_status = "valid" if res.valid else "invalid"
    await db.commit()
    return {"valid": res.valid, "framework": res.framework, "errors": res.errors, "warnings": res.warnings, "details": res.details}


@router.post("/{model_id}/build-engine", status_code=202)
async def build_engine(
    model_id: str,
    request: Request,
    user: User = Depends(require_roles("admin", "operator")),
    db: AsyncSession = Depends(get_db),
):
    settings = get_app_settings(request)
    builder = get_engine_builder(request)
    model = (await db.execute(select(AIModel).where(AIModel.id == model_id))).scalar_one_or_none()
    if not model:
        raise HTTPException(status_code=404, detail="Model not found.")
    mv = (
        await db.execute(
            select(ModelVersion).where(
                ModelVersion.model_id == model_id, ModelVersion.version == model.active_version
            )
        )
    ).scalar_one_or_none()
    if not mv or not mv.onnx_path:
        raise HTTPException(status_code=400, detail="Active model version does not have an ONNX file to compile.")

    engine_out = settings.engines_dir / f"{model.id}_{mv.version}_{mv.precision}.engine"
    workspace_mb = int((mv.metadata_json or {}).get("workspace_mb", 1024))
    return await builder.start_build(
        model_id=model.id,
        version=mv.version,
        onnx_path=Path(mv.onnx_path),
        engine_output_path=engine_out,
        precision=mv.precision,
        config_path=Path(mv.config_path) if mv.config_path else None,
        workspace_mb=workspace_mb,
        user_id=user.id,
        username=user.username,
    )


@router.post("/{model_id}/build-engine/cancel")
async def cancel_engine_build(
    model_id: str,
    request: Request,
    _user: User = Depends(require_roles("admin", "operator")),
    db: AsyncSession = Depends(get_db),
):
    model = (await db.execute(select(AIModel).where(AIModel.id == model_id))).scalar_one_or_none()
    if not model:
        raise HTTPException(status_code=404, detail="Model not found.")
    builder = get_engine_builder(request)
    return await builder.cancel_build(model_id)


@router.delete("/{model_id}")
async def delete_model(
    model_id: str,
    admin: User = Depends(require_roles("admin")),
    db: AsyncSession = Depends(get_db),
):
    model = (await db.execute(select(AIModel).where(AIModel.id == model_id))).scalar_one_or_none()
    if not model:
        raise HTTPException(status_code=404, detail="Model not found.")
    await db.delete(model)
    await record_audit(db, user=admin, action="delete_model", resource_type="ai_model", resource_id=model_id)
    await db.commit()
    return {"deleted": True}
