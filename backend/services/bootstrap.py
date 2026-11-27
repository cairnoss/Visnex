"""Startup bootstrapper: seeds admin user, example plugins, and example pipelines."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from sqlalchemy import select
import yaml

from backend.authentication.security import hash_password
from backend.config import Settings
from backend.database.models import LogicModule, LogicVersion, Pipeline, SystemSetting, User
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

        await db.commit()
