"""Asynchronous background manager for TensorRT engine compilation jobs."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from pathlib import Path
import time
from typing import Any, Optional

from sqlalchemy import select

from backend.database.models import AuditLog, ModelVersion
from backend.database.session import get_session_factory
from backend.services.log_hub import LogHub
from engine.inference.tensorrt_builder import (
    build_tensorrt_engine_async,
    find_trtexec,
    update_nvinfer_engine_path,
)


class TensorRTBuildManager:
    """Runs trtexec builds asynchronously in the background without blocking FastAPI."""

    def __init__(self, log_hub: LogHub) -> None:
        self._log_hub = log_hub
        self._gpu_lock = asyncio.Lock()
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._jobs: dict[str, dict[str, Any]] = {}

    def get_job(self, model_id: str) -> Optional[dict[str, Any]]:
        """Return live status snapshot for an active build job, if any."""
        job = self._jobs.get(model_id)
        if not job:
            return None
        return {
            "status": job["status"],
            "version": job["version"],
            "started_at": job["started_at"],
            "elapsed_seconds": round(time.monotonic() - job["started_monotonic"], 1),
            "last_log": job.get("last_log", ""),
        }

    async def _persist_version_update(
        self,
        *,
        model_id: str,
        version: str,
        build_status: Optional[str] = None,
        engine_path: Optional[str] = None,
        message: Optional[str] = None,
        built_at: Optional[str] = None,
        preserve_existing_on_cancel: bool = False,
        audit_user_id: Optional[str] = None,
        audit_username: Optional[str] = None,
        audit_details: Optional[dict[str, Any]] = None,
    ) -> str:
        """Persist build status and metadata safely on a fresh DB session."""
        final_status = build_status or "unknown"
        async with get_session_factory()() as db:
            mv = (
                await db.execute(
                    select(ModelVersion).where(
                        ModelVersion.model_id == model_id,
                        ModelVersion.version == version,
                    )
                )
            ).scalar_one_or_none()
            if mv is not None:
                if preserve_existing_on_cancel and mv.engine_path and Path(mv.engine_path).exists():
                    final_status = "ready"
                    message = "Build cancelled; existing TensorRT engine preserved."
                if build_status is not None:
                    mv.engine_build_status = final_status
                if engine_path:
                    mv.engine_path = engine_path

                meta = dict(mv.metadata_json or {})
                if message is not None:
                    meta["engine_build_message"] = message
                if built_at is not None:
                    meta["engine_built_at"] = built_at
                mv.metadata_json = meta

            if audit_details is not None:
                db.add(
                    AuditLog(
                        user_id=audit_user_id,
                        username=audit_username or "system",
                        action="build_trt_engine",
                        resource_type="ai_model",
                        resource_id=model_id,
                        details_json=audit_details,
                    )
                )
            await db.commit()
        return final_status

    async def start_build(
        self,
        *,
        model_id: str,
        version: str,
        onnx_path: Path,
        engine_output_path: Path,
        precision: str,
        config_path: Optional[Path] = None,
        workspace_mb: int = 1024,
        user_id: Optional[str] = None,
        username: str = "system",
    ) -> dict[str, Any]:
        """Queue or start an async background trtexec compilation job."""
        existing_task = self._tasks.get(model_id)
        if existing_task and not existing_task.done():
            return {
                "status": "building",
                "already_running": True,
                "message": "TensorRT engine build is already in progress for this model.",
                "engine_path": None,
            }

        if find_trtexec() is None:
            msg = "trtexec binary not found on this host. Run inside the DeepStream GPU container to compile TensorRT engines."
            await self._persist_version_update(
                model_id=model_id,
                version=version,
                build_status="unavailable",
                message=msg,
                audit_user_id=user_id,
                audit_username=username,
                audit_details={"status": "unavailable", "message": msg, "engine_path": None},
            )
            return {
                "status": "unavailable",
                "already_running": False,
                "message": msg,
                "engine_path": None,
            }

        queued = self._gpu_lock.locked()
        initial_db_status = "queued" if queued else "building"
        start_msg = (
            "Queued behind active TensorRT engine build..."
            if queued
            else "TensorRT engine build started in background..."
        )

        self._jobs[model_id] = {
            "status": initial_db_status,
            "version": version,
            "started_at": datetime.now(timezone.utc).isoformat(),
            "started_monotonic": time.monotonic(),
            "last_log": start_msg,
        }
        await self._persist_version_update(
            model_id=model_id,
            version=version,
            build_status=initial_db_status,
            message=start_msg,
        )

        task = asyncio.create_task(
            self._run_build(
                model_id=model_id,
                version=version,
                onnx_path=onnx_path,
                engine_output_path=engine_output_path,
                precision=precision,
                config_path=config_path,
                workspace_mb=workspace_mb,
                user_id=user_id,
                username=username,
            ),
            name=f"trt-build-{model_id}",
        )
        self._tasks[model_id] = task
        return {
            "status": "building",
            "already_running": False,
            "message": "TensorRT engine build started in background. You can continue using the app while it compiles.",
            "engine_path": None,
        }

    async def _run_build(
        self,
        *,
        model_id: str,
        version: str,
        onnx_path: Path,
        engine_output_path: Path,
        precision: str,
        config_path: Optional[Path],
        workspace_mb: int,
        user_id: Optional[str],
        username: str,
    ) -> None:
        try:
            async with self._gpu_lock:
                job = self._jobs.get(model_id)
                if job is not None:
                    job["status"] = "building"
                    job["last_log"] = f"Compiling {onnx_path.name} ({precision}) with trtexec..."

                await self._persist_version_update(
                    model_id=model_id,
                    version=version,
                    build_status="building",
                    message=f"Compiling {onnx_path.name} ({precision}) with trtexec...",
                )
                self._log_hub.emit(
                    "INFO",
                    f"Started background TensorRT build for model '{model_id}' v{version} ({precision})",
                    source="tensorrt",
                )

                def _on_log(line: str) -> None:
                    cur = self._jobs.get(model_id)
                    if cur is not None:
                        cur["last_log"] = line[:240]
                    low = line.lower()
                    if any(k in low for k in ("error", "warning", "building engine", "serialized", "passed")):
                        lvl = "ERROR" if "error" in low else ("WARNING" if "warning" in low else "INFO")
                        self._log_hub.emit(lvl, f"[{model_id}] {line[:300]}", source="tensorrt")

                res = await build_tensorrt_engine_async(
                    onnx_path,
                    engine_output_path,
                    precision=precision,
                    workspace_mb=workspace_mb,
                    on_log=_on_log,
                )

                if res["status"] == "succeeded" and res.get("engine_path") and config_path is not None:
                    update_nvinfer_engine_path(config_path, Path(res["engine_path"]))

                built_at = datetime.now(timezone.utc).isoformat() if res["status"] == "succeeded" else None
                await self._persist_version_update(
                    model_id=model_id,
                    version=version,
                    build_status=res["status"],
                    engine_path=res.get("engine_path"),
                    message=res.get("message"),
                    built_at=built_at,
                    audit_user_id=user_id,
                    audit_username=username,
                    audit_details=res,
                )
                lvl = "INFO" if res["status"] == "succeeded" else "ERROR"
                self._log_hub.emit(
                    lvl,
                    f"TensorRT build for '{model_id}' finished ({res['status']}): {res.get('message', '')[:200]}",
                    source="tensorrt",
                )
        except asyncio.CancelledError:
            cancel_msg = "TensorRT engine build cancelled."
            try:
                final_status = await self._persist_version_update(
                    model_id=model_id,
                    version=version,
                    build_status="cancelled",
                    message=cancel_msg,
                    preserve_existing_on_cancel=True,
                    audit_user_id=user_id,
                    audit_username=username,
                    audit_details={"status": "cancelled", "message": cancel_msg, "engine_path": None},
                )
                self._log_hub.emit(
                    "WARNING",
                    f"TensorRT build cancelled for '{model_id}' (status={final_status})",
                    source="tensorrt",
                )
            except Exception:
                pass
            raise
        except Exception as exc:
            err_msg = f"Unexpected TensorRT build error: {exc}"
            try:
                await self._persist_version_update(
                    model_id=model_id,
                    version=version,
                    build_status="failed",
                    message=err_msg,
                    audit_user_id=user_id,
                    audit_username=username,
                    audit_details={"status": "failed", "message": err_msg, "engine_path": None},
                )
            except Exception:
                pass
            self._log_hub.emit("ERROR", f"TensorRT build failed for '{model_id}': {exc}", source="tensorrt")
        finally:
            self._jobs.pop(model_id, None)
            cur_task = self._tasks.get(model_id)
            if cur_task is asyncio.current_task():
                self._tasks.pop(model_id, None)

    async def cancel_build(self, model_id: str) -> dict[str, Any]:
        """Cancel an active TensorRT engine build task for a model."""
        task = self._tasks.get(model_id)
        if not task or task.done():
            return {
                "cancelled": False,
                "status": "idle",
                "message": "No active build for this model.",
            }

        task.cancel()
        try:
            await asyncio.wait_for(task, timeout=6.0)
        except asyncio.CancelledError:
            pass
        except asyncio.TimeoutError:
            return {
                "cancelled": True,
                "status": "cancelling",
                "message": "Cancellation requested; waiting for compiler subprocess to exit.",
            }
        except Exception:
            pass

        return {
            "cancelled": True,
            "status": "cancelled",
            "message": "TensorRT engine build cancelled.",
        }

    async def stop_all(self) -> None:
        """Cancel and await all active TensorRT build tasks on shutdown."""
        tasks = [t for t in self._tasks.values() if not t.done()]
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self._tasks.clear()
        self._jobs.clear()
