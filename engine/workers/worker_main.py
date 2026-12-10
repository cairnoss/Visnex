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
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Optional

import httpx
import uvicorn
from fastapi import FastAPI, HTTPException, Query, Response
from fastapi.responses import JSONResponse

from engine.events.bus import EventBus
from engine.metadata.adapter import DeepStreamMetadataAdapter
from engine.outputs.stream_hub import StreamHub
from engine.pipeline.builder import DeepStreamPipelineBuilder
from engine.pipeline.compiler import PipelineCompiler
from engine.plugins.loader import PluginLoader
from engine.plugins.runner import AsyncLogicDispatcher
from engine.probes.manager import ProbeManager
from engine.schemas import AttachmentPoint, PipelineConfig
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
        self._ds_fps: float = 0.0
        self._ds_per_camera_fps: dict[str, float] = {}
        self._ds_last_frame_ts: dict[str, float] = {}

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
                    snap_bytes = snap_state.get_jpeg("annotated") if snap_state else b""
                    if snap_bytes:
                        snap_dir = Path(self.cfg.snapshot_dir)
                        snap_dir.mkdir(parents=True, exist_ok=True)
                        snap_path = snap_dir / f"{ev.event_id}.jpg"
                        snap_path.write_bytes(snap_bytes)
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
            on_raw_frame=lambda cid, jpg, w, h: self.stream_hub.update_raw_frame(
                cid, jpg, w, h, runtime_mode="deepstream", pipeline_id=self.cfg.pipeline_id
            ),
            on_annotated_frame=lambda cid, jpg, w, h: self.stream_hub.update_annotated_frame(
                cid, jpg, w, h, runtime_mode="deepstream", pipeline_id=self.cfg.pipeline_id
            ),
            enable_preview_tap=True,
        )
        self.ds_builder.build()

        labels: list[str] = []
        for stage in plan.inference_stages:
            if stage.labels:
                labels = list(stage.labels)
                break

        adapter = DeepStreamMetadataAdapter(
            pipeline_id=self.cfg.pipeline_id,
            source_id_to_camera=self.ds_builder.source_id_to_camera,
            labels=labels,
            mux_width=plan.mux_width,
            mux_height=plan.mux_height,
        )
        cam_spec_map = {c.camera_id: c for c in self.cfg.cameras}

        # Attach internal metadata extractor probe on post_tracker (or post_inference/post_streammux)
        meta_pad = (
            self.ds_builder.get_attachment_pad(AttachmentPoint.POST_TRACKER.value)
            or self.ds_builder.get_attachment_pad(AttachmentPoint.POST_INFERENCE.value)
            or self.ds_builder.get_attachment_pad(AttachmentPoint.POST_STREAMMUX.value)
        )
        if meta_pad is not None:
            from gi.repository import Gst  # type: ignore

            def _meta_probe(_pad: Any, info: Any, _u_data: Any) -> Any:
                buf = info.get_buffer()
                if buf is None:
                    return Gst.PadProbeReturn.OK
                now_mono = time.monotonic()
                batch = adapter.extract_from_gst_buffer(buf)
                for frame_meta, objects in batch:
                    prev_ts = self._ds_last_frame_ts.get(frame_meta.camera_id)
                    self._ds_last_frame_ts[frame_meta.camera_id] = now_mono
                    if prev_ts is not None:
                        dt = max(1e-4, now_mono - prev_ts)
                        inst = 1.0 / dt
                        old = self._ds_per_camera_fps.get(frame_meta.camera_id, inst)
                        fps_val = round(old * 0.85 + inst * 0.15, 2)
                        self._ds_per_camera_fps[frame_meta.camera_id] = fps_val
                        frame_meta.fps = fps_val
                    if self._ds_per_camera_fps:
                        self._ds_fps = round(sum(self._ds_per_camera_fps.values()), 2)

                    if self.dispatcher:
                        self.dispatcher.submit(frame_meta, objects)
                        overlays = self.dispatcher.get_camera_overlays(frame_meta.camera_id)
                    else:
                        overlays = []

                    cam_spec = cam_spec_map.get(frame_meta.camera_id)
                    self.stream_hub.update_metadata(
                        frame_meta.camera_id,
                        frame_number=frame_meta.frame_number,
                        fps=frame_meta.fps,
                        timestamp_iso=frame_meta.timestamp.isoformat(),
                        objects=[
                            {
                                "class_id": o.class_id,
                                "label": o.label,
                                "confidence": round(o.confidence, 3),
                                "tracking_id": o.tracking_id,
                                "bbox": [
                                    round(o.bbox.norm_left, 4),
                                    round(o.bbox.norm_top, 4),
                                    round(o.bbox.norm_width, 4),
                                    round(o.bbox.norm_height, 4),
                                ],
                            }
                            for o in objects
                        ],
                        overlays=[
                            {
                                "kind": ov.kind,
                                "color": ov.color,
                                "text": ov.text,
                                "points": ov.points,
                                "rect": ov.rect,
                                "position": ov.position,
                            }
                            for ov in overlays
                        ],
                        rois=cam_spec.rois if cam_spec else [],
                        lines=cam_spec.lines if cam_spec else [],
                        runtime_mode="deepstream",
                        pipeline_id=self.cfg.pipeline_id,
                    )
                return Gst.PadProbeReturn.OK

            meta_pad.add_probe(Gst.PadProbeType.BUFFER, _meta_probe, None)

        # Pre-OSD probe so logic module overlays are rendered onto video by nvdsosd
        pre_osd_pad = self.ds_builder.get_attachment_pad(AttachmentPoint.PRE_OSD.value)
        if pre_osd_pad is not None:
            from gi.repository import Gst  # type: ignore

            cam_to_sid = {cid: sid for sid, cid in self.ds_builder.source_id_to_camera.items()}

            def _pre_osd_probe(_pad: Any, info: Any, _u_data: Any) -> Any:
                buf = info.get_buffer()
                if buf is not None and self.dispatcher:
                    ov_map = {}
                    for cid, sid in cam_to_sid.items():
                        ovs = self.dispatcher.get_camera_overlays(cid)
                        if ovs:
                            ov_map[sid] = ovs
                    if ov_map:
                        adapter.apply_overlays_to_gst_buffer(buf, ov_map)
                return Gst.PadProbeReturn.OK

            pre_osd_pad.add_probe(Gst.PadProbeType.BUFFER, _pre_osd_probe, None)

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
        fps = self.simulator.current_fps if self.simulator else self._ds_fps
        per_cam = self.simulator.per_camera_fps if self.simulator else dict(self._ds_per_camera_fps)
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

    @app.get("/cameras")
    async def list_cameras():
        cam_names = {c.camera_id: c.name for c in runtime.cfg.cameras}
        items = []
        for cam_id in runtime.stream_hub.list_cameras():
            st = runtime.stream_hub.get_latest(cam_id)
            if not st:
                continue
            items.append(
                {
                    "camera_id": st.camera_id,
                    "name": cam_names.get(st.camera_id, st.camera_id),
                    "pipeline_id": st.pipeline_id or runtime.cfg.pipeline_id,
                    "fps": st.fps,
                    "frame_number": st.frame_number,
                    "runtime_mode": st.runtime_mode,
                    "has_raw": bool(st.raw_jpeg_bytes),
                    "has_annotated": bool(st.annotated_jpeg_bytes or st.jpeg_bytes),
                }
            )
        return items

    @app.get("/cameras/{camera_id}/frame.jpg")
    async def latest_frame(camera_id: str, feed: str = Query("annotated")):
        state = runtime.stream_hub.get_latest(camera_id)
        if not state:
            raise HTTPException(status_code=404, detail="No frame available")
        content = state.get_jpeg(feed)
        if not content:
            raise HTTPException(status_code=404, detail="No frame available")
        return Response(content=content, media_type="image/jpeg")

    @app.get("/cameras/{camera_id}/state")
    async def latest_state(camera_id: str):
        state = runtime.stream_hub.get_latest(camera_id)
        if not state:
            return JSONResponse(
                {
                    "camera_id": camera_id,
                    "pipeline_id": runtime.cfg.pipeline_id,
                    "objects": [],
                    "overlays": [],
                    "rois": [],
                    "lines": [],
                    "fps": 0.0,
                    "has_raw": False,
                    "has_annotated": False,
                }
            )
        return {
            "camera_id": state.camera_id,
            "pipeline_id": state.pipeline_id or runtime.cfg.pipeline_id,
            "frame_number": state.frame_number,
            "fps": state.fps,
            "width": state.width,
            "height": state.height,
            "timestamp": state.timestamp_iso,
            "runtime_mode": state.runtime_mode,
            "has_raw": bool(state.raw_jpeg_bytes),
            "has_annotated": bool(state.annotated_jpeg_bytes or state.jpeg_bytes),
            "objects": state.objects,
            "overlays": state.overlays,
            "rois": state.rois,
            "lines": state.lines,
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
