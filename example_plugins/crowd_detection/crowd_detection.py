"""Crowd Detection analytics module (Mode A)."""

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
    """Detects overcrowding when person count exceeds threshold in a frame or ROI."""

    def on_start(self) -> None:
        self._last_alert_ts: float = 0.0

    def process(
        self, frame: FrameMetadata, objects: list[ObjectMetadata]
    ) -> list[AnalyticsEvent]:
        if not self.config.get("enabled", True):
            return []

        threshold = int(self.config.get("threshold", 5))
        cooldown = float(self.config.get("alert_cooldown", 10.0))
        min_conf = float(self.config.get("min_confidence", 0.4))
        roi_id = str(self.config.get("roi_id") or "")
        roi = self.context.get_roi(roi_id) if roi_id else None

        count = 0
        for obj in objects:
            if obj.label.lower() != "person" or obj.confidence < min_conf:
                continue
            if roi is not None and not point_in_polygon(obj.bbox.bottom_center, roi.points):
                continue
            count += 1

        overcrowded = count >= threshold
        color = "#EF4444" if overcrowded else "#76B900"
        self.context.emit_overlay(
            OverlayInstruction(
                kind="text",
                color=color,
                text=f"Crowd: {count}/{threshold}" + (" [ALERT]" if overcrowded else ""),
                position=(0.02, 0.14),
            )
        )

        now = time.monotonic()
        if overcrowded and (now - self._last_alert_ts) >= cooldown:
            self._last_alert_ts = now
            return [
                AnalyticsEvent(
                    event_type="crowd_detected",
                    camera_id=frame.camera_id,
                    pipeline_id=frame.pipeline_id,
                    logic_id=self.context.logic_id,
                    severity="warning" if count < threshold * 2 else "critical",
                    metadata={
                        "person_count": count,
                        "threshold": threshold,
                        "roi_id": roi.id if roi else None,
                    },
                )
            ]
        return []
