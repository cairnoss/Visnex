"""Worker process IPC payloads and deployment runtime configuration."""

from __future__ import annotations

from typing import Any, Literal, Optional
from pydantic import BaseModel, Field


class WorkerLogicSpec(BaseModel):
    logic_id: str
    plugin_dir: str
    execution_mode: Literal["metadata", "probe"] = "metadata"
    attach_point: str = "post_tracker"
    approved: bool = True
    trust_level: str = "trusted"
    enabled: bool = True
    parameters: dict[str, Any] = Field(default_factory=dict)


class WorkerCameraSpec(BaseModel):
    camera_id: str
    name: str
    resolved_rtsp_url: str = ""
    width: int = 1280
    height: int = 720
    expected_fps: float = 15.0
    reconnect_interval_sec: int = 10
    latency_ms: int = 200
    rois: list[dict[str, Any]] = Field(default_factory=list)
    lines: list[dict[str, Any]] = Field(default_factory=list)
    logic_modules: list[WorkerLogicSpec] = Field(default_factory=list)


class WorkerStartConfig(BaseModel):
    deployment_id: str
    pipeline_id: str
    pipeline_name: str
    runtime_mode: Literal["deepstream", "simulation"] = "simulation"
    backend_ingest_url: Optional[str] = None
    internal_token: Optional[str] = None
    snapshot_dir: Optional[str] = None
    pipeline_config: dict[str, Any]
    cameras: list[WorkerCameraSpec] = Field(default_factory=list)
    model_registry: dict[str, dict[str, Any]] = Field(default_factory=dict)
    destinations: list[dict[str, Any]] = Field(default_factory=list)
