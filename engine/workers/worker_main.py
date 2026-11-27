"""Independent pipeline worker process entrypoint.

Runs isolated from the FastAPI backend API process so a pipeline or plugin crash
never takes down the control plane or other running pipelines.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import signal
import sys
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Optional

import httpx
import uvicorn
from fastapi import FastAPI, HTTPException, Response
from fastapi.responses import JSONResponse

from engine.events.bus import EventBus
from engine.outputs.stream_hub import StreamHub
from engine.pipeline.builder import DeepStreamPipelineBuilder
from engine.pipeline.compiler import PipelineCompiler
from engine.plugins.loader import PluginLoader
from engine.plugins.runner import AsyncLogicDispatcher
from engine.probes.manager import ProbeManager
from engine.schemas import PipelineConfig
from engine.workers.protocol import WorkerStartConfig
from engine.workers.simulator import SimulationPipelineRunner
from plugin_sdk.models import AnalyticsEvent, ROIRegion, VirtualLine

logging.basicConfig(
    level=os.environ.get("LOG_LEVEL", "INFO"),
    format='{"ts":"%(asctime)s","level":"%(levelname)s","logger":"%(name)s","msg":%(message)s}',
)
logger = logging.getLogger("deepstream_studio.worker")


class WorkerRuntime:
    def __init__(self, start_cfg: WorkerStartConfig) -> None:
        self.cfg = start_cfg
        self.started_at = time.monotonic()
        self.stream_hub = StreamHub()
        self.loader = PluginLoader()
        self.probe_manager = ProbeManager()
        self.event_bus: Optional[EventBus] = None
        self.dispatcher: Optional[AsyncLogicDispatcher] = None
        self.simulator: Optional[SimulationPipelineRunner] = None
        self.ds_builder: Optional[DeepStreamPipelineBuilder] = None
        self.status = "starting"
        self.last_error: Optional[str] = None
        self._loop: Optional[asyncio.AbstractEventLoop] = None

    async def start(self) -> None:
        self._loop = asyncio.get_running_loop()

        async def _ingest_event(payload: dict[str, Any]) -> None:
            if not self.cfg.backend_ingest_url:
                return
            headers = {}
            if self.cfg.internal_token:
                headers["X-Worker-Token"] = self.cfg.internal_token
            async with httpx.AsyncClient(timeout=3.0) as client:
                await client.post(self.cfg.backend_ingest_url, json=payload, headers=headers)

        self.event_bus = EventBus(
            ingest_callback=_ingest_event,
            destinations=self.cfg.destinations,
        )
        await self.event_bus.start()

        def _on_events(events: list[AnalyticsEvent]) -> None:
            if not self._loop or not self.event_bus:
                return
            for ev in events:
                if self.cfg.snapshot_dir:
                    snap_state = self.stream_hub.get_latest(ev.camera_id)
                    if snap_state and snap_state.jpeg_bytes:
                        snap_dir = Path(self.cfg.snapshot_dir)
                        snap_dir.mkdir(parents=True, exist_ok=True)
                        snap_path = snap_dir / f"{ev.event_id}.jpg"
                        snap_path.write_bytes(snap_state.jpeg_bytes)
                        ev.snapshot_url = f"/api/v1/events/{ev.event_id}/snapshot"
                self._loop.call_soon_threadsafe(self.event_bus.publish_nowait, ev)

        p_cfg = PipelineConfig.model_validate(self.cfg.pipeline_config)
        self.dispatcher = AsyncLogicDispatcher(
            pipeline_id=self.cfg.pipeline_id,
            max_queue_size=p_cfg.settings.max_queue_size,
            backpressure_policy=p_cfg.settings.backpressure_policy,
            on_events=_on_events,
        )

        # Load Mode A logic modules into worker memory (NEVER inside backend API process)
        for cam in self.cfg.cameras:
            rois = [
                ROIRegion(
                    id=r["id"],
                    name=r["name"],
                    roi_type=r["roi_type"],
                    points=[tuple(pt) for pt in r.get("points", [])],
                    color=r.get("color", "#76B900"),
                    assigned_logic_ids=r.get("assigned_logic_ids", []),
                )
                for r in cam.rois
            ]
            lines = [
                VirtualLine(
                    id=ln["id"],
                    name=ln["name"],
                    start=tuple(ln["start"]),
                    end=tuple(ln["end"]),
                    color=ln.get("color", "#F59E0B"),
                    assigned_logic_ids=ln.get("assigned_logic_ids", []),
                )
                for ln in cam.lines
            ]
            for lspec in cam.logic_modules:
                if lspec.execution_mode != "metadata":
                    continue
                loaded = self.loader.load_from_directory(Path(lspec.plugin_dir))
                self.dispatcher.register_module(
                    camera_id=cam.camera_id,
                    loaded=loaded,
                    raw_config=lspec.parameters,
                    rois=rois,
                    lines=lines,
                    enabled=lspec.enabled,
                    sandboxed=(lspec.trust_level == "sandboxed"),
                )

        self.dispatcher.start()

        if self.cfg.runtime_mode == "deepstream":
            self._start_deepstream(p_cfg)
        else:
            self.simulator = SimulationPipelineRunner(
                pipeline_id=self.cfg.pipeline_id,
                cameras=self.cfg.cameras,
                dispatcher=self.dispatcher,
                stream_hub=self.stream_hub,
            )
            self.simulator.start()
        self.status = "running"

    def _start_deepstream(self, p_cfg: PipelineConfig) -> None:
        cam_reg = {
            c.camera_id: {
                "name": c.name,
                "resolved_rtsp_url": c.resolved_rtsp_url,
                "expected_fps": c.expected_fps,
                "width": c.width,
                "height": c.height,
                "reconnect_interval_sec": c.reconnect_interval_sec,
                "latency_ms": c.latency_ms,
            }
            for c in self.cfg.cameras
        }
        plan = PipelineCompiler().compile(
            p_cfg,
            camera_registry=cam_reg,
            model_registry=self.cfg.model_registry,
        )
        self.ds_builder = DeepStreamPipelineBuilder(
            plan,
            on_error=lambda err, dbg: setattr(self, "last_error", f"{err} {dbg}"),
        )
        self.ds_builder.build()
        # Attach Mode B probes if approved
        for cam in self.cfg.cameras:
            for lspec in cam.logic_modules:
                if lspec.execution_mode == "probe":
                    loaded = self.loader.load_from_directory(Path(lspec.plugin_dir))
                    pad = self.ds_builder.get_attachment_pad(lspec.attach_point)
                    inst = loaded.plugin_class(lspec.parameters, self)
                    self.probe_manager.attach_probe(
                        probe_id=lspec.logic_id,
                        attach_point=lspec.attach_point,
                        pad=pad,
                        probe_instance=inst,
                        context=self,
                        approved=lspec.approved,
                    )
        self.ds_builder.start()

    async def stop(self) -> None:
        self.status = "stopping"
        if self.simulator:
            self.simulator.stop()
        if self.ds_builder:
            self.probe_manager.detach_all()
            self.ds_builder.stop()
        if self.dispatcher:
            self.dispatcher.stop()
        if self.event_bus:
            await self.event_bus.stop()
        self.status = "stopped"

    def get_metrics(self) -> dict[str, Any]:
        fps = self.simulator.current_fps if self.simulator else 0.0
        per_cam = self.simulator.per_camera_fps if self.simulator else {}
        return {
            "deployment_id": self.cfg.deployment_id,
            "pipeline_id": self.cfg.pipeline_id,
            "pid": os.getpid(),
            "status": self.status,
            "runtime_mode": self.cfg.runtime_mode,
            "uptime_seconds": round(time.monotonic() - self.started_at, 2),
            "fps": round(fps, 2),
            "per_camera_fps": per_cam,
            "last_error": self.last_error,
            "logic": self.dispatcher.get_metrics() if self.dispatcher else {},
            "events": self.event_bus.get_metrics() if self.event_bus else {},
            "probes": self.probe_manager.get_stats(),
        }


def build_worker_app(runtime: WorkerRuntime) -> FastAPI:
    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        await runtime.start()
        try:
            yield
        finally:
            await runtime.stop()

    app = FastAPI(title="DeepStream Studio Worker", lifespan=lifespan)

    @app.get("/health")
    async def health():
        return {"status": runtime.status, "pid": os.getpid(), "runtime_mode": runtime.cfg.runtime_mode}

    @app.get("/metrics")
    async def metrics():
        return runtime.get_metrics()

    @app.get("/cameras/{camera_id}/frame.jpg")
    async def latest_frame(camera_id: str):
        state = runtime.stream_hub.get_latest(camera_id)
        if not state or not state.jpeg_bytes:
            raise HTTPException(status_code=404, detail="No frame available")
        return Response(content=state.jpeg_bytes, media_type="image/jpeg")

    @app.get("/cameras/{camera_id}/state")
    async def latest_state(camera_id: str):
        state = runtime.stream_hub.get_latest(camera_id)
        if not state:
            return JSONResponse({"camera_id": camera_id, "objects": [], "overlays": [], "fps": 0.0})
        return {
            "camera_id": state.camera_id,
            "frame_number": state.frame_number,
            "fps": state.fps,
            "width": state.width,
            "height": state.height,
            "timestamp": state.timestamp_iso,
            "runtime_mode": state.runtime_mode,
            "objects": state.objects,
            "overlays": state.overlays,
        }

    @app.post("/logic/config")
    async def reload_logic(body: dict[str, Any]):
        if not runtime.dispatcher:
            raise HTTPException(status_code=503, detail="Dispatcher not initialized")
        ok = runtime.dispatcher.update_module_config(
            camera_id=body["camera_id"],
            logic_id=body["logic_id"],
            raw_config=body.get("parameters", {}),
            enabled=body.get("enabled"),
        )
        return {"updated": ok}

    @app.post("/shutdown")
    async def shutdown():
        await runtime.stop()
        asyncio.get_running_loop().call_later(0.1, lambda: os.kill(os.getpid(), signal.SIGTERM))
        return {"status": "shutting_down"}

    return app


def main() -> None:
    parser = argparse.ArgumentParser(description="DeepStream Studio Isolated Pipeline Worker")
    parser.add_argument("--config-file", required=True, help="Path to WorkerStartConfig JSON")
    parser.add_argument("--control-port", type=int, required=True, help="Loopback HTTP control port")
    args = parser.parse_args()

    cfg_data = json.loads(Path(args.config_file).read_text(encoding="utf-8"))
    start_cfg = WorkerStartConfig.model_validate(cfg_data)
    runtime = WorkerRuntime(start_cfg)
    app = build_worker_app(runtime)
    uvicorn.run(app, host="127.0.0.1", port=args.control_port, log_level="warning")


if __name__ == "__main__":
    main()
