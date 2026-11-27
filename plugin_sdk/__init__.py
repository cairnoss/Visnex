"""DeepStream Studio Plugin SDK."""

from plugin_sdk.base import Logic, RawProbe
from plugin_sdk.geometry import (
    line_crossing_direction,
    point_in_polygon,
    rect_to_polygon,
    segments_intersect,
)
from plugin_sdk.manifest import (
    ParameterDefinition,
    ParameterOption,
    ParameterType,
    PluginManifest,
    PluginRequirements,
    validate_config_against_manifest,
)
from plugin_sdk.models import (
    AnalyticsEvent,
    BoundingBox,
    ClassifierResult,
    FrameMetadata,
    LogicContext,
    ObjectMetadata,
    OverlayInstruction,
    ROIRegion,
    VirtualLine,
)

__all__ = [
    "AnalyticsEvent",
    "BoundingBox",
    "ClassifierResult",
    "FrameMetadata",
    "Logic",
    "LogicContext",
    "ObjectMetadata",
    "OverlayInstruction",
    "ParameterDefinition",
    "ParameterOption",
    "ParameterType",
    "PluginManifest",
    "PluginRequirements",
    "ROIRegion",
    "RawProbe",
    "VirtualLine",
    "line_crossing_direction",
    "point_in_polygon",
    "rect_to_polygon",
    "segments_intersect",
    "validate_config_against_manifest",
]
