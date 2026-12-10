"""Per-camera live frame, AI detection metadata, and WebRTC signaling hub."""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import Any, Optional


@dataclass
class CameraFrameState:
    camera_id: str
    pipeline_id: str = ""
    frame_number: int = 0
    fps: float = 0.0
    width: int = 640
    height: int = 360
    timestamp_iso: str = ""
    runtime_mode: str = "simulation"
    raw_jpeg_bytes: bytes = b""
    annotated_jpeg_bytes: bytes = b""
    jpeg_bytes: bytes = b""
    objects: list[dict[str, Any]] = field(default_factory=list)
    overlays: list[dict[str, Any]] = field(default_factory=list)
    rois: list[dict[str, Any]] = field(default_factory=list)
    lines: list[dict[str, Any]] = field(default_factory=list)

    def __post_init__(self) -> None:
        if self.jpeg_bytes and not self.annotated_jpeg_bytes:
            self.annotated_jpeg_bytes = self.jpeg_bytes
        elif self.annotated_jpeg_bytes and not self.jpeg_bytes:
            self.jpeg_bytes = self.annotated_jpeg_bytes

    def get_jpeg(self, feed: str = "annotated") -> bytes:
        if feed == "raw":
            return self.raw_jpeg_bytes or self.annotated_jpeg_bytes or self.jpeg_bytes
        return self.annotated_jpeg_bytes or self.jpeg_bytes or self.raw_jpeg_bytes


class StreamHub:
    """Thread-safe latest raw/annotated frames & detection metadata buffer."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._frames: dict[str, CameraFrameState] = {}

    def publish(self, state: CameraFrameState) -> None:
        with self._lock:
            self._frames[state.camera_id] = state

    def update_raw_frame(
        self,
        camera_id: str,
        raw_jpeg_bytes: bytes,
        width: int,
        height: int,
        runtime_mode: str = "deepstream",
        pipeline_id: str = "",
    ) -> None:
        with self._lock:
            cur = self._frames.get(camera_id)
            if cur is None:
                cur = CameraFrameState(
                    camera_id=camera_id,
                    pipeline_id=pipeline_id,
                    width=width,
                    height=height,
                    runtime_mode=runtime_mode,
                    raw_jpeg_bytes=raw_jpeg_bytes,
                )
                self._frames[camera_id] = cur
            else:
                cur.raw_jpeg_bytes = raw_jpeg_bytes
                cur.width = width
                cur.height = height
                cur.runtime_mode = runtime_mode
                if pipeline_id:
                    cur.pipeline_id = pipeline_id

    def update_annotated_frame(
        self,
        camera_id: str,
        annotated_jpeg_bytes: bytes,
        width: int,
        height: int,
        runtime_mode: str = "deepstream",
        pipeline_id: str = "",
    ) -> None:
        with self._lock:
            cur = self._frames.get(camera_id)
            if cur is None:
                cur = CameraFrameState(
                    camera_id=camera_id,
                    pipeline_id=pipeline_id,
                    width=width,
                    height=height,
                    runtime_mode=runtime_mode,
                    annotated_jpeg_bytes=annotated_jpeg_bytes,
                    jpeg_bytes=annotated_jpeg_bytes,
                )
                self._frames[camera_id] = cur
            else:
                cur.annotated_jpeg_bytes = annotated_jpeg_bytes
                cur.jpeg_bytes = annotated_jpeg_bytes
                cur.width = width
                cur.height = height
                cur.runtime_mode = runtime_mode
                if pipeline_id:
                    cur.pipeline_id = pipeline_id

    def update_metadata(
        self,
        camera_id: str,
        *,
        frame_number: int,
        fps: float,
        timestamp_iso: str,
        objects: list[dict[str, Any]],
        overlays: list[dict[str, Any]],
        rois: Optional[list[dict[str, Any]]] = None,
        lines: Optional[list[dict[str, Any]]] = None,
        runtime_mode: str = "deepstream",
        pipeline_id: str = "",
    ) -> None:
        with self._lock:
            cur = self._frames.get(camera_id)
            if cur is None:
                cur = CameraFrameState(camera_id=camera_id, pipeline_id=pipeline_id, runtime_mode=runtime_mode)
                self._frames[camera_id] = cur
            cur.frame_number = frame_number
            cur.fps = fps
            cur.timestamp_iso = timestamp_iso
            cur.objects = objects
            cur.overlays = overlays
            cur.runtime_mode = runtime_mode
            if pipeline_id:
                cur.pipeline_id = pipeline_id
            if rois is not None:
                cur.rois = rois
            if lines is not None:
                cur.lines = lines

    def get_latest(self, camera_id: str) -> Optional[CameraFrameState]:
        with self._lock:
            return self._frames.get(camera_id)

    def list_cameras(self) -> list[str]:
        with self._lock:
            return list(self._frames.keys())
