"""Loitering Detection analytics module (Mode A)."""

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
    """Detects tracked objects remaining inside an ROI longer than max_dwell_seconds."""

    def on_start(self) -> None:
        self._entered_at: dict[tuple[str, int], float] = {}
        self._alerted: dict[tuple[str, int], float] = {}

    def process(
        self, frame: FrameMetadata, objects: list[ObjectMetadata]
    ) -> list[AnalyticsEvent]:
        max_dwell = float(self.config.get("max_dwell_seconds", 15.0))
        cooldown = float(self.config.get("alert_cooldown", 30.0))
        target_classes = {c.lower() for c in self.config.get("target_classes", ["person"])}
        roi_id = str(self.config.get("roi_id") or "")
        rois = (
            [r for r in self.context.rois if r.id == roi_id or r.name == roi_id]
            if roi_id
            else list(self.context.rois)
        )
        if not rois:
            return []

        now = time.monotonic()
        active_keys: set[tuple[str, int]] = set()
        events: list[AnalyticsEvent] = []

        for obj in objects:
            if obj.tracking_id is None or obj.label.lower() not in target_classes:
                continue
            for roi in rois:
                key = (roi.id, obj.tracking_id)
                if point_in_polygon(obj.bbox.bottom_center, roi.points):
                    active_keys.add(key)
                    start_ts = self._entered_at.setdefault(key, now)
                    dwell = now - start_ts
                    if dwell >= max_dwell:
                        self.context.emit_overlay(
                            OverlayInstruction(
                                kind="rect",
                                color="#F59E0B",
                                thickness=3,
                                rect=(
                                    obj.bbox.norm_left,
                                    obj.bbox.norm_top,
                                    obj.bbox.norm_width,
                                    obj.bbox.norm_height,
                                ),
                            )
                        )
                        last_alert = self._alerted.get(key, 0.0)
                        if (now - last_alert) >= cooldown:
                            self._alerted[key] = now
                            events.append(
                                AnalyticsEvent(
                                    event_type="loitering_detected",
                                    camera_id=frame.camera_id,
                                    pipeline_id=frame.pipeline_id,
                                    logic_id=self.context.logic_id,
                                    severity="warning",
                                    tracking_id=obj.tracking_id,
                                    metadata={
                                        "roi_id": roi.id,
                                        "roi_name": roi.name,
                                        "dwell_seconds": round(dwell, 2),
                                        "threshold_seconds": max_dwell,
                                        "object_label": obj.label,
                                    },
                                )
                            )

        # Clean up exited tracks
        for stale in list(self._entered_at.keys()):
            if stale not in active_keys:
                del self._entered_at[stale]
                self._alerted.pop(stale, None)

        return events
