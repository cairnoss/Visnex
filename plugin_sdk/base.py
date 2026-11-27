"""Base classes for Mode A (Logic) and Mode B (RawProbe) custom analytics plugins."""

from __future__ import annotations

from abc import ABC
from typing import Any

from plugin_sdk.models import AnalyticsEvent, FrameMetadata, LogicContext, ObjectMetadata


class Logic(ABC):
    """Mode A high-level analytics module interface.

    Authors subclass ``Logic`` (or define a class named ``Logic``) without
    needing any knowledge of GStreamer or DeepStream internals.
    """

    def __init__(self, config: dict[str, Any], context: LogicContext) -> None:
        self.config = dict(config)
        self.context = context

    def on_start(self) -> None:
        """Called once when the pipeline worker initializes this module."""

    def process(
        self, frame: FrameMetadata, objects: list[ObjectMetadata]
    ) -> list[AnalyticsEvent]:
        """Process one frame's normalized metadata and return emitted events."""
        return []

    def on_config_update(self, config: dict[str, Any]) -> None:
        """Called when parameters are hot-reloaded from the UI/API."""
        self.config = dict(config)

    def on_stop(self) -> None:
        """Called when the pipeline worker stops or detaches this module."""


class RawProbe(ABC):
    """Mode B native DeepStream pad probe interface (administrator-approved only)."""

    def __init__(self, config: dict[str, Any], context: Any) -> None:
        self.config = dict(config)
        self.context = context

    def on_attach(self, pad: Any, context: Any) -> None:
        """Called immediately before attaching the GStreamer pad probe."""

    def probe_callback(self, pad: Any, info: Any, user_data: Any) -> Any:
        """Pad probe callback executed on the GStreamer streaming thread."""
        return "ok"

    def on_detach(self) -> None:
        """Called when the probe is detached during pipeline teardown."""
