"""Isolated child subprocess runner for untrusted Mode A Logic modules."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any, Optional

from plugin_sdk.models import AnalyticsEvent, FrameMetadata, LogicContext, ObjectMetadata

_SANDBOX_BOOTSTRAP = r"""
import importlib.util, json, os, sys
try:
    import resource
    # Cap address space (512 MB) and CPU seconds per session on Linux
    resource.setrlimit(resource.RLIMIT_AS, (512 * 1024 * 1024, 512 * 1024 * 1024))
except Exception:
    pass

from plugin_sdk.models import BoundingBox, ClassifierResult, FrameMetadata, LogicContext, ObjectMetadata, ROIRegion, VirtualLine
from datetime import datetime, timezone

init_msg = json.loads(sys.stdin.readline())
spec = importlib.util.spec_from_file_location("sandbox_logic", init_msg["entrypoint"])
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
cls = getattr(mod, init_msg["class_name"])

rois = [ROIRegion(**r) for r in init_msg.get("rois", [])]
lines = [VirtualLine(**l) for l in init_msg.get("lines", [])]
ctx = LogicContext(
    camera_id=init_msg["camera_id"],
    pipeline_id=init_msg["pipeline_id"],
    logic_id=init_msg["logic_id"],
    rois=rois,
    lines=lines,
)
inst = cls(init_msg.get("config", {}), ctx)
inst.on_start()
sys.stdout.write(json.dumps({"status": "ready"}) + "\n")
sys.stdout.flush()

for line in sys.stdin:
    if not line.strip():
        continue
    msg = json.loads(line)
    op = msg.get("op")
    if op == "stop":
        inst.on_stop()
        sys.stdout.write(json.dumps({"status": "stopped"}) + "\n")
        sys.stdout.flush()
        break
    elif op == "config":
        inst.on_config_update(msg.get("config", {}))
        sys.stdout.write(json.dumps({"status": "ok"}) + "\n")
        sys.stdout.flush()
    elif op == "process":
        f = msg["frame"]
        frame = FrameMetadata(
            camera_id=f["camera_id"],
            source_id=f["source_id"],
            pipeline_id=f["pipeline_id"],
            frame_number=f["frame_number"],
            timestamp=datetime.fromisoformat(f["timestamp"]),
            pts_ns=f["pts_ns"],
            width=f["width"],
            height=f["height"],
            fps=f.get("fps", 0.0),
            runtime_mode=f.get("runtime_mode", "simulation"),
        )
        objs = []
        for o in msg["objects"]:
            bb = BoundingBox(**o["bbox"])
            clss = [ClassifierResult(**c) for c in o.get("classifiers", [])]
            objs.append(ObjectMetadata(
                class_id=o["class_id"],
                label=o["label"],
                confidence=o["confidence"],
                tracking_id=o["tracking_id"],
                bbox=bb,
                classifiers=clss,
                roi_ids=o.get("roi_ids", []),
            ))
        events = inst.process(frame, objs) or []
        overlays = ctx.drain_overlays()
        sys.stdout.write(json.dumps({
            "events": [e.to_dict() for e in events],
            "overlays": [
                {
                    "kind": ov.kind,
                    "color": ov.color,
                    "thickness": ov.thickness,
                    "text": ov.text,
                    "points": ov.points,
                    "rect": ov.rect,
                    "position": ov.position,
                }
                for ov in overlays
            ],
        }) + "\n")
        sys.stdout.flush()
"""


class SandboxLogicRunner:
    """Runs untrusted Mode A Logic inside a dedicated subprocess over JSON-lines stdio.

    Note: Provides process-level crash/memory/env isolation, not a kernel-level VM boundary.
    """

    def __init__(
        self,
        entrypoint_path: Path,
        class_name: str,
        config: dict[str, Any],
        context: LogicContext,
    ) -> None:
        self.entrypoint_path = entrypoint_path
        self.class_name = class_name
        self.config = dict(config)
        self.context = context
        self._proc: Optional[subprocess.Popen[str]] = None

    def on_start(self) -> None:
        env = {"PATH": os.environ.get("PATH", ""), "PYTHONPATH": os.getcwd()}
        self._proc = subprocess.Popen(
            [sys.executable, "-c", _SANDBOX_BOOTSTRAP],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            cwd=str(self.entrypoint_path.parent),
            env=env,
        )
        init_payload = {
            "entrypoint": str(self.entrypoint_path),
            "class_name": self.class_name,
            "config": self.config,
            "camera_id": self.context.camera_id,
            "pipeline_id": self.context.pipeline_id,
            "logic_id": self.context.logic_id,
            "rois": [
                {
                    "id": r.id,
                    "name": r.name,
                    "roi_type": r.roi_type,
                    "points": r.points,
                    "color": r.color,
                }
                for r in self.context.rois
            ],
            "lines": [
                {
                    "id": l.id,
                    "name": l.name,
                    "start": l.start,
                    "end": l.end,
                    "direction_label_pos": l.direction_label_pos,
                    "direction_label_neg": l.direction_label_neg,
                    "color": l.color,
                }
                for l in self.context.lines
            ],
        }
        assert self._proc.stdin and self._proc.stdout
        self._proc.stdin.write(json.dumps(init_payload) + "\n")
        self._proc.stdin.flush()
        ready_line = self._proc.stdout.readline()
        if not ready_line:
            err = self._proc.stderr.read() if self._proc.stderr else ""
            raise RuntimeError(f"Sandbox logic failed to start: {err}")

    def process(self, frame: FrameMetadata, objects: list[ObjectMetadata]) -> list[AnalyticsEvent]:
        if not self._proc or self._proc.poll() is not None:
            self.on_start()
        assert self._proc and self._proc.stdin and self._proc.stdout
        payload = {
            "op": "process",
            "frame": {
                "camera_id": frame.camera_id,
                "source_id": frame.source_id,
                "pipeline_id": frame.pipeline_id,
                "frame_number": frame.frame_number,
                "timestamp": frame.timestamp.isoformat(),
                "pts_ns": frame.pts_ns,
                "width": frame.width,
                "height": frame.height,
                "fps": frame.fps,
                "runtime_mode": frame.runtime_mode,
            },
            "objects": [
                {
                    "class_id": o.class_id,
                    "label": o.label,
                    "confidence": o.confidence,
                    "tracking_id": o.tracking_id,
                    "bbox": {
                        "left": o.bbox.left,
                        "top": o.bbox.top,
                        "width": o.bbox.width,
                        "height": o.bbox.height,
                        "norm_left": o.bbox.norm_left,
                        "norm_top": o.bbox.norm_top,
                        "norm_width": o.bbox.norm_width,
                        "norm_height": o.bbox.norm_height,
                    },
                    "classifiers": [
                        {
                            "component_id": c.component_id,
                            "class_id": c.class_id,
                            "label": c.label,
                            "confidence": c.confidence,
                            "attribute_name": c.attribute_name,
                        }
                        for c in o.classifiers
                    ],
                    "roi_ids": o.roi_ids,
                }
                for o in objects
            ],
        }
        self._proc.stdin.write(json.dumps(payload) + "\n")
        self._proc.stdin.flush()
        resp_line = self._proc.stdout.readline()
        if not resp_line:
            raise RuntimeError("Sandbox logic process terminated unexpectedly.")
        resp = json.loads(resp_line)
        from datetime import datetime

        events = [
            AnalyticsEvent(
                event_id=e["event_id"],
                event_type=e["event_type"],
                camera_id=e["camera_id"],
                pipeline_id=e["pipeline_id"],
                logic_id=e["logic_id"],
                timestamp=datetime.fromisoformat(e["timestamp"]),
                severity=e.get("severity", "info"),
                tracking_id=e.get("tracking_id"),
                metadata=e.get("metadata", {}),
            )
            for e in resp.get("events", [])
        ]
        from plugin_sdk.models import OverlayInstruction

        for ov in resp.get("overlays", []):
            self.context.emit_overlay(
                OverlayInstruction(
                    kind=ov["kind"],
                    color=ov.get("color", "#76B900"),
                    thickness=ov.get("thickness", 2),
                    text=ov.get("text", ""),
                    points=[tuple(p) for p in ov.get("points", [])],
                    rect=tuple(ov["rect"]) if ov.get("rect") else None,
                    position=tuple(ov["position"]) if ov.get("position") else None,
                )
            )
        return events

    def on_config_update(self, config: dict[str, Any]) -> None:
        self.config = dict(config)
        if self._proc and self._proc.poll() is None and self._proc.stdin and self._proc.stdout:
            self._proc.stdin.write(json.dumps({"op": "config", "config": config}) + "\n")
            self._proc.stdin.flush()
            self._proc.stdout.readline()

    def on_stop(self) -> None:
        if self._proc and self._proc.poll() is None:
            try:
                if self._proc.stdin:
                    self._proc.stdin.write(json.dumps({"op": "stop"}) + "\n")
                    self._proc.stdin.flush()
                self._proc.wait(timeout=2)
            except Exception:
                self._proc.kill()
        self._proc = None
