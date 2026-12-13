"""Pipeline Orchestrator managing independent isolated worker subprocesses."""

from __future__ import annotations

import asyncio
import base64
import json
import socket
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import httpx
from sqlalchemy import select

from backend.authentication.secrets import CredentialVault
from backend.config import Settings
from backend.database.models import (
    AIModel,
    Camera,
    CameraLogicAssignment,
    EventDestination,
    LogicModule,
    LogicVersion,
    ModelVersion,
    Pipeline,
    PipelineDeployment,
    ROIConfig,
)
from backend.database.session import get_session_factory
from backend.services.log_hub import LogHub
from engine.sources.rtsp import inject_rtsp_credentials
from engine.workers.protocol import WorkerCameraSpec, WorkerLogicSpec, WorkerStartConfig


def _allocate_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@dataclass
class ManagedWorker:
    deployment_id: str
    pipeline_id: str
    control_port: int
    config_file: Path
    process: asyncio.subprocess.Process
    restart_policy: str
    max_restarts: int
    restart_count: int = 0
    stopping: bool = False
    last_heartbeat: float = field(default_factory=time.monotonic)
    last_metrics: dict[str, Any] = field(default_factory=dict)


class PipelineOrchestrator:
    """Spawns, monitors, hot-reloads, and recovers isolated pipeline worker processes."""

    def __init__(self, settings: Settings, vault: CredentialVault, log_hub: LogHub) -> None:
        self.settings = settings
        self.vault = vault
        self.log_hub = log_hub
        self.workers: dict[str, ManagedWorker] = {}  # pipeline_id -> ManagedWorker
        self._monitor_task: Optional[asyncio.Task] = None
        self._running = False

    async def start(self) -> None:
        self._running = True
        self._monitor_task = asyncio.create_task(self._monitor_loop())

    async def stop_all(self) -> None:
        self._running = False
        if self._monitor_task:
            self._monitor_task.cancel()
            try:
                await self._monitor_task
            except asyncio.CancelledError:
                pass
        for pid in list(self.workers.keys()):
            await self.stop_pipeline(pid)

    async def build_worker_config(
        self,
        deployment: PipelineDeployment,
        pipeline: Pipeline,
    ) -> WorkerStartConfig:
        factory = get_session_factory()
        async with factory() as db:
            cams = (await db.execute(select(Camera).where(Camera.enabled == True))).scalars().all()  # noqa: E712
            rois_all = (await db.execute(select(ROIConfig))).scalars().all()
            assigns_all = (await db.execute(select(CameraLogicAssignment))).scalars().all()
            modules = {m.id: m for m in (await db.execute(select(LogicModule))).scalars().all()}
            versions = (await db.execute(select(LogicVersion))).scalars().all()
            ver_map = {(v.logic_id, v.version): v for v in versions}

            models = (await db.execute(select(AIModel))).scalars().all()
            model_vers = (await db.execute(select(ModelVersion))).scalars().all()
            mv_map = {(mv.model_id, mv.version): mv for mv in model_vers}

            dests_db = (await db.execute(select(EventDestination).where(EventDestination.enabled == True))).scalars().all()  # noqa: E712

        # Determine cameras referenced by pipeline nodes
        nodes = pipeline.config_json.get("nodes", [])
        referenced_cam_ids: set[str] = set()
        for n in nodes:
            cfg = n.get("config", {})
            if n.get("type") == "rtsp_camera" and cfg.get("camera_id"):
                referenced_cam_ids.add(str(cfg["camera_id"]))
            elif n.get("type") == "camera_group" and cfg.get("camera_ids"):
                for cid in cfg["camera_ids"]:
                    referenced_cam_ids.add(str(cid))

        selected_cams = [c for c in cams if c.id in referenced_cam_ids] if referenced_cam_ids else cams[:1]

        # If pipeline uses rtsp_camera node without DB camera record, synthesize from node config
        worker_cameras: list[WorkerCameraSpec] = []
        seen_cam_ids: set[str] = set()
        for cam in selected_cams:
            seen_cam_ids.add(cam.id)
            creds = self.vault.decrypt_dict(cam.encrypted_credentials)
            resolved_url = inject_rtsp_credentials(cam.rtsp_url, creds.get("username"), creds.get("password"))

            cam_rois = []
            cam_lines = []
            for r in rois_all:
                if r.camera_id != cam.id:
                    continue
                if r.roi_type in {"entry_exit_line", "counting_line"} and len(r.points_json) >= 2:
                    cam_lines.append(
                        {
                            "id": r.id,
                            "name": r.name,
                            "start": r.points_json[0],
                            "end": r.points_json[1],
                            "color": r.color,
                            "assigned_logic_ids": r.assigned_logic_ids_json,
                        }
                    )
                else:
                    cam_rois.append(
                        {
                            "id": r.id,
                            "name": r.name,
                            "roi_type": r.roi_type,
                            "points": r.points_json,
                            "color": r.color,
                            "assigned_logic_ids": r.assigned_logic_ids_json,
                        }
                    )

            cam_logic: list[WorkerLogicSpec] = []
            for a in assigns_all if cam.assigned_pipeline_id == pipeline.id else ():
                if a.camera_id != cam.id or not a.enabled:
                    continue
                mod = modules.get(a.logic_id)
                if not mod:
                    continue
                ver = ver_map.get((mod.id, mod.active_version))
                if not ver:
                    continue
                cam_logic.append(
                    WorkerLogicSpec(
                        logic_id=mod.id,
                        plugin_dir=ver.plugin_dir,
                        execution_mode=mod.execution_mode,  # type: ignore[arg-type]
                        attach_point=mod.attach_point,
                        approved=mod.approved,
                        trust_level=mod.trust_level,
                        enabled=a.enabled,
                        parameters=a.parameters_json or {},
                    )
                )

            # Also include custom_logic / custom_probe nodes from pipeline graph
            for n in nodes:
                if n.get("type") in {"custom_logic", "custom_probe"}:
                    lid = str(n.get("config", {}).get("logic_id") or "")
                    if lid and lid not in {cl.logic_id for cl in cam_logic}:
                        mod = modules.get(lid)
                        ver = ver_map.get((mod.id, mod.active_version)) if mod else None
                        if mod and ver:
                            cam_logic.append(
                                WorkerLogicSpec(
                                    logic_id=mod.id,
                                    plugin_dir=ver.plugin_dir,
                                    execution_mode=mod.execution_mode,  # type: ignore[arg-type]
                                    attach_point=mod.attach_point,
                                    approved=mod.approved,
                                    trust_level=mod.trust_level,
                                    enabled=True,
                                    parameters=n.get("config", {}).get("parameters") or {},
                                )
                            )

            worker_cameras.append(
                WorkerCameraSpec(
                    camera_id=cam.id,
                    name=cam.name,
                    resolved_rtsp_url=resolved_url,
                    width=cam.width,
                    height=cam.height,
                    expected_fps=cam.expected_fps,
                    reconnect_interval_sec=cam.reconnect_interval_sec,
                    latency_ms=cam.latency_ms,
                    rois=cam_rois,
                    lines=cam_lines,
                    logic_modules=cam_logic,
                )
            )

        for n in nodes:
            if n.get("type") == "rtsp_camera":
                cid = str(n.get("config", {}).get("camera_id") or n["id"])
                if cid not in seen_cam_ids:
                    seen_cam_ids.add(cid)
                    worker_cameras.append(
                        WorkerCameraSpec(
                            camera_id=cid,
                            name=n.get("label") or cid,
                            resolved_rtsp_url=str(n.get("config", {}).get("rtsp_url") or ""),
                        )
                    )

        model_registry = {}
        for m in models:
            mv = mv_map.get((m.id, m.active_version))
            model_registry[m.id] = {
                "model_type": m.model_type,
                "role": m.role,
                "labels": m.labels_json,
                "config_path": mv.config_path if mv else "",
                "engine_path": mv.engine_path if mv else "",
            }

        # Fallback: if pipeline references a placeholder model_id not yet uploaded, map to first primary model
        primary_fallback = next((mid for mid, info in model_registry.items() if info.get("role") == "primary"), None)
        if primary_fallback:
            for n in nodes:
                if n.get("type") in {"object_detector", "segmentation"}:
                    mid = str(n.get("config", {}).get("model_id") or "")
                    if mid and mid not in model_registry:
                        model_registry[mid] = dict(model_registry[primary_fallback])

        destinations = []
        for d in dests_db:
            cfg = dict(d.config_json or {})
            if d.encrypted_secrets:
                cfg.update(self.vault.decrypt_dict(d.encrypted_secrets))
            destinations.append({"id": d.id, "dest_type": d.dest_type, "enabled": d.enabled, "config": cfg})

        ingest_url = f"http://127.0.0.1:{self.settings.port}/api/v1/events/ingest"
        return WorkerStartConfig(
            deployment_id=deployment.id,
            pipeline_id=pipeline.id,
            pipeline_name=pipeline.name,
            runtime_mode=self.settings.engine_mode,
            backend_ingest_url=ingest_url,
            internal_token=self.settings.internal_worker_token,
            snapshot_dir=str(self.settings.snapshots_dir),
            pipeline_config=pipeline.config_json,
            cameras=worker_cameras,
            model_registry=model_registry,
            destinations=destinations,
        )

    async def deploy_pipeline(
        self, pipeline_id: str, deployment_id: str, *, restart_count: int = 0
    ) -> ManagedWorker:
        if pipeline_id in self.workers:
            await self.stop_pipeline(pipeline_id)

        factory = get_session_factory()
        async with factory() as db:
            pipeline = (await db.execute(select(Pipeline).where(Pipeline.id == pipeline_id))).scalar_one()
            deployment = (
                await db.execute(select(PipelineDeployment).where(PipelineDeployment.id == deployment_id))
            ).scalar_one()

        worker_cfg = await self.build_worker_config(deployment, pipeline)
        cfg_file = self.settings.configs_dir / f"worker_{pipeline_id}.json"
        cfg_file.parent.mkdir(parents=True, exist_ok=True)
        cfg_file.write_text(worker_cfg.model_dump_json(indent=2), encoding="utf-8")

        port = _allocate_free_port()
        proc = await asyncio.create_subprocess_exec(
            sys.executable,
            "-m",
            "engine.workers.worker_main",
            "--config-file",
            str(cfg_file),
            "--control-port",
            str(port),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )

        settings_json = pipeline.config_json.get("settings", {})
        managed = ManagedWorker(
            deployment_id=deployment_id,
            pipeline_id=pipeline_id,
            control_port=port,
            config_file=cfg_file,
            process=proc,
            restart_policy=str(settings_json.get("restart_policy", "on-failure")),
            max_restarts=int(settings_json.get("max_restarts", 5)),
            restart_count=restart_count,
        )
        self.workers[pipeline_id] = managed
        asyncio.create_task(self._drain_pipe(proc.stdout, pipeline_id, "INFO"))
        asyncio.create_task(self._drain_pipe(proc.stderr, pipeline_id, "WARNING"))

        async with factory() as db:
            dep = (await db.execute(select(PipelineDeployment).where(PipelineDeployment.id == deployment_id))).scalar_one()
            dep.status = "running"
            dep.worker_pid = proc.pid
            dep.control_port = port
            dep.restart_count = restart_count
            await db.commit()

        self.log_hub.emit(
            "INFO",
            f"Deployed pipeline worker PID={proc.pid} port={port} mode={self.settings.engine_mode}",
            source="orchestrator",
            pipeline_id=pipeline_id,
        )
        return managed

    async def stop_pipeline(self, pipeline_id: str) -> None:
        worker = self.workers.pop(pipeline_id, None)
        if not worker:
            return
        worker.stopping = True
        try:
            async with httpx.AsyncClient(timeout=2.0) as client:
                await client.post(f"http://127.0.0.1:{worker.control_port}/shutdown")
        except Exception:
            pass
        if worker.process.returncode is None:
            try:
                await asyncio.wait_for(worker.process.wait(), timeout=3.0)
            except asyncio.TimeoutError:
                worker.process.terminate()
                try:
                    await asyncio.wait_for(worker.process.wait(), timeout=2.0)
                except asyncio.TimeoutError:
                    worker.process.kill()

        factory = get_session_factory()
        async with factory() as db:
            dep = (
                await db.execute(
                    select(PipelineDeployment).where(PipelineDeployment.id == worker.deployment_id)
                )
            ).scalar_one_or_none()
            if dep:
                dep.status = "stopped"
                dep.stopped_at = datetime.now(timezone.utc)
                await db.commit()

        self.log_hub.emit("INFO", f"Stopped pipeline worker '{pipeline_id}'", source="orchestrator", pipeline_id=pipeline_id)

    async def _drain_pipe(
        self, stream: Optional[asyncio.StreamReader], pipeline_id: str, level: str
    ) -> None:
        if stream is None:
            return
        while True:
            try:
                line = await stream.readline()
            except Exception:
                break
            if not line:
                break
            msg = line.decode("utf-8", errors="replace").strip()
            if msg:
                self.log_hub.emit(level, msg, source=f"worker:{pipeline_id}", pipeline_id=pipeline_id)

    async def hot_reload_logic(self, camera_id: str, logic_id: str, parameters: dict[str, Any], enabled: bool) -> None:
        async with get_session_factory()() as db:
            pipeline_id = await db.scalar(select(Camera.assigned_pipeline_id).where(Camera.id == camera_id))
        worker = self.workers.get(pipeline_id) if pipeline_id else None
        if worker is None:
            return
        try:
            async with httpx.AsyncClient(timeout=2.0) as client:
                await client.post(
                    f"http://127.0.0.1:{worker.control_port}/logic/config",
                    json={
                        "camera_id": camera_id,
                        "logic_id": logic_id,
                        "parameters": parameters,
                        "enabled": enabled,
                    },
                )
        except Exception:
            pass

    async def fetch_camera_frame(self, camera_id: str, feed: str = "annotated") -> Optional[bytes]:
        for worker in list(self.workers.values()):
            try:
                async with httpx.AsyncClient(timeout=1.5) as client:
                    resp = await client.get(
                        f"http://127.0.0.1:{worker.control_port}/cameras/{camera_id}/frame.jpg",
                        params={"feed": feed},
                    )
                    if resp.status_code == 200:
                        return resp.content
            except Exception:
                continue
        return None

    async def fetch_camera_state(self, camera_id: str) -> Optional[dict[str, Any]]:
        for worker in list(self.workers.values()):
            try:
                async with httpx.AsyncClient(timeout=1.5) as client:
                    resp = await client.get(f"http://127.0.0.1:{worker.control_port}/cameras/{camera_id}/state")
                    if resp.status_code == 200:
                        return resp.json()
            except Exception:
                continue
        return None

    async def fetch_camera_dual_payload(
        self, camera_id: str, feed: str = "both", *, pipeline_id: str | None = None
    ) -> Optional[dict[str, Any]]:
        """Fetch live state and requested JPEG feed(s) (raw, annotated, or both) from the active worker."""
        workers = self.workers.copy()
        if pipeline_id is not None:
            workers = {pipeline_id: workers[pipeline_id]} if pipeline_id in workers else {}
        for worker in workers.values():
            try:
                async with httpx.AsyncClient(timeout=1.5) as client:
                    st_resp = await client.get(f"http://127.0.0.1:{worker.control_port}/cameras/{camera_id}/state")
                    if st_resp.status_code != 200:
                        continue
                    state = st_resp.json()
                    if not state.get("has_annotated") and not state.get("has_raw"):
                        continue

                    if feed in {"annotated", "both"} and state.get("has_annotated"):
                        ann = await client.get(
                            f"http://127.0.0.1:{worker.control_port}/cameras/{camera_id}/frame.jpg",
                            params={"feed": "annotated"},
                        )
                        if ann.status_code == 200:
                            state["frame_b64"] = base64.b64encode(ann.content).decode("ascii")

                    if feed in {"raw", "both"} and state.get("has_raw"):
                        raw = await client.get(
                            f"http://127.0.0.1:{worker.control_port}/cameras/{camera_id}/frame.jpg",
                            params={"feed": "raw"},
                        )
                        if raw.status_code == 200:
                            state["raw_frame_b64"] = base64.b64encode(raw.content).decode("ascii")

                    if state.get("frame_b64") or state.get("raw_frame_b64"):
                        return state
            except Exception:
                continue
        return None

    async def list_active_streams(self) -> list[dict[str, Any]]:
        streams: list[dict[str, Any]] = []
        for worker in list(self.workers.values()):
            try:
                async with httpx.AsyncClient(timeout=1.5) as client:
                    resp = await client.get(f"http://127.0.0.1:{worker.control_port}/cameras")
                    if resp.status_code == 200:
                        streams.extend(resp.json())
            except Exception:
                continue
        return streams

    def get_all_worker_metrics(self) -> list[dict[str, Any]]:
        out = []
        for pid, w in self.workers.items():
            m = dict(w.last_metrics)
            m.setdefault("pipeline_id", pid)
            m.setdefault("deployment_id", w.deployment_id)
            m.setdefault("pid", w.process.pid)
            m.setdefault("status", "running" if w.process.returncode is None else "crashed")
            m["restart_count"] = w.restart_count
            out.append(m)
        return out

    async def _monitor_loop(self) -> None:
        while self._running:
            try:
                for pid, worker in list(self.workers.items()):
                    if worker.stopping:
                        continue
                    rc = worker.process.returncode
                    if rc is not None:
                        await self._handle_worker_exit(pid, worker, rc)
                        continue
                    try:
                        async with httpx.AsyncClient(timeout=1.5) as client:
                            resp = await client.get(f"http://127.0.0.1:{worker.control_port}/metrics")
                            if resp.status_code == 200:
                                worker.last_heartbeat = time.monotonic()
                                worker.last_metrics = resp.json()
                    except Exception:
                        pass
            except Exception as exc:
                self.log_hub.emit("ERROR", f"Orchestrator monitor loop error: {exc}", source="orchestrator")
            await asyncio.sleep(self.settings.worker_heartbeat_interval_sec)

    async def _handle_worker_exit(self, pipeline_id: str, worker: ManagedWorker, rc: int) -> None:
        self.log_hub.emit(
            "ERROR",
            f"Worker PID={worker.process.pid} exited unexpectedly (code={rc})",
            source="orchestrator",
            pipeline_id=pipeline_id,
        )
        should_restart = (
            worker.restart_policy == "always"
            or (worker.restart_policy == "on-failure" and rc != 0)
        ) and worker.restart_count < worker.max_restarts

        if should_restart:
            next_count = worker.restart_count + 1
            self.workers.pop(pipeline_id, None)
            await asyncio.sleep(min(5.0, 0.5 * next_count))
            await self.deploy_pipeline(pipeline_id, worker.deployment_id, restart_count=next_count)
        else:
            self.workers.pop(pipeline_id, None)
            factory = get_session_factory()
            async with factory() as db:
                dep = (
                    await db.execute(
                        select(PipelineDeployment).where(PipelineDeployment.id == worker.deployment_id)
                    )
                ).scalar_one_or_none()
                if dep:
                    dep.status = "error"
                    dep.last_error = f"Worker exited with code {rc}"
                    dep.stopped_at = datetime.now(timezone.utc)
                    await db.commit()
