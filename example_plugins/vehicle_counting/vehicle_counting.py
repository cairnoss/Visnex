"""Vehicle Counting analytics module (Mode A)."""

from __future__ import annotations

from plugin_sdk import (
    AnalyticsEvent,
    FrameMetadata,
    Logic,
    ObjectMetadata,
    OverlayInstruction,
    line_crossing_direction,
    point_in_polygon,
)


class LogicModule(Logic):
    """Counts vehicle classes crossing a virtual line or entering a zone."""

    def on_start(self) -> None:
        self._seen_ids: set[int] = set()
        self._prev_pos: dict[int, tuple[float, float]] = {}
        self.counts_by_class: dict[str, int] = {}

    def process(
        self, frame: FrameMetadata, objects: list[ObjectMetadata]
    ) -> list[AnalyticsEvent]:
        vehicle_classes = {c.lower() for c in self.config.get("vehicle_classes", ["car", "truck", "bus", "motorcycle"])}
        min_conf = float(self.config.get("min_confidence", 0.4))
        line_id = str(self.config.get("line_id") or "")
        roi_id = str(self.config.get("roi_id") or "")

        line = self.context.get_line(line_id) if line_id else None
        roi = self.context.get_roi(roi_id) if roi_id else None
        events: list[AnalyticsEvent] = []

        for obj in objects:
            lbl = obj.label.lower()
            if lbl not in vehicle_classes or obj.confidence < min_conf:
                continue

            counted = False
            if line is not None and obj.tracking_id is not None:
                curr = obj.bbox.center
                prev = self._prev_pos.get(obj.tracking_id)
                self._prev_pos[obj.tracking_id] = curr
                if prev is not None and line_crossing_direction(prev, curr, line.start, line.end) is not None:
                    counted = True
            elif obj.tracking_id is not None and obj.tracking_id not in self._seen_ids:
                if roi is None or point_in_polygon(obj.bbox.bottom_center, roi.points):
                    self._seen_ids.add(obj.tracking_id)
                    counted = True

            if counted:
                self.counts_by_class[lbl] = self.counts_by_class.get(lbl, 0) + 1
                events.append(
                    AnalyticsEvent(
                        event_type="vehicle_counted",
                        camera_id=frame.camera_id,
                        pipeline_id=frame.pipeline_id,
                        logic_id=self.context.logic_id,
                        severity="info",
                        tracking_id=obj.tracking_id,
                        metadata={
                            "vehicle_class": lbl,
                            "total_vehicles": sum(self.counts_by_class.values()),
                            "counts_by_class": dict(self.counts_by_class),
                        },
                    )
                )

        self.context.emit_overlay(
            OverlayInstruction(
                kind="text",
                color="#38BDF8",
                text=f"Vehicles: {sum(self.counts_by_class.values())}",
                position=(0.02, 0.24),
            )
        )
        return events
