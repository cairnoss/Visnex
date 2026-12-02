"""Tests for asynchronous non-blocking TensorRT engine builds and cancellation."""

from __future__ import annotations

import asyncio
import io
from pathlib import Path
import time

from fastapi.testclient import TestClient

from backend.config import Settings
from backend.main import create_app


def _make_client(tmp_path: Path):
    s = Settings(
        data_dir=tmp_path / "data",
        database_url=f"sqlite+aiosqlite:///{(tmp_path / 'test_trt.db').as_posix()}",
        engine_mode="simulation",
        jwt_secret="test-jwt-secret-key-at-least-32-chars-long",
        default_admin_user="admin",
        default_admin_password="testpassword123",
    )
    app = create_app(s)
    return TestClient(app)


def _upload_dummy_model(client: TestClient, headers: dict[str, str], name: str = "dummy_detector") -> str:
    resp = client.post(
        "/api/v1/models/upload",
        headers=headers,
        data={"name": name, "version": "1.0.0", "model_type": "detection", "role": "primary"},
        files={
            "model_file": ("detector.onnx", io.BytesIO(b"\x08\x07dummy_onnx_bytes"), "application/octet-stream"),
            "labels_file": ("labels.txt", io.BytesIO(b"person\ncar\n"), "text/plain"),
        },
    )
    assert resp.status_code == 201
    return resp.json()["id"]


def test_build_engine_is_non_blocking_and_updates_config(tmp_path: Path, monkeypatch):
    import backend.services.engine_builder as eb

    async def fake_build(
        onnx_path: Path,
        engine_output_path: Path,
        *,
        precision: str = "fp16",
        max_batch_size: int = 4,
        workspace_mb: int = 1024,
        min_shapes=None,
        opt_shapes=None,
        max_shapes=None,
        timeout_seconds: int = 600,
        on_log=None,
    ) -> dict:
        del onnx_path, max_batch_size, workspace_mb, min_shapes, opt_shapes, max_shapes, timeout_seconds
        if on_log:
            on_log("Building engine on simulated GPU...")
        await asyncio.sleep(0.25)
        engine_output_path.parent.mkdir(parents=True, exist_ok=True)
        engine_output_path.write_bytes(b"SIMULATED_TRT_ENGINE")
        return {
            "status": "succeeded",
            "message": f"TensorRT engine compiled ({precision}) at {engine_output_path.name}",
            "engine_path": str(engine_output_path),
        }

    monkeypatch.setattr(eb, "find_trtexec", lambda: "/usr/bin/trtexec")
    monkeypatch.setattr(eb, "build_tensorrt_engine_async", fake_build)

    with _make_client(tmp_path) as client:
        token = client.post(
            "/api/v1/auth/login",
            json={"username": "admin", "password": "testpassword123"},
        ).json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}
        model_id = _upload_dummy_model(client, headers)

        start_t = time.monotonic()
        build_resp = client.post(f"/api/v1/models/{model_id}/build-engine", headers=headers)
        elapsed = time.monotonic() - start_t
        assert build_resp.status_code == 202
        assert build_resp.json()["status"] == "building"
        assert elapsed < 0.2

        # Event loop remains immediately responsive while background build runs
        health_resp = client.get("/health")
        assert health_resp.status_code == 200

        # Wait briefly for completion
        model_entry = None
        for _ in range(30):
            models = client.get("/api/v1/models", headers=headers).json()
            model_entry = next(m for m in models if m["id"] == model_id)
            if model_entry["versions"][0]["engine_build_status"] == "succeeded":
                break
            time.sleep(0.05)

        assert model_entry is not None
        ver = model_entry["versions"][0]
        assert ver["engine_build_status"] == "succeeded"
        assert ver["engine_path"] is not None
        assert Path(ver["engine_path"]).exists()
        cfg_text = Path(ver["config_path"]).read_text(encoding="utf-8")
        assert f"model-engine-file={Path(ver['engine_path']).resolve()}" in cfg_text


def test_build_engine_cancel(tmp_path: Path, monkeypatch):
    import backend.services.engine_builder as eb

    started = asyncio.Event()

    async def slow_build(
        onnx_path: Path,
        engine_output_path: Path,
        *,
        precision: str = "fp16",
        max_batch_size: int = 4,
        workspace_mb: int = 1024,
        min_shapes=None,
        opt_shapes=None,
        max_shapes=None,
        timeout_seconds: int = 600,
        on_log=None,
    ) -> dict:
        del onnx_path, engine_output_path, precision, max_batch_size, workspace_mb
        del min_shapes, opt_shapes, max_shapes, timeout_seconds
        if on_log:
            on_log("Long-running build started")
        started.set()
        await asyncio.sleep(30)
        return {"status": "succeeded", "message": "unreachable", "engine_path": None}

    monkeypatch.setattr(eb, "find_trtexec", lambda: "/usr/bin/trtexec")
    monkeypatch.setattr(eb, "build_tensorrt_engine_async", slow_build)

    with _make_client(tmp_path) as client:
        token = client.post(
            "/api/v1/auth/login",
            json={"username": "admin", "password": "testpassword123"},
        ).json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}
        model_id = _upload_dummy_model(client, headers, name="cancel_detector")

        start_resp = client.post(f"/api/v1/models/{model_id}/build-engine", headers=headers)
        assert start_resp.status_code == 202

        for _ in range(20):
            models = client.get("/api/v1/models", headers=headers).json()
            cur = next(m for m in models if m["id"] == model_id)
            if cur.get("build_job"):
                break
            time.sleep(0.02)

        cancel_resp = client.post(f"/api/v1/models/{model_id}/build-engine/cancel", headers=headers)
        assert cancel_resp.status_code == 200
        assert cancel_resp.json()["cancelled"] is True

        models = client.get("/api/v1/models", headers=headers).json()
        cur = next(m for m in models if m["id"] == model_id)
        assert cur["versions"][0]["engine_build_status"] == "cancelled"
        assert cur.get("build_job") is None


def test_build_engine_unavailable_without_trtexec(tmp_path: Path, monkeypatch):
    import backend.services.engine_builder as eb

    monkeypatch.setattr(eb, "find_trtexec", lambda: None)

    with _make_client(tmp_path) as client:
        token = client.post(
            "/api/v1/auth/login",
            json={"username": "admin", "password": "testpassword123"},
        ).json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}
        model_id = _upload_dummy_model(client, headers, name="no_trt_detector")

        resp = client.post(f"/api/v1/models/{model_id}/build-engine", headers=headers)
        assert resp.status_code == 202
        body = resp.json()
        assert body["status"] == "unavailable"

        models = client.get("/api/v1/models", headers=headers).json()
        cur = next(m for m in models if m["id"] == model_id)
        assert cur["versions"][0]["engine_build_status"] == "unavailable"
