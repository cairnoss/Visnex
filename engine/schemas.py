"""Pipeline configuration schemas (v1.0) for DeepStream Studio."""

from __future__ import annotations

from enum import Enum
from typing import Any, Literal, Optional
from pydantic import BaseModel, Field


class NodeCategory(str, Enum):
    INPUT = "input"
    PROCESSING = "processing"
    OUTPUT = "output"


class NodeType(str, Enum):
    # Input nodes
    RTSP_CAMERA = "rtsp_camera"
    VIDEO_FILE = "video_file"
    USB_CAMERA = "usb_camera"
    CAMERA_GROUP = "camera_group"

    # Processing nodes
    DECODER = "decoder"
    STREAMMUX = "streammux"
    OBJECT_DETECTOR = "object_detector"
    CLASSIFIER = "classifier"
    SEGMENTATION = "segmentation"
    TRACKER = "tracker"
    VIDEO_CONVERTER = "video_converter"
    ANALYTICS = "analytics"
    CUSTOM_LOGIC = "custom_logic"
    CUSTOM_PROBE = "custom_probe"
    NATIVE_PLUGIN = "native_plugin"
    QUEUE = "queue"
    TEE = "tee"
    STREAMDEMUX = "streamdemux"

    # Output nodes
    LIVE_PREVIEW = "live_preview"
    RTSP_OUTPUT = "rtsp_output"
    VIDEO_RECORDING = "video_recording"
    MQTT = "mqtt"
    KAFKA = "kafka"
    WEBHOOK = "webhook"
    DATABASE = "database"
    REST_ENDPOINT = "rest_endpoint"


class AttachmentPoint(str, Enum):
    POST_DECODER = "post_decoder"
    POST_STREAMMUX = "post_streammux"
    PRE_INFERENCE = "pre_inference"
    POST_INFERENCE = "post_inference"
    POST_TRACKER = "post_tracker"
    POST_SECONDARY_INFERENCE = "post_secondary_inference"
    PRE_OSD = "pre_osd"
    POST_OSD = "post_osd"
    PRE_SINK = "pre_sink"


INPUT_NODE_TYPES = {
    NodeType.RTSP_CAMERA,
    NodeType.VIDEO_FILE,
    NodeType.USB_CAMERA,
    NodeType.CAMERA_GROUP,
}

OUTPUT_NODE_TYPES = {
    NodeType.LIVE_PREVIEW,
    NodeType.RTSP_OUTPUT,
    NodeType.VIDEO_RECORDING,
    NodeType.MQTT,
    NodeType.KAFKA,
    NodeType.WEBHOOK,
    NodeType.DATABASE,
    NodeType.REST_ENDPOINT,
}

PROCESSING_NODE_TYPES = set(NodeType) - INPUT_NODE_TYPES - OUTPUT_NODE_TYPES


class PipelineNode(BaseModel):
    id: str = Field(..., min_length=1, max_length=64)
    type: NodeType
    label: str = ""
    position: dict[str, float] = Field(default_factory=lambda: {"x": 0.0, "y": 0.0})
    config: dict[str, Any] = Field(default_factory=dict)


class PipelineEdge(BaseModel):
    id: str = Field(..., min_length=1, max_length=64)
    source: str
    source_port: str = "default_out"
    target: str
    target_port: str = "default_in"


class PipelineSettings(BaseModel):
    gpu_id: int = Field(default=0, ge=0)
    batch_size: int = Field(default=1, ge=1, le=64)
    batched_push_timeout_us: int = Field(default=40000, ge=1000)
    mux_width: int = Field(default=1280, ge=160, le=7680)
    mux_height: int = Field(default=720, ge=120, le=4320)
    live_source: bool = True
    restart_policy: Literal["on-failure", "always", "never"] = "on-failure"
    max_restarts: int = Field(default=5, ge=0, le=100)
    backpressure_policy: Literal["drop_oldest", "drop_newest", "block_timeout"] = "drop_oldest"
    max_queue_size: int = Field(default=32, ge=1, le=1024)
    enable_osd: bool = True
    tiler_rows: Optional[int] = None
    tiler_columns: Optional[int] = None


class PipelineConfig(BaseModel):
    schema_version: Literal["1.0"] = "1.0"
    pipeline_id: str = Field(..., min_length=1, max_length=64)
    name: str = Field(..., min_length=1, max_length=128)
    description: str = ""
    settings: PipelineSettings = Field(default_factory=PipelineSettings)
    nodes: list[PipelineNode] = Field(default_factory=list)
    edges: list[PipelineEdge] = Field(default_factory=list)
