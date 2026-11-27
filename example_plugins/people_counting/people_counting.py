"""People Counting analytics module (Mode A)."""

from __future__ import annotations

from typing import Any

from plugin_sdk import (
    AnalyticsEvent,
    FrameMetadata,
    Logic,
    ObjectMetadata,
    OverlayInstruction,
    point_in_polygon,
)


class LogicModule(Logic):
    """Counts active people in frame/ROI and tracks unique cumulative person IDs."""

    def on_start(self) -> None:
        self.seen_ids: set[int] = set()
        self.last_count: int = -1

    def process(
        self, frame: FrameMetadata, objects: list[ObjectMetadata]
    ) -> list[AnalyticsEvent]:
        min_conf = float(self.config.get("min_confidence", 0.4))
        target_label = str(self.config.get("person_label", "person")).lower()
        roi_id = self.config.get("roi_id") or ""
        emit_interval_frames = int(self.config.get("emit_interval_frames", 15))
        roi = self.context.get_roi(roi_id) if roi_id else None

        active_count = 0
        for obj in objects:
            if obj.confidence < min_conf:
                continue
            if obj.label.lower() != target_label:
                continue
            if roi is not None and not point_in_polygon(obj.bbox.bottom_center, roi.points):
                continue
            active_count += 1
            if obj.tracking_id is not None:
                self.seen_ids.add(obj.tracking_id)

        self.context.emit_overlay(
            OverlayInstruction(
                kind="text",
                color="#76B900",
                text=f"People: {active_count} | Unique: {len(self.seen_ids)}",
                position=(0.02, 0.09),
            )
        )

        events: list[AnalyticsEvent] = []
        if active_count != self.last_count or (
            emit_interval_frames > 0 and frame.frame_number % emit_interval_frames == 0
        ):
            self.last_count = active_count
            events.append(
                AnalyticsEvent(
                    event_type="people_count_update",
                    camera_id=frame.camera_id,
                    pipeline_id=frame.pipeline_id,
                    logic_id=self.context.logic_id,
                    severity="info",
                    metadata={
                        "active_count": active_count,
                        "unique_total": len(self.seen_ids),
                        "roi_id": roi.id if roi else None,
                        "_cooldown_sec": float(self.config.get("event_cooldown", 1.0)),
                    },
                )
            )
        return events
