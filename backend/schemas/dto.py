"""Pydantic request and response DTOs for FastAPI routers."""

from __future__ import annotations

from typing import Any, Literal, Optional
from pydantic import BaseModel, Field


class LoginRequest(BaseModel):
    username: str
    password: str


class UserCreateRequest(BaseModel):
    username: str = Field(..., min_length=2, max_length=64)
    password: str = Field(..., min_length=6, max_length=128)
    role: Literal["admin", "operator", "viewer"] = "operator"


class CameraGroupCreate(BaseModel):
    name: str
    description: str = ""


class CameraCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=128)
    rtsp_url: str = Field(..., min_length=5, max_length=512)
    username: Optional[str] = None
    password: Optional[str] = None
    location: str = ""
    description: str = ""
    width: int = 1280
    height: int = 720
    expected_fps: float = 30.0
    transport_protocol: Literal["tcp", "udp"] = "tcp"
    reconnect_interval_sec: int = 10
    latency_ms: int = 200
    enabled: bool = True
    group_id: Optional[str] = None
    assigned_models: list[str] = Field(default_factory=list)


class CameraUpdate(BaseModel):
    name: Optional[str] = None
    rtsp_url: Optional[str] = None
    username: Optional[str] = None
    password: Optional[str] = None
    location: Optional[str] = None
    description: Optional[str] = None
    width: Optional[int] = None
    height: Optional[int] = None
    expected_fps: Optional[float] = None
    transport_protocol: Optional[Literal["tcp", "udp"]] = None
    reconnect_interval_sec: Optional[int] = None
    latency_ms: Optional[int] = None
    enabled: Optional[bool] = None
    group_id: Optional[str] = None
    assigned_models: Optional[list[str]] = None


class ROIItem(BaseModel):
    id: Optional[str] = None
    name: str
    roi_type: Literal[
        "polygon",
        "rectangle",
        "restricted_zone",
        "entry_exit_line",
        "counting_line",
        "parking_zone",
    ]
    points: list[list[float]]  # normalized [[x, y], ...]
    color: str = "#76B900"
    assigned_logic_ids: list[str] = Field(default_factory=list)
    direction_metadata: dict[str, Any] = Field(default_factory=dict)


class ROIUpdateRequest(BaseModel):
    rois: list[ROIItem]


class LogicAssignmentItem(BaseModel):
    logic_id: str
    enabled: bool = True
    parameters: dict[str, Any] = Field(default_factory=dict)
    priority: int = 100


class LogicAssignmentUpdate(BaseModel):
    assignments: list[LogicAssignmentItem]


class PipelineUpsertRequest(BaseModel):
    pipeline_id: Optional[str] = None
    name: str
    description: str = ""
    is_template: bool = False
    config: dict[str, Any]


class DestinationCreateRequest(BaseModel):
    name: str
    dest_type: Literal["webhook", "mqtt", "kafka"]
    config: dict[str, Any]
    secrets: dict[str, Any] = Field(default_factory=dict)
    enabled: bool = True
