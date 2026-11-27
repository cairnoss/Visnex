"""Object Dwell Time analytics module (Mode A)."""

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
    """Measures dwell duration per tracked object inside configured zones and emits summary/alerts."""

    def on_start(self) -> None:
        self._entry_times: dict[tuple[str, int], float] = {}
        self._alerted: set[tuple[str, int]] = set()
        self.completed_dwells: list[float] = []

    def process(
        self, frame: FrameMetadata, objects: list[ObjectMetadata]
    ) -> list[AnalyticsEvent]:
        alert_after = float(self.config.get("alert_threshold_sec", 20.0))
        target_classes = {c.lower() for c in self.config.get("target_classes", ["person", "car"])}
        rois = list(self.context.rois)
        if not rois:
            return []

        now = time.monotonic()
        active: set[tuple[str, int]] = set()
        events: list[AnalyticsEvent] = []

        for obj in objects:
            if obj.tracking_id is None or obj.label.lower() not in target_classes:
                continue
            for roi in rois:
                if point_in_polygon(obj.bbox.bottom_center, roi.points):
                    key = (roi.id, obj.tracking_id)
                    active.add(key)
                    t0 = self._entry_times.setdefault(key, now)
                    dwell = now - t0
                    self.context.emit_overlay(
                        OverlayInstruction(
                            kind="text",
                            color="#38BDF8",
                            text=f"#{obj.tracking_id}: {dwell:.1f}s",
                            position=(obj.bbox.norm_left, max(0.05, obj.bbox.norm_top - 0.03)),
                        )
                    )
                    if dwell >= alert_after and key not in self._alerted:
                        self._alerted.add(key)
                        events.append(
                            AnalyticsEvent(
                                event_type="dwell_threshold_exceeded",
                                camera_id=frame.camera_id,
                                pipeline_id=frame.pipeline_id,
                                logic_id=self.context.logic_id,
                                severity="info",
                                tracking_id=obj.tracking_id,
                                metadata={
                                    "roi_id": roi.id,
                                    "dwell_seconds": round(dwell, 2),
                                    "object_label": obj.label,
                                },
                            )
                        )

        for key in list(self._entry_times.keys()):
            if key not in active:
                dwell = now - self._entry_times.pop(key)
                self._alerted.discard(key)
                self.completed_dwells.append(dwell)
                events.append(
                    AnalyticsEvent(
                        event_type="object_dwell_completed",
                        camera_id=frame.camera_id,
                        pipeline_id=frame.pipeline_id,
                        logic_id=self.context.logic_id,
                        severity="info",
                        tracking_id=key[1],
                        metadata={"roi_id": key[0], "dwell_seconds": round(dwell, 2)},
                    )
                )
        return events
