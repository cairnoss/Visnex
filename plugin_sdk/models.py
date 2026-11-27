"""Normalized data models for the DeepStream Studio Plugin SDK."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Literal, Optional
from uuid import uuid4


@dataclass(slots=True)
class BoundingBox:
    """Object bounding box with both pixel and normalized [0..1] coordinates."""

    left: float
    top: float
    width: float
    height: float
    norm_left: float = 0.0
    norm_top: float = 0.0
    norm_width: float = 0.0
    norm_height: float = 0.0

    @property
    def right(self) -> float:
        return self.left + self.width

    @property
    def bottom(self) -> float:
        return self.top + self.height

    @property
    def center(self) -> tuple[float, float]:
        """Normalized center (x, y) in [0..1]."""
        return (
            self.norm_left + self.norm_width * 0.5,
            self.norm_top + self.norm_height * 0.5,
        )

    @property
    def bottom_center(self) -> tuple[float, float]:
        """Normalized bottom-center (x, y) in [0..1], useful for footpoint ROI checks."""
        return (
            self.norm_left + self.norm_width * 0.5,
            self.norm_top + self.norm_height,
        )

    @property
    def pixel_center(self) -> tuple[float, float]:
        return (self.left + self.width * 0.5, self.top + self.height * 0.5)

    @classmethod
    def from_pixels(
        cls,
        left: float,
        top: float,
        width: float,
        height: float,
        frame_width: int,
        frame_height: int,
    ) -> "BoundingBox":
        fw = max(1, frame_width)
        fh = max(1, frame_height)
        return cls(
            left=float(left),
            top=float(top),
            width=float(width),
            height=float(height),
            norm_left=max(0.0, min(1.0, float(left) / fw)),
            norm_top=max(0.0, min(1.0, float(top) / fh)),
            norm_width=max(0.0, min(1.0, float(width) / fw)),
            norm_height=max(0.0, min(1.0, float(height) / fh)),
        )


@dataclass(slots=True)
class ClassifierResult:
    """Secondary classifier output attached to a detected object."""

    component_id: int
    class_id: int
    label: str
    confidence: float
    attribute_name: str = ""


@dataclass(slots=True)
class ObjectMetadata:
    """Detached, Python-native representation of an NvDsObjectMeta entry."""

    class_id: int
    label: str
    confidence: float
    tracking_id: Optional[int]
    bbox: BoundingBox
    classifiers: list[ClassifierResult] = field(default_factory=list)
    roi_ids: list[str] = field(default_factory=list)
    mask_polygon: Optional[list[tuple[float, float]]] = None


@dataclass(slots=True)
class FrameMetadata:
    """Detached, Python-native representation of an NvDsFrameMeta entry."""

    camera_id: str
    source_id: int
    pipeline_id: str
    frame_number: int
    timestamp: datetime
    pts_ns: int
    width: int
    height: int
    fps: float = 0.0
    runtime_mode: Literal["deepstream", "simulation"] = "deepstream"


@dataclass(slots=True)
class ROIRegion:
    """Normalized polygon/zone ROI configured on a camera."""

    id: str
    name: str
    roi_type: str  # polygon, rectangle, restricted_zone, parking_zone
    points: list[tuple[float, float]]  # normalized [0..1]
    color: str = "#76B900"
    assigned_logic_ids: list[str] = field(default_factory=list)


@dataclass(slots=True)
class VirtualLine:
    """Normalized directional virtual line configured on a camera."""

    id: str
    name: str
    start: tuple[float, float]
    end: tuple[float, float]
    direction_label_pos: str = "in"
    direction_label_neg: str = "out"
    color: str = "#F59E0B"
    assigned_logic_ids: list[str] = field(default_factory=list)


@dataclass(slots=True)
class OverlayInstruction:
    """Visual overlay instruction rendered on OSD (DeepStream) or live stream."""

    kind: Literal["rect", "text", "line", "polygon"]
    color: str = "#76B900"
    thickness: int = 2
    text: str = ""
    # Normalized coordinates [0..1]
    points: list[tuple[float, float]] = field(default_factory=list)
    rect: Optional[tuple[float, float, float, float]] = None  # x, y, w, h normalized
    position: Optional[tuple[float, float]] = None  # x, y for text


@dataclass(slots=True)
class AnalyticsEvent:
    """Standardized analytics event emitted by logic modules."""

    event_type: str
    camera_id: str
    pipeline_id: str
    logic_id: str
    severity: Literal["info", "warning", "critical"] = "info"
    tracking_id: Optional[int] = None
    metadata: dict[str, Any] = field(default_factory=dict)
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    event_id: str = field(default_factory=lambda: str(uuid4()))
    snapshot_url: Optional[str] = None
    dedup_key: Optional[str] = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "event_id": self.event_id,
            "event_type": self.event_type,
            "camera_id": self.camera_id,
            "pipeline_id": self.pipeline_id,
            "logic_id": self.logic_id,
            "timestamp": self.timestamp.isoformat(),
            "severity": self.severity,
            "tracking_id": self.tracking_id,
            "metadata": self.metadata,
            "snapshot_url": self.snapshot_url,
        }


class LogicContext:
    """Execution context supplied to each per-camera logic module instance."""

    def __init__(
        self,
        camera_id: str,
        pipeline_id: str,
        logic_id: str,
        rois: Optional[list[ROIRegion]] = None,
        lines: Optional[list[VirtualLine]] = None,
        frame_image_provider: Optional[Callable[[], Any]] = None,
        logger: Optional[Any] = None,
    ) -> None:
        self.camera_id = camera_id
        self.pipeline_id = pipeline_id
        self.logic_id = logic_id
        self.rois: list[ROIRegion] = rois or []
        self.lines: list[VirtualLine] = lines or []
        self.state: dict[str, Any] = {}
        self._frame_image_provider = frame_image_provider
        self._overlays: list[OverlayInstruction] = []
        self.logger = logger

    def get_frame_image(self) -> Any:
        """Explicit opt-in image access (RGB PIL Image or numpy array when available)."""
        if self._frame_image_provider is None:
            return None
        return self._frame_image_provider()

    def emit_overlay(self, instruction: OverlayInstruction) -> None:
        """Queue an overlay instruction for the current frame."""
        self._overlays.append(instruction)

    def drain_overlays(self) -> list[OverlayInstruction]:
        items = list(self._overlays)
        self._overlays.clear()
        return items

    def get_roi(self, roi_id_or_name: str) -> Optional[ROIRegion]:
        for roi in self.rois:
            if roi.id == roi_id_or_name or roi.name == roi_id_or_name:
                return roi
        return None

    def get_line(self, line_id_or_name: str) -> Optional[VirtualLine]:
        for line in self.lines:
            if line.id == line_id_or_name or line.name == line_id_or_name:
                return line
        return None
