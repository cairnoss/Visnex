"""Explicitly labeled Simulation Mode runner producing both Raw Live Input and AI Output feeds."""

from __future__ import annotations

import io
import math
import threading
import time
from datetime import datetime, timezone
from typing import Optional

from PIL import Image, ImageDraw

from engine.outputs.stream_hub import CameraFrameState, StreamHub
from engine.plugins.runner import AsyncLogicDispatcher
from engine.workers.protocol import WorkerCameraSpec
from plugin_sdk.models import (
    BoundingBox,
    FrameMetadata,
    ObjectMetadata,
    OverlayInstruction,
)


def _encode_jpeg(img: Image.Image, quality: int = 75) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=quality)
    return buf.getvalue()


class SimulationPipelineRunner:
    """Generates deterministic moving tracked objects and dual raw/AI Pillow frames in simulation mode."""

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

    def _render_raw_scene(
        self,
        cam: WorkerCameraSpec,
        frame_meta: FrameMetadata,
        objects: list[ObjectMetadata],
    ) -> Image.Image:
        """Render clean live input camera scene WITHOUT AI boxes, ROIs, or overlays."""
        w, h = 640, 360
        img = Image.new("RGB", (w, h), (15, 20, 28))
        draw = ImageDraw.Draw(img)

        # Subtle surveillance floor perspective grid
        for gx in range(0, w, 64):
            draw.line([(gx, 24), (gx, h)], fill=(25, 34, 46), width=1)
        for gy in range(24, h, 48):
            draw.line([(0, gy), (w, gy)], fill=(25, 34, 46), width=1)
        draw.line([(0, int(h * 0.62)), (w, int(h * 0.62))], fill=(36, 49, 66), width=2)

        # Draw natural physical silhouettes of objects (simulating raw camera capture)
        for obj in objects:
            x1 = int(obj.bbox.norm_left * w)
            y1 = int(obj.bbox.norm_top * h)
            x2 = int((obj.bbox.norm_left + obj.bbox.norm_width) * w)
            y2 = int((obj.bbox.norm_top + obj.bbox.norm_height) * h)
            cx = (x1 + x2) // 2
            if obj.label == "person":
                head_r = max(4, (x2 - x1) // 4)
                draw.ellipse([cx - head_r, y1 + 2, cx + head_r, y1 + 2 + head_r * 2], fill=(176, 190, 208))
                draw.rounded_rectangle(
                    [x1 + 6, y1 + 2 + head_r * 2, x2 - 6, y2 - 4],
                    radius=6,
                    fill=(108, 128, 152),
                )
            else:
                # Vehicle body + wheels
                draw.rounded_rectangle([x1 + 2, y1 + 8, x2 - 2, y2 - 6], radius=8, fill=(96, 122, 150))
                draw.rectangle([x1 + 14, y1 + 12, x2 - 14, y1 + 24], fill=(160, 190, 215))
                draw.ellipse([x1 + 8, y2 - 14, x1 + 22, y2], fill=(32, 38, 48))
                draw.ellipse([x2 - 22, y2 - 14, x2 - 8, y2], fill=(32, 38, 48))

        draw.rectangle([0, 0, w, 24], fill=(19, 25, 35))
        draw.text(
            (8, 6),
            f"RAW LIVE FEED (SIM) | {cam.name} | {frame_meta.timestamp.strftime('%H:%M:%S')} | {frame_meta.fps:.1f} FPS",
            fill="#93A1B3",
        )
        return img

    def _render_annotated_frame(
        self,
        raw_img: Image.Image,
        cam: WorkerCameraSpec,
        frame_meta: FrameMetadata,
        objects: list[ObjectMetadata],
        overlays: list[OverlayInstruction],
    ) -> bytes:
        """Clone raw scene and render ROIs, virtual lines, AI detection boxes, and logic overlays."""
        w, h = raw_img.size
        img = raw_img.copy()
        draw = ImageDraw.Draw(img)

        # Configured ROIs
        for roi in cam.rois:
            pts = [(int(px * w), int(py * h)) for px, py in roi.get("points", [])]
            if len(pts) >= 3:
                draw.polygon(pts, outline=roi.get("color", "#76B900"), width=2)
                draw.text((pts[0][0] + 4, pts[0][1] + 4), roi.get("name", "ROI"), fill="#76B900")

        # Configured lines
        for line in cam.lines:
            s = line.get("start", [0.1, 0.5])
            e = line.get("end", [0.9, 0.5])
            draw.line(
                [(int(s[0] * w), int(s[1] * h)), (int(e[0] * w), int(e[1] * h))],
                fill=line.get("color", "#F59E0B"),
                width=2,
            )

        # AI Detections + tracking IDs
        for obj in objects:
            x1 = int(obj.bbox.norm_left * w)
            y1 = int(obj.bbox.norm_top * h)
            x2 = int((obj.bbox.norm_left + obj.bbox.norm_width) * w)
            y2 = int((obj.bbox.norm_top + obj.bbox.norm_height) * h)
            color = "#76B900" if obj.label == "person" else "#38BDF8"
            draw.rectangle([x1, y1, x2, y2], outline=color, width=2)
            tag = f"{obj.label} #{obj.tracking_id} {obj.confidence:.2f}"
            draw.rectangle([x1, max(24, y1 - 14), x1 + len(tag) * 6 + 6, max(38, y1)], fill=(12, 18, 26))
            draw.text((x1 + 3, max(25, y1 - 13)), tag, fill=color)

        # Logic-emitted overlays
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
            f"SIMULATION AI OUTPUT | {cam.name} ({cam.camera_id}) | Frame #{frame_meta.frame_number} | {frame_meta.fps:.1f} FPS",
            fill="#76B900",
        )
        return _encode_jpeg(img)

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

                raw_img = self._render_raw_scene(cam, frame_meta, objects)
                raw_jpeg = _encode_jpeg(raw_img)
                annotated_jpeg = self._render_annotated_frame(raw_img, cam, frame_meta, objects, overlays)

                self.stream_hub.publish(
                    CameraFrameState(
                        camera_id=cam.camera_id,
                        pipeline_id=self.pipeline_id,
                        frame_number=self.frame_count,
                        fps=round(self.current_fps, 2),
                        width=w,
                        height=h,
                        timestamp_iso=now.isoformat(),
                        runtime_mode="simulation",
                        raw_jpeg_bytes=raw_jpeg,
                        annotated_jpeg_bytes=annotated_jpeg,
                        jpeg_bytes=annotated_jpeg,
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
                        rois=cam.rois,
                        lines=cam.lines,
                    )
                )

            sleep_for = interval - (time.monotonic() - tick_start)
            if sleep_for > 0:
                time.sleep(sleep_for)
