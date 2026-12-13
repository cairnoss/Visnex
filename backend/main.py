"""FastAPI main application for DeepStream Studio."""

from __future__ import annotations

import asyncio
import base64
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException, Query, Response, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

from backend.api import (
    auth,
    cameras,
    events,
    logic,
    logs,
    models,
    monitoring,
    native_plugins,
    pipelines,
    settings as settings_router,
    streams,
)
from backend.authentication.secrets import CredentialVault
from backend.authentication.security import decode_token
from backend.config import Settings, get_settings
from backend.database.session import create_all_tables, dispose_db_engine, get_session_factory, init_db_engine
from backend.services.bootstrap import bootstrap_platform
from backend.services.direct_preview import DirectPreviewManager
from backend.services.engine_builder import TensorRTBuildManager
from backend.services.log_hub import LogHub
from backend.services.monitoring import TelemetryCollector
from backend.services.orchestrator import PipelineOrchestrator
from engine.sources.rtsp import inject_rtsp_credentials


def create_app(override_settings: Optional[Settings] = None) -> FastAPI:
    cfg = override_settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        cfg.ensure_directories()
        init_db_engine(cfg.database_url)
        await create_all_tables()
        await bootstrap_platform(cfg)

        vault = CredentialVault(cfg.encryption_key, fallback_key_file=cfg.configs_dir / ".fernet.key")
        log_hub = LogHub(log_file=cfg.logs_dir / "deepstream_studio.jsonl")
        telemetry = TelemetryCollector(runtime_mode=cfg.engine_mode)
        orchestrator = PipelineOrchestrator(cfg, vault, log_hub)
        direct_preview = DirectPreviewManager()
        engine_builder = TensorRTBuildManager(log_hub)

        app.state.settings = cfg
        app.state.vault = vault
        app.state.log_hub = log_hub
        app.state.telemetry = telemetry
        app.state.orchestrator = orchestrator
        app.state.direct_preview = direct_preview
        app.state.engine_builder = engine_builder
        app.state.event_subscribers = set()
        app.state.started_at = time.monotonic()

        await orchestrator.start()
        log_hub.emit("INFO", f"DeepStream Studio started (mode={cfg.engine_mode})", source="backend")

        try:
            yield
        finally:
            direct_preview.stop_all()
            await orchestrator.stop_all()
            await engine_builder.stop_all()
            await dispose_db_engine()

    app = FastAPI(title=cfg.app_name, version=cfg.app_version, lifespan=lifespan)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    for r in (
        auth.router,
        cameras.router,
        models.router,
        logic.router,
        native_plugins.router,
        pipelines.router,
        events.router,
        streams.router,
        monitoring.router,
        logs.router,
        settings_router.router,
    ):
        app.include_router(r)

    @app.get("/health")
    async def health():
        return {
            "status": "ok",
            "app": cfg.app_name,
            "version": cfg.app_version,
            "runtime_mode": cfg.engine_mode,
            "uptime_seconds": round(time.monotonic() - getattr(app.state, "started_at", time.monotonic()), 1),
        }

    @app.get("/ready")
    async def ready():
        try:
            async with get_session_factory()() as db:
                await db.execute(text("SELECT 1"))
            return {"ready": True, "runtime_mode": cfg.engine_mode}
        except Exception as exc:
            raise HTTPException(status_code=503, detail=f"Database not ready: {exc}") from exc

    @app.get("/metrics")
    async def metrics():
        telemetry: TelemetryCollector = app.state.telemetry
        orch: PipelineOrchestrator = app.state.orchestrator
        telemetry.collect_snapshot(orch.get_all_worker_metrics())
        return Response(content=telemetry.prometheus_bytes(), media_type="text/plain; version=0.0.4")

    # WebSockets
    def _verify_ws_token(token: Optional[str]) -> bool:
        if not token:
            return False
        try:
            decode_token(token)
            return True
        except Exception:
            return False

    async def _resolve_direct_preview(camera_id: str, feed: str) -> Optional[dict]:
        from sqlalchemy import select
        from backend.database.models import Camera

        async with get_session_factory()() as db:
            cam = (await db.execute(select(Camera).where(Camera.id == camera_id))).scalar_one_or_none()
        if not cam or not cam.enabled:
            return None
        vault: CredentialVault = app.state.vault
        creds = vault.decrypt_dict(cam.encrypted_credentials) if cam.encrypted_credentials else {}
        rtsp_url = inject_rtsp_credentials(cam.rtsp_url, creds.get("username"), creds.get("password"))
        dp: DirectPreviewManager = app.state.direct_preview
        st = await asyncio.to_thread(dp.get_live_state, camera_id, rtsp_url, cam.transport_protocol)
        if not st:
            return None
        b64 = base64.b64encode(st["jpeg_bytes"]).decode("ascii")
        return {
            "camera_id": camera_id,
            "pipeline_id": "",
            "frame_number": st["frame_number"],
            "fps": st["fps"],
            "width": st["width"],
            "height": st["height"],
            "runtime_mode": "direct_preview",
            "has_raw": True,
            "has_annotated": False,
            "raw_frame_b64": b64 if feed in {"raw", "both"} else None,
            "frame_b64": b64 if feed in {"annotated", "both"} else None,
            "objects": [],
            "overlays": [],
            "rois": [],
            "lines": [],
        }

    @app.websocket("/ws/streams/{camera_id}")
    async def ws_stream(
        websocket: WebSocket,
        camera_id: str,
        token: Optional[str] = Query(None),
        feed: str = Query("both"),
        pipeline_id: Optional[str] = Query(None),
        direct_only: bool = Query(False),
    ):
        if not _verify_ws_token(token):
            await websocket.close(code=4401)
            return
        await websocket.accept()
        orch: PipelineOrchestrator = app.state.orchestrator
        try:
            while True:
                payload = None
                if not direct_only:
                    payload = await orch.fetch_camera_dual_payload(camera_id, feed=feed, pipeline_id=pipeline_id)
                if payload is not None:
                    await websocket.send_json(payload)
                elif pipeline_id is None:
                    dp_payload = await _resolve_direct_preview(camera_id, feed)
                    if dp_payload is not None:
                        await websocket.send_json(dp_payload)
                await asyncio.sleep(0.1)
        except WebSocketDisconnect:
            pass

    @app.websocket("/ws/events")
    async def ws_events(websocket: WebSocket, token: Optional[str] = Query(None)):
        if not _verify_ws_token(token):
            await websocket.close(code=4401)
            return
        await websocket.accept()
        q: asyncio.Queue = asyncio.Queue(maxsize=128)
        app.state.event_subscribers.add(q)
        try:
            while True:
                item = await q.get()
                await websocket.send_json(item)
        except WebSocketDisconnect:
            pass
        finally:
            app.state.event_subscribers.discard(q)

    @app.websocket("/ws/logs")
    async def ws_logs(websocket: WebSocket, token: Optional[str] = Query(None)):
        if not _verify_ws_token(token):
            await websocket.close(code=4401)
            return
        await websocket.accept()
        hub: LogHub = app.state.log_hub
        q = hub.subscribe()
        try:
            while True:
                entry = await q.get()
                await websocket.send_json(entry)
        except WebSocketDisconnect:
            pass
        finally:
            hub.unsubscribe(q)

    @app.websocket("/ws/telemetry")
    async def ws_telemetry(websocket: WebSocket, token: Optional[str] = Query(None)):
        if not _verify_ws_token(token):
            await websocket.close(code=4401)
            return
        await websocket.accept()
        telemetry: TelemetryCollector = app.state.telemetry
        orch: PipelineOrchestrator = app.state.orchestrator
        try:
            while True:
                snap = telemetry.collect_snapshot(orch.get_all_worker_metrics())
                await websocket.send_json(snap)
                await asyncio.sleep(2.0)
        except WebSocketDisconnect:
            pass

    # Built frontend static serving (when frontend/dist exists)
    dist_dir = Path("frontend/dist")
    if dist_dir.exists() and (dist_dir / "index.html").exists():
        assets_dir = dist_dir / "assets"
        if assets_dir.exists():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

        @app.get("/{full_path:path}")
        async def serve_spa(full_path: str):
            if full_path.startswith(("api/", "ws/", "health", "ready", "metrics")):
                raise HTTPException(status_code=404, detail="Not found")
            candidate = (dist_dir / full_path).resolve()
            if candidate.is_file() and dist_dir.resolve() in candidate.parents:
                return FileResponse(candidate)
            return FileResponse(dist_dir / "index.html")

    return app


app = create_app()
