"""Shared FastAPI request state dependencies and audit log helper."""

from __future__ import annotations

from typing import Any
from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

from backend.authentication.secrets import CredentialVault
from backend.config import Settings
from backend.database.models import AuditLog, User
from backend.services.engine_builder import TensorRTBuildManager
from backend.services.log_hub import LogHub
from backend.services.monitoring import TelemetryCollector
from backend.services.orchestrator import PipelineOrchestrator


def get_app_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_vault(request: Request) -> CredentialVault:
    return request.app.state.vault


def get_log_hub(request: Request) -> LogHub:
    return request.app.state.log_hub


def get_telemetry(request: Request) -> TelemetryCollector:
    return request.app.state.telemetry


def get_orchestrator(request: Request) -> PipelineOrchestrator:
    return request.app.state.orchestrator


def get_engine_builder(request: Request) -> TensorRTBuildManager:
    return request.app.state.engine_builder


async def record_audit(
    db: AsyncSession,
    *,
    user: User | None,
    action: str,
    resource_type: str,
    resource_id: str = "",
    details: dict[str, Any] | None = None,
    ip_address: str = "",
) -> None:
    db.add(
        AuditLog(
            user_id=user.id if user else None,
            username=user.username if user else "system",
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            details_json=details or {},
            ip_address=ip_address,
        )
    )
