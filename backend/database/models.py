"""SQLAlchemy ORM models for DeepStream Studio."""

from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.database.session import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _uuid() -> str:
    return str(uuid4())


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_uuid)
    username: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(256))
    role: Mapped[str] = mapped_column(String(32), default="viewer")  # admin | operator | viewer
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class CameraGroup(Base):
    __tablename__ = "camera_groups"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(128), unique=True)
    description: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    cameras: Mapped[list["Camera"]] = relationship(back_populates="group")


class Camera(Base):
    __tablename__ = "cameras"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(128))
    rtsp_url: Mapped[str] = mapped_column(String(512))
    encrypted_credentials: Mapped[str] = mapped_column(Text, default="")
    location: Mapped[str] = mapped_column(String(256), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    width: Mapped[int] = mapped_column(Integer, default=1280)
    height: Mapped[int] = mapped_column(Integer, default=720)
    expected_fps: Mapped[float] = mapped_column(Float, default=30.0)
    transport_protocol: Mapped[str] = mapped_column(String(16), default="tcp")
    reconnect_interval_sec: Mapped[int] = mapped_column(Integer, default=10)
    latency_ms: Mapped[int] = mapped_column(Integer, default=200)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    group_id: Mapped[str | None] = mapped_column(ForeignKey("camera_groups.id", ondelete="SET NULL"), nullable=True)
    assigned_pipeline_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    assigned_models_json: Mapped[list] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String(32), default="offline")
    current_fps: Mapped[float] = mapped_column(Float, default=0.0)
    last_frame_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    group: Mapped[CameraGroup | None] = relationship(back_populates="cameras")
    rois: Mapped[list["ROIConfig"]] = relationship(back_populates="camera", cascade="all, delete-orphan")
    logic_assignments: Mapped[list["CameraLogicAssignment"]] = relationship(
        back_populates="camera", cascade="all, delete-orphan"
    )


class ROIConfig(Base):
    __tablename__ = "roi_configs"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_uuid)
    camera_id: Mapped[str] = mapped_column(ForeignKey("cameras.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(128))
    roi_type: Mapped[str] = mapped_column(String(32))  # polygon | rectangle | restricted_zone | entry_exit_line | counting_line | parking_zone
    points_json: Mapped[list] = mapped_column(JSON, default=list)
    color: Mapped[str] = mapped_column(String(16), default="#76B900")
    assigned_logic_ids_json: Mapped[list] = mapped_column(JSON, default=list)
    direction_metadata_json: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    camera: Mapped[Camera] = relationship(back_populates="rois")


class AIModel(Base):
    __tablename__ = "ai_models"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(128), unique=True)
    model_type: Mapped[str] = mapped_column(String(32), default="detection")
    role: Mapped[str] = mapped_column(String(32), default="primary")
    framework: Mapped[str] = mapped_column(String(32), default="onnx")
    active_version: Mapped[str] = mapped_column(String(32), default="1.0.0")
    labels_json: Mapped[list] = mapped_column(JSON, default=list)
    config_json: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    versions: Mapped[list["ModelVersion"]] = relationship(back_populates="model", cascade="all, delete-orphan")


class ModelVersion(Base):
    __tablename__ = "model_versions"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_uuid)
    model_id: Mapped[str] = mapped_column(ForeignKey("ai_models.id", ondelete="CASCADE"), index=True)
    version: Mapped[str] = mapped_column(String(32))
    onnx_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    engine_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    config_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    labels_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    parser_lib_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    precision: Mapped[str] = mapped_column(String(16), default="fp16")
    validation_status: Mapped[str] = mapped_column(String(32), default="pending")
    engine_build_status: Mapped[str] = mapped_column(String(32), default="not_built")
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    model: Mapped[AIModel] = relationship(back_populates="versions")


class LogicModule(Base):
    __tablename__ = "logic_modules"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(128))
    description: Mapped[str] = mapped_column(Text, default="")
    execution_mode: Mapped[str] = mapped_column(String(16), default="metadata")  # metadata | probe
    attach_point: Mapped[str] = mapped_column(String(64), default="post_tracker")
    trust_level: Mapped[str] = mapped_column(String(16), default="trusted")
    approved: Mapped[bool] = mapped_column(Boolean, default=False)
    approved_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    active_version: Mapped[str] = mapped_column(String(32), default="1.0.0")
    is_builtin: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    versions: Mapped[list["LogicVersion"]] = relationship(back_populates="module", cascade="all, delete-orphan")


class LogicVersion(Base):
    __tablename__ = "logic_versions"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_uuid)
    logic_id: Mapped[str] = mapped_column(ForeignKey("logic_modules.id", ondelete="CASCADE"), index=True)
    version: Mapped[str] = mapped_column(String(32))
    plugin_dir: Mapped[str] = mapped_column(String(512))
    entrypoint_path: Mapped[str] = mapped_column(String(512))
    manifest_json: Mapped[dict] = mapped_column(JSON, default=dict)
    checksum_sha256: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    module: Mapped[LogicModule] = relationship(back_populates="versions")


class NativePlugin(Base):
    __tablename__ = "native_plugins"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(128))
    gst_element_name: Mapped[str] = mapped_column(String(128), unique=True)
    so_path: Mapped[str] = mapped_column(String(512))
    approved: Mapped[bool] = mapped_column(Boolean, default=False)
    approved_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    compatible_deepstream: Mapped[str] = mapped_column(String(32), default="8.0")
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class Pipeline(Base):
    __tablename__ = "pipelines"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(128))
    description: Mapped[str] = mapped_column(Text, default="")
    schema_version: Mapped[str] = mapped_column(String(16), default="1.0")
    config_json: Mapped[dict] = mapped_column(JSON, default=dict)
    is_template: Mapped[bool] = mapped_column(Boolean, default=False)
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)


class PipelineDeployment(Base):
    __tablename__ = "pipeline_deployments"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_uuid)
    pipeline_id: Mapped[str] = mapped_column(ForeignKey("pipelines.id", ondelete="CASCADE"), index=True)
    pipeline_version: Mapped[int] = mapped_column(Integer, default=1)
    config_snapshot_json: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(32), default="pending")
    runtime_mode: Mapped[str] = mapped_column(String(16), default="simulation")
    worker_pid: Mapped[int | None] = mapped_column(Integer, nullable=True)
    control_port: Mapped[int | None] = mapped_column(Integer, nullable=True)
    restart_count: Mapped[int] = mapped_column(Integer, default=0)
    restart_policy: Mapped[str] = mapped_column(String(32), default="on-failure")
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    metrics_json: Mapped[dict] = mapped_column(JSON, default=dict)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    stopped_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class CameraLogicAssignment(Base):
    __tablename__ = "camera_logic_assignments"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_uuid)
    camera_id: Mapped[str] = mapped_column(ForeignKey("cameras.id", ondelete="CASCADE"), index=True)
    logic_id: Mapped[str] = mapped_column(ForeignKey("logic_modules.id", ondelete="CASCADE"), index=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    parameters_json: Mapped[dict] = mapped_column(JSON, default=dict)
    priority: Mapped[int] = mapped_column(Integer, default=100)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)

    camera: Mapped[Camera] = relationship(back_populates="logic_assignments")


class Event(Base):
    __tablename__ = "events"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_uuid)
    event_type: Mapped[str] = mapped_column(String(64), index=True)
    camera_id: Mapped[str] = mapped_column(String(64), index=True)
    pipeline_id: Mapped[str] = mapped_column(String(64), index=True)
    logic_id: Mapped[str] = mapped_column(String(64), index=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, index=True)
    severity: Mapped[str] = mapped_column(String(16), default="info")
    tracking_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict)
    snapshot_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    acknowledged: Mapped[bool] = mapped_column(Boolean, default=False)
    acknowledged_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class EventDestination(Base):
    __tablename__ = "event_destinations"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(128))
    dest_type: Mapped[str] = mapped_column(String(32))  # webhook | mqtt | kafka
    config_json: Mapped[dict] = mapped_column(JSON, default=dict)
    encrypted_secrets: Mapped[str] = mapped_column(Text, default="")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_uuid)
    user_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    username: Mapped[str] = mapped_column(String(64), default="system")
    action: Mapped[str] = mapped_column(String(64))
    resource_type: Mapped[str] = mapped_column(String(64))
    resource_id: Mapped[str] = mapped_column(String(64), default="")
    details_json: Mapped[dict] = mapped_column(JSON, default=dict)
    ip_address: Mapped[str] = mapped_column(String(64), default="")
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, index=True)


class SystemSetting(Base):
    __tablename__ = "system_settings"

    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    value_json: Mapped[dict] = mapped_column(JSON, default=dict)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)
