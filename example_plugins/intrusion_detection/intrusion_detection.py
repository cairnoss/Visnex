"""Intrusion Detection analytics module (Mode A)."""

from __future__ import annotations

import time

from plugin_sdk import (
    AnalyticsEvent,
    FrameMetadata,
    Logic,
    ObjectMetadata,
    OverlayInstruction,
    point_in_polygon,
)


class LogicModule(Logic):
    """Detects unauthorized entry of target object classes into restricted ROI zones."""

    def on_start(self) -> None:
        self._last_alert: dict[str, float] = {}

    def process(
        self, frame: FrameMetadata, objects: list[ObjectMetadata]
    ) -> list[AnalyticsEvent]:
        target_classes = {c.lower() for c in self.config.get("target_classes", ["person"])}
        min_conf = float(self.config.get("min_confidence", 0.4))
        cooldown = float(self.config.get("alert_cooldown", 10.0))
        severity = str(self.config.get("severity", "warning"))
        roi_id = str(self.config.get("roi_id") or "")

        rois = (
            [r for r in self.context.rois if r.id == roi_id or r.name == roi_id]
            if roi_id
            else [
                r
                for r in self.context.rois
                if r.roi_type in {"restricted_zone", "polygon", "rectangle"}
            ]
        )
        if not rois:
            return []

        events: list[AnalyticsEvent] = []
        now = time.monotonic()

        for obj in objects:
            if obj.confidence < min_conf or obj.label.lower() not in target_classes:
                continue
            for roi in rois:
                if point_in_polygon(obj.bbox.bottom_center, roi.points):
                    self.context.emit_overlay(
                        OverlayInstruction(
                            kind="rect",
                            color="#EF4444",
                            thickness=3,
                            rect=(
                                obj.bbox.norm_left,
                                obj.bbox.norm_top,
                                obj.bbox.norm_width,
                                obj.bbox.norm_height,
                            ),
                        )
                    )
                    key = f"{roi.id}:{obj.tracking_id if obj.tracking_id is not None else obj.label}"
                    last = self._last_alert.get(key, 0.0)
                    if (now - last) >= cooldown:
                        self._last_alert[key] = now
                        events.append(
                            AnalyticsEvent(
                                event_type="intrusion_detected",
                                camera_id=frame.camera_id,
                                pipeline_id=frame.pipeline_id,
                                logic_id=self.context.logic_id,
                                severity=severity,  # type: ignore[arg-type]
                                tracking_id=obj.tracking_id,
                                metadata={
                                    "roi_id": roi.id,
                                    "roi_name": roi.name,
                                    "object_label": obj.label,
                                    "confidence": round(obj.confidence, 3),
                                },
                            )
                        )
        return events
