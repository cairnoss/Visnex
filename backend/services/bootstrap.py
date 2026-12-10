"""Startup bootstrapper: seeds admin user, example plugins, and example pipelines."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from sqlalchemy import select
import yaml

from backend.authentication.security import hash_password
from backend.config import Settings
from backend.database.models import AIModel, LogicModule, LogicVersion, ModelVersion, Pipeline, SystemSetting, User
from backend.database.session import get_session_factory
from engine.plugins.loader import PluginLoader


async def bootstrap_platform(settings: Settings) -> None:
    """Ensure initial admin account, bundled example plugins, and pipeline templates exist."""
    settings.ensure_directories()
    factory = get_session_factory()

    async with factory() as db:
        # 1. Seed initial admin user if users table is empty
        existing_user = (await db.execute(select(User).limit(1))).scalar_one_or_none()
        if existing_user is None:
            db.add(
                User(
                    username=settings.default_admin_user,
                    password_hash=hash_password(settings.default_admin_password),
                    role="admin",
                    is_active=True,
                )
            )

        # 2. Seed default retention settings
        ret = (
            await db.execute(select(SystemSetting).where(SystemSetting.key == "retention_policy"))
        ).scalar_one_or_none()
        if ret is None:
            db.add(
                SystemSetting(
                    key="retention_policy",
                    value_json={
                        "event_retention_days": settings.event_retention_days,
                        "snapshot_retention_days": settings.snapshot_retention_days,
                    },
                )
            )

        # 3. Register bundled example plugins into persistent storage if missing
        example_plugins_root = Path("example_plugins")
        if example_plugins_root.exists():
            loader = PluginLoader()
            for pdir in sorted(example_plugins_root.iterdir()):
                if not pdir.is_dir() or not (pdir / "manifest.json").exists():
                    continue
                manifest = loader.load_manifest(pdir / "manifest.json")
                target_dir = settings.plugins_dir / manifest.id / manifest.version
                if not target_dir.exists():
                    target_dir.mkdir(parents=True, exist_ok=True)
                    shutil.copytree(pdir, target_dir, dirs_exist_ok=True)

                existing_mod = (
                    await db.execute(select(LogicModule).where(LogicModule.id == manifest.id))
                ).scalar_one_or_none()
                if existing_mod is None:
                    entrypoint_path = target_dir / manifest.entrypoint
                    checksum = loader.compute_sha256(entrypoint_path)
                    # Mode A built-in examples are pre-approved; Mode B probe requires explicit admin approval unless seeded trusted
                    db.add(
                        LogicModule(
                            id=manifest.id,
                            name=manifest.name,
                            description=manifest.description,
                            execution_mode=manifest.execution_mode,
                            attach_point=manifest.attach_point,
                            trust_level=manifest.trust_level,
                            approved=(manifest.execution_mode == "metadata"),
                            approved_by="system" if manifest.execution_mode == "metadata" else None,
                            active_version=manifest.version,
                            is_builtin=True,
                        )
                    )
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

        # 4. Seed example pipeline templates
        example_pipelines_root = Path("example_pipelines")
        if example_pipelines_root.exists():
            for pfile in sorted(example_pipelines_root.iterdir()):
                if pfile.suffix.lower() == ".json":
                    cfg = json.loads(pfile.read_text(encoding="utf-8"))
                elif pfile.suffix.lower() in {".yaml", ".yml"}:
                    cfg = yaml.safe_load(pfile.read_text(encoding="utf-8"))
                else:
                    continue
                pid = cfg.get("pipeline_id")
                if not pid:
                    continue
                existing_pl = (await db.execute(select(Pipeline).where(Pipeline.id == pid))).scalar_one_or_none()
                if existing_pl is None:
                    db.add(
                        Pipeline(
                            id=pid,
                            name=cfg.get("name", pid),
                            description=cfg.get("description", ""),
                            schema_version=cfg.get("schema_version", "1.0"),
                            config_json=cfg,
                            is_template=True,
                            version=1,
                        )
                    )

        # 5. Auto-register built-in NVIDIA DeepStream TrafficCamNet model if present in container
        ds_onnx = Path("/opt/nvidia/deepstream/deepstream/samples/models/Primary_Detector/resnet18_trafficcamnet_pruned.onnx")
        ds_labels = Path("/opt/nvidia/deepstream/deepstream/samples/models/Primary_Detector/labels.txt")
        ds_calib = Path("/opt/nvidia/deepstream/deepstream/samples/models/Primary_Detector/cal_trt.bin")
        if ds_onnx.exists() and ds_labels.exists():
            builtin_cfg_path = settings.configs_dir / "builtin_trafficcamnet.txt"
            builtin_engine_path = settings.engines_dir / "resnet18_trafficcamnet_pruned_b1_fp16.engine"
            labels_list = [ln.strip() for ln in ds_labels.read_text(encoding="utf-8").splitlines() if ln.strip()]
            cfg_text = "\n".join(
                [
                    "[property]",
                    "gpu-id=0",
                    "net-scale-factor=0.00392156862745098",
                    f"onnx-file={ds_onnx}",
                    f"model-engine-file={builtin_engine_path}",
                    f"labelfile-path={ds_labels}",
                    f"int8-calib-file={ds_calib}",
                    "batch-size=1",
                    "process-mode=1",
                    "model-color-format=0",
                    "network-mode=2",
                    f"num-detected-classes={max(1, len(labels_list))}",
                    "interval=0",
                    "gie-unique-id=1",
                    "cluster-mode=2",
                    "",
                    "[class-attrs-all]",
                    "topk=20",
                    "nms-iou-threshold=0.5",
                    "pre-cluster-threshold=0.25",
                    "",
                ]
            )
            builtin_cfg_path.write_text(cfg_text, encoding="utf-8")

            existing_model = (
                await db.execute(select(AIModel).where(AIModel.name == "deepstream_trafficcamnet"))
            ).scalar_one_or_none()
            if existing_model is None:
                model_id = "deepstream_trafficcamnet"
                db.add(
                    AIModel(
                        id=model_id,
                        name="deepstream_trafficcamnet",
                        model_type="detection",
                        role="primary",
                        framework="onnx",
                        active_version="1.0.0",
                        labels_json=labels_list,
                        config_json={"builtin": True, "precision": "fp16"},
                    )
                )
                db.add(
                    ModelVersion(
                        model_id=model_id,
                        version="1.0.0",
                        onnx_path=str(ds_onnx),
                        engine_path=str(builtin_engine_path),
                        config_path=str(builtin_cfg_path.resolve()),
                        labels_path=str(ds_labels),
                        precision="fp16",
                        validation_status="valid",
                        engine_build_status="ready" if builtin_engine_path.exists() else "auto_on_first_run",
                        metadata_json={"builtin": True},
                    )
                )

        await db.commit()
