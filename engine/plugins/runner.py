"""Asynchronous multi-module per-camera logic dispatcher with bounded queues & backpressure."""

from __future__ import annotations

import logging
import queue
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Literal, Optional

from engine.plugins.loader import LoadedPluginClass, PluginLoader
from engine.plugins.sandbox_runner import SandboxLogicRunner
from plugin_sdk.manifest import validate_config_against_manifest
from plugin_sdk.models import (
    AnalyticsEvent,
    FrameMetadata,
    LogicContext,
    ObjectMetadata,
    OverlayInstruction,
    ROIRegion,
    VirtualLine,
)

logger = logging.getLogger("deepstream_studio.logic_runner")

BackpressurePolicy = Literal["drop_oldest", "drop_newest", "block_timeout"]


@dataclass
class LogicInstanceSlot:
    camera_id: str
    logic_id: str
    loaded: LoadedPluginClass
    context: LogicContext
    instance: Any
    enabled: bool = True
    exec_count: int = 0
    error_count: int = 0
    last_error: Optional[str] = None
    avg_exec_ms: float = 0.0
    latest_overlays: list[OverlayInstruction] = field(default_factory=list)


class AsyncLogicDispatcher:
    """Dispatches shared normalized metadata to multiple independent logic modules per camera."""

    def __init__(
        self,
        pipeline_id: str,
        *,
        max_queue_size: int = 32,
        backpressure_policy: BackpressurePolicy = "drop_oldest",
        on_events: Optional[Callable[[list[AnalyticsEvent]], None]] = None,
    ) -> None:
        self.pipeline_id = pipeline_id
        self.max_queue_size = max(1, max_queue_size)
        self.backpressure_policy = backpressure_policy
        self.on_events = on_events

        self._lock = threading.RLock()
        self._slots: dict[str, dict[str, LogicInstanceSlot]] = {}  # camera_id -> logic_id -> slot
        self._queue: queue.Queue[tuple[FrameMetadata, list[ObjectMetadata], Optional[Any]]] = queue.Queue(
            maxsize=self.max_queue_size
        )
        self._dropped_frames = 0
        self._running = False
        self._thread: Optional[threading.Thread] = None
        self._loader = PluginLoader()
        self._latest_images: dict[str, Any] = {}

    def register_module(
        self,
        *,
        camera_id: str,
        loaded: LoadedPluginClass,
        raw_config: dict[str, Any],
        rois: Optional[list[ROIRegion]] = None,
        lines: Optional[list[VirtualLine]] = None,
        enabled: bool = True,
        sandboxed: bool = False,
    ) -> None:
        """Instantiate and start an independent logic instance for one camera."""
        logic_id = loaded.manifest.id
        validated_cfg = validate_config_against_manifest(loaded.manifest, raw_config)
        ctx = LogicContext(
            camera_id=camera_id,
            pipeline_id=self.pipeline_id,
            logic_id=logic_id,
            rois=rois or [],
            lines=lines or [],
            frame_image_provider=lambda cid=camera_id: self._latest_images.get(cid),
            logger=logger,
        )
        if sandboxed or loaded.manifest.trust_level == "sandboxed":
            instance: Any = SandboxLogicRunner(
                entrypoint_path=loaded.entrypoint_path,
                class_name=loaded.manifest.class_name,
                config=validated_cfg,
                context=ctx,
            )
        else:
            instance = loaded.plugin_class(validated_cfg, ctx)

        if hasattr(instance, "on_start"):
            instance.on_start()

        slot = LogicInstanceSlot(
            camera_id=camera_id,
            logic_id=logic_id,
            loaded=loaded,
            context=ctx,
            instance=instance,
            enabled=enabled,
        )
        with self._lock:
            self._slots.setdefault(camera_id, {})[logic_id] = slot

    def update_module_config(
        self, camera_id: str, logic_id: str, raw_config: dict[str, Any], enabled: Optional[bool] = None
    ) -> bool:
        with self._lock:
            slot = self._slots.get(camera_id, {}).get(logic_id)
            if not slot:
                return False
            if enabled is not None:
                slot.enabled = enabled
            validated = validate_config_against_manifest(slot.loaded.manifest, raw_config)
            if hasattr(slot.instance, "on_config_update"):
                slot.instance.on_config_update(validated)
            return True

    def update_camera_rois(
        self, camera_id: str, rois: list[ROIRegion], lines: list[VirtualLine]
    ) -> None:
        with self._lock:
            for slot in self._slots.get(camera_id, {}).values():
                slot.context.rois = list(rois)
                slot.context.lines = list(lines)

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(
            target=self._worker_loop,
            name=f"logic-dispatch-{self.pipeline_id}",
            daemon=True,
        )
        self._thread.start()

    def stop(self) -> None:
        self._running = False
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=3.0)
        with self._lock:
            for cam_slots in self._slots.values():
                for slot in cam_slots.values():
                    try:
                        if hasattr(slot.instance, "on_stop"):
                            slot.instance.on_stop()
                    except Exception as exc:
                        logger.warning("Error stopping logic '%s': %s", slot.logic_id, exc)
            self._slots.clear()

    def submit(
        self, frame: FrameMetadata, objects: list[ObjectMetadata], frame_image: Optional[Any] = None
    ) -> bool:
        """Non-blocking enqueue of detached frame metadata with configured backpressure."""
        if frame_image is not None:
            self._latest_images[frame.camera_id] = frame_image

        try:
            self._queue.put_nowait((frame, objects, frame_image))
            return True
        except queue.Full:
            if self.backpressure_policy == "drop_newest":
                self._dropped_frames += 1
                return False
            if self.backpressure_policy == "drop_oldest":
                try:
                    self._queue.get_nowait()
                except queue.Empty:
                    pass
                self._dropped_frames += 1
                try:
                    self._queue.put_nowait((frame, objects, frame_image))
                    return True
                except queue.Full:
                    return False
            # block_timeout
            try:
                self._queue.put((frame, objects, frame_image), timeout=0.05)
                return True
            except queue.Full:
                self._dropped_frames += 1
                return False

    def process_sync(
        self, frame: FrameMetadata, objects: list[ObjectMetadata]
    ) -> tuple[list[AnalyticsEvent], list[OverlayInstruction]]:
        """Synchronously process one frame across all enabled modules for its camera."""
        emitted: list[AnalyticsEvent] = []
        overlays: list[OverlayInstruction] = []

        with self._lock:
            slots = list(self._slots.get(frame.camera_id, {}).values())

        for slot in slots:
            if not slot.enabled:
                continue
            t0 = time.perf_counter()
            try:
                res = slot.instance.process(frame, objects) or []
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                slot.exec_count += 1
                slot.avg_exec_ms = (
                    elapsed_ms
                    if slot.exec_count == 1
                    else (slot.avg_exec_ms * 0.9 + elapsed_ms * 0.1)
                )
                slot_overlays = slot.context.drain_overlays()
                slot.latest_overlays = slot_overlays
                overlays.extend(slot_overlays)
                emitted.extend(res)
            except Exception as exc:
                slot.error_count += 1
                slot.last_error = str(exc)
                logger.exception(
                    "Logic '%s' failed on camera '%s': %s", slot.logic_id, frame.camera_id, exc
                )

        if emitted and self.on_events:
            self.on_events(emitted)
        return emitted, overlays

    def _worker_loop(self) -> None:
        while self._running:
            try:
                frame, objects, _img = self._queue.get(timeout=0.1)
            except queue.Empty:
                continue
            self.process_sync(frame, objects)

    def get_camera_overlays(self, camera_id: str) -> list[OverlayInstruction]:
        with self._lock:
            out: list[OverlayInstruction] = []
            for slot in self._slots.get(camera_id, {}).values():
                if slot.enabled:
                    out.extend(slot.latest_overlays)
            return out

    def get_metrics(self) -> dict[str, Any]:
        with self._lock:
            modules = []
            for cam_id, cam_slots in self._slots.items():
                for logic_id, slot in cam_slots.items():
                    modules.append(
                        {
                            "camera_id": cam_id,
                            "logic_id": logic_id,
                            "enabled": slot.enabled,
                            "exec_count": slot.exec_count,
                            "error_count": slot.error_count,
                            "last_error": slot.last_error,
                            "avg_exec_ms": round(slot.avg_exec_ms, 3),
                        }
                    )
            return {
                "queue_depth": self._queue.qsize(),
                "max_queue_size": self.max_queue_size,
                "dropped_frames": self._dropped_frames,
                "modules": modules,
            }
