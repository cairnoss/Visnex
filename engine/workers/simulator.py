"""Explicitly labeled Simulation Mode runner for development/CI hosts without DeepStream."""

from __future__ import annotations

import io
import math
import threading
import time
from datetime import datetime, timezone
from typing import Any, Optional

from PIL import Image, ImageDraw

from engine.outputs.stream_hub import CameraFrameState, StreamHub
from engine.plugins.runner import AsyncLogicDispatcher
from engine.workers.protocol import WorkerCameraSpec
from plugin_sdk.models import (
    BoundingBox,
    FrameMetadata,
    ObjectMetadata,
    OverlayInstruction,
    ROIRegion,
    VirtualLine,
)


class SimulationPipelineRunner:
    """Generates deterministic moving tracked objects and Pillow frames in simulation mode."""

    def __init__(
        self,
        pipeline_id: str,
        cameras: list[WorkerCameraSpec],
        dispatcher: AsyncLogicDispatcher,
        stream_hub: StreamHub,
        target_fps: float = 10.0,
    ) -> None:
        self.pipeline_id = pipeline_id
        self.cameras = cameras
        self.dispatcher = dispatcher
        self.stream_hub = stream_hub
        self.target_fps = max(1.0, min(30.0, target_fps))
        self._running = False
        self._thread: Optional[threading.Thread] = None
        self.frame_count = 0
        self.current_fps = 0.0
        self.per_camera_fps: dict[str, float] = {c.camera_id: 0.0 for c in cameras}

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(
            target=self._loop,
            name=f"sim-worker-{self.pipeline_id}",
            daemon=True,
        )
        self._thread.start()

    def stop(self) -> None:
        self._running = False
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=3.0)

    def _synthesize_objects(self, cam_idx: int, t: float, w: int, h: int) -> list[ObjectMetadata]:
        """Create deterministic moving person & vehicle tracks across the frame."""
        objs: list[ObjectMetadata] = []
        # 2 moving persons (cross horizontal/vertical midlines and linger inside center ROI)
        for p in range(2):
            phase = t * 0.45 + p * 2.1 + cam_idx * 0.7
            cx = 0.5 + 0.36 * math.sin(phase)
            cy = 0.5 + 0.24 * math.cos(phase * 0.7)
            bw = 0.07
            bh = 0.19
            left = max(0.0, cx - bw * 0.5) * w
            top = max(0.0, cy - bh * 0.5) * h
            objs.append(
                ObjectMetadata(
                    class_id=0,
                    label="person",
                    confidence=0.91 - p * 0.04,
                    tracking_id=100 + cam_idx * 10 + p,
                    bbox=BoundingBox.from_pixels(left, top, bw * w, bh * h, w, h),
                )
            )
        # 1 moving vehicle (car)
        vx = ((t * 0.14 + cam_idx * 0.3) % 1.1) - 0.05
        vy = 0.68
        vw, vh = 0.14, 0.14
        objs.append(
            ObjectMetadata(
                class_id=2,
                label="car",
                confidence=0.88,
                tracking_id=200 + cam_idx * 10,
                bbox=BoundingBox.from_pixels(max(0.0, vx) * w, vy * h, vw * w, vh * h, w, h),
            )
        )
        return objs

    def _render_frame(
        self,
        cam: WorkerCameraSpec,
        frame_meta: FrameMetadata,
        objects: list[ObjectMetadata],
        overlays: list[OverlayInstruction],
    ) -> bytes:
        w, h = 640, 360
        img = Image.new("RGB", (w, h), (13, 18, 26))
        draw = ImageDraw.Draw(img)

        # Subtle grid
        for gx in range(0, w, 64):
            draw.line([(gx, 0), (gx, h)], fill=(24, 33, 46), width=1)
        for gy in range(0, h, 60):
            draw.line([(0, gy), (w, gy)], fill=(24, 33, 46), width=1)

        # Draw configured ROIs
        for roi in cam.rois:
            pts = [(int(px * w), int(py * h)) for px, py in roi.get("points", [])]
            if len(pts) >= 3:
                draw.polygon(pts, outline=roi.get("color", "#76B900"))
                draw.text((pts[0][0] + 4, pts[0][1] + 4), roi.get("name", "ROI"), fill="#76B900")

        # Draw configured lines
        for line in cam.lines:
            s = line.get("start", [0.1, 0.5])
            e = line.get("end", [0.9, 0.5])
            draw.line(
                [(int(s[0] * w), int(s[1] * h)), (int(e[0] * w), int(e[1] * h))],
                fill=line.get("color", "#F59E0B"),
                width=2,
            )

        # Draw tracked objects
        for obj in objects:
            x1 = int(obj.bbox.norm_left * w)
            y1 = int(obj.bbox.norm_top * h)
            x2 = int((obj.bbox.norm_left + obj.bbox.norm_width) * w)
            y2 = int((obj.bbox.norm_top + obj.bbox.norm_height) * h)
            color = "#76B900" if obj.label == "person" else "#38BDF8"
            draw.rectangle([x1, y1, x2, y2], outline=color, width=2)
            tag = f"{obj.label} #{obj.tracking_id} {obj.confidence:.2f}"
            draw.text((x1 + 2, max(2, y1 - 12)), tag, fill=color)

        # Draw logic-emitted overlays
        y_text = 32
        for ov in overlays:
            if ov.kind == "text" and ov.text:
                pos = (int(ov.position[0] * w), int(ov.position[1] * h)) if ov.position else (12, y_text)
                draw.text(pos, ov.text, fill=ov.color or "#F59E0B")
                y_text += 14
            elif ov.kind == "rect" and ov.rect:
                rx, ry, rw, rh = ov.rect
                draw.rectangle(
                    [int(rx * w), int(ry * h), int((rx + rw) * w), int((ry + rh) * h)],
                    outline=ov.color or "#EF4444",
                    width=ov.thickness,
                )

        # Explicit simulation watermark banner
        draw.rectangle([0, 0, w, 24], fill=(22, 29, 40))
        draw.text(
            (8, 6),
            f"SIMULATION MODE | {cam.name} ({cam.camera_id}) | Frame #{frame_meta.frame_number} | {frame_meta.fps:.1f} FPS",
            fill="#F59E0B",
        )

        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=75)
        return buf.getvalue()

    def _loop(self) -> None:
        interval = 1.0 / self.target_fps
        t_start = time.monotonic()
        last_tick = t_start

        while self._running:
            tick_start = time.monotonic()
            dt = max(1e-3, tick_start - last_tick)
            last_tick = tick_start
            inst_fps = 1.0 / dt
            self.current_fps = inst_fps if self.frame_count == 0 else (self.current_fps * 0.85 + inst_fps * 0.15)
            self.frame_count += 1
            elapsed = tick_start - t_start

            for idx, cam in enumerate(self.cameras):
                w, h = 640, 360
                now = datetime.now(timezone.utc)
                frame_meta = FrameMetadata(
                    camera_id=cam.camera_id,
                    source_id=idx,
                    pipeline_id=self.pipeline_id,
                    frame_number=self.frame_count,
                    timestamp=now,
                    pts_ns=int(elapsed * 1e9),
                    width=w,
                    height=h,
                    fps=round(self.current_fps, 2),
                    runtime_mode="simulation",
                )
                self.per_camera_fps[cam.camera_id] = round(self.current_fps, 2)
                objects = self._synthesize_objects(idx, elapsed, w, h)
                self.dispatcher.submit(frame_meta, objects)
                overlays = self.dispatcher.get_camera_overlays(cam.camera_id)
                jpeg_bytes = self._render_frame(cam, frame_meta, objects, overlays)

                self.stream_hub.publish(
                    CameraFrameState(
                        camera_id=cam.camera_id,
                        frame_number=self.frame_count,
                        fps=round(self.current_fps, 2),
                        width=w,
                        height=h,
                        timestamp_iso=now.isoformat(),
                        runtime_mode="simulation",
                        jpeg_bytes=jpeg_bytes,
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
                    )
                )

            sleep_for = interval - (time.monotonic() - tick_start)
            if sleep_for > 0:
                time.sleep(sleep_for)
