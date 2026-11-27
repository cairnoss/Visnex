"""Custom Rule-Based Event Generation analytics module (Mode A)."""

from __future__ import annotations

import time

from plugin_sdk import (
    AnalyticsEvent,
    FrameMetadata,
    Logic,
    ObjectMetadata,
    OverlayInstruction,
)


class LogicModule(Logic):
    """Emits configurable custom events when matching class count & confidence rules trigger."""

    def on_start(self) -> None:
        self._last_emit: float = 0.0

    def process(
        self, frame: FrameMetadata, objects: list[ObjectMetadata]
    ) -> list[AnalyticsEvent]:
        target_label = str(self.config.get("match_class", "person")).lower()
        min_conf = float(self.config.get("min_confidence", 0.5))
        min_count = int(self.config.get("min_count", 1))
        cooldown = float(self.config.get("cooldown_seconds", 5.0))
        event_type = str(self.config.get("event_type", "custom_rule_matched"))
        severity = str(self.config.get("severity", "info"))
        badge_color = str(self.config.get("badge_color", "#76B900"))

        matches = [
            o for o in objects if o.label.lower() == target_label and o.confidence >= min_conf
        ]
        if len(matches) < min_count:
            return []

        self.context.emit_overlay(
            OverlayInstruction(
                kind="text",
                color=badge_color,
                text=f"{event_type}: {len(matches)}x {target_label}",
                position=(0.02, 0.29),
            )
        )

        now = time.monotonic()
        if (now - self._last_emit) < cooldown:
            return []
        self._last_emit = now

        return [
            AnalyticsEvent(
                event_type=event_type,
                camera_id=frame.camera_id,
                pipeline_id=frame.pipeline_id,
                logic_id=self.context.logic_id,
                severity=severity,  # type: ignore[arg-type]
                tracking_id=matches[0].tracking_id,
                metadata={
                    "match_class": target_label,
                    "matched_count": len(matches),
                    "tag": self.config.get("custom_tag", ""),
                },
            )
        ]
