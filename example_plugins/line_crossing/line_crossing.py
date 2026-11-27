"""Directional Line Crossing analytics module (Mode A)."""

from __future__ import annotations

from plugin_sdk import (
    AnalyticsEvent,
    FrameMetadata,
    Logic,
    ObjectMetadata,
    OverlayInstruction,
    line_crossing_direction,
)


class LogicModule(Logic):
    """Detects directional crossing over configured virtual lines using tracked centroids."""

    def on_start(self) -> None:
        self._prev_positions: dict[int, tuple[float, float]] = {}
        self.counts: dict[str, dict[str, int]] = {}

    def process(
        self, frame: FrameMetadata, objects: list[ObjectMetadata]
    ) -> list[AnalyticsEvent]:
        target_classes = {c.lower() for c in self.config.get("target_classes", ["person"])}
        line_id = str(self.config.get("line_id") or "")
        lines = (
            [ln for ln in self.context.lines if ln.id == line_id or ln.name == line_id]
            if line_id
            else list(self.context.lines)
        )
        if not lines:
            return []

        events: list[AnalyticsEvent] = []
        for obj in objects:
            if obj.tracking_id is None or obj.label.lower() not in target_classes:
                continue
            curr = obj.bbox.center
            prev = self._prev_positions.get(obj.tracking_id)
            self._prev_positions[obj.tracking_id] = curr
            if prev is None:
                continue

            for ln in lines:
                direction = line_crossing_direction(prev, curr, ln.start, ln.end)
                if direction is None:
                    continue
                dir_label = ln.direction_label_pos if direction > 0 else ln.direction_label_neg
                bucket = self.counts.setdefault(ln.id, {"in": 0, "out": 0})
                if direction > 0:
                    bucket["in"] += 1
                else:
                    bucket["out"] += 1

                events.append(
                    AnalyticsEvent(
                        event_type="line_crossed",
                        camera_id=frame.camera_id,
                        pipeline_id=frame.pipeline_id,
                        logic_id=self.context.logic_id,
                        severity="info",
                        tracking_id=obj.tracking_id,
                        metadata={
                            "line_id": ln.id,
                            "line_name": ln.name,
                            "direction": dir_label,
                            "object_label": obj.label,
                            "in_count": bucket["in"],
                            "out_count": bucket["out"],
                        },
                    )
                )

        if lines:
            first_bucket = self.counts.get(lines[0].id, {"in": 0, "out": 0})
            self.context.emit_overlay(
                OverlayInstruction(
                    kind="text",
                    color="#F59E0B",
                    text=f"Line IN: {first_bucket['in']} | OUT: {first_bucket['out']}",
                    position=(0.02, 0.19),
                )
            )
        return events
