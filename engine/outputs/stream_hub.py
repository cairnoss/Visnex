"""Per-camera live frame, detection metadata, and WebRTC signaling hub."""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import Any, Optional


@dataclass
class CameraFrameState:
    camera_id: str
    frame_number: int = 0
    fps: float = 0.0
    width: int = 640
    height: int = 360
    timestamp_iso: str = ""
    runtime_mode: str = "simulation"
    jpeg_bytes: bytes = b""
    objects: list[dict[str, Any]] = field(default_factory=list)
    overlays: list[dict[str, Any]] = field(default_factory=list)


class StreamHub:
    """Thread-safe latest-frame & overlay buffer for low-latency WebSocket streaming."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._frames: dict[str, CameraFrameState] = {}

    def publish(self, state: CameraFrameState) -> None:
        with self._lock:
            self._frames[state.camera_id] = state

    def get_latest(self, camera_id: str) -> Optional[CameraFrameState]:
        with self._lock:
            return self._frames.get(camera_id)

    def list_cameras(self) -> list[str]:
        with self._lock:
            return list(self._frames.keys())
