"""Tests isolated worker subprocess deployment, frame production, crash isolation, and auto-recovery."""

import os
import signal
import time
import httpx
from fastapi.testclient import TestClient

from backend.config import Settings
from backend.main import create_app


def test_worker_crash_does_not_kill_api_and_orchestrator_restarts(tmp_path):
    settings = Settings(
        data_dir=tmp_path / "data",
        database_url=f"sqlite+aiosqlite:///{(tmp_path / 'worker_test.db').as_posix()}",
        engine_mode="simulation",
        jwt_secret="test-jwt-secret-key-at-least-32-chars-long",
        default_admin_user="admin",
        default_admin_password="testpassword123",
        worker_heartbeat_interval_sec=0.5,
    )
    app = create_app(settings)

    with TestClient(app) as client:
        token = client.post(
            "/api/v1/auth/login",
            json={"username": "admin", "password": "testpassword123"},
        ).json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        # Create a camera
        cam = client.post(
            "/api/v1/cameras",
            headers=headers,
            json={"name": "Sim Cam", "rtsp_url": "rtsp://127.0.0.1:8554/sim"},
        ).json()
        cam_id = cam["id"]

        # Create a pipeline referencing that camera
        pl_cfg = {
            "schema_version": "1.0",
            "pipeline_id": "pl_isolation_test",
            "name": "Isolation Test Pipeline",
            "settings": {"restart_policy": "on-failure", "max_restarts": 3},
            "nodes": [
                {"id": "cam1", "type": "rtsp_camera", "label": "Sim Cam", "config": {"camera_id": cam_id}},
                {"id": "det1", "type": "object_detector", "label": "Det", "config": {"model_id": "default"}},
                {"id": "trk1", "type": "tracker", "label": "Trk", "config": {"tracker_type": "NvDCF"}},
                {"id": "out1", "type": "live_preview", "label": "Preview", "config": {}},
            ],
            "edges": [
                {"id": "e1", "source": "cam1", "target": "det1"},
                {"id": "e2", "source": "det1", "target": "trk1"},
                {"id": "e3", "source": "trk1", "target": "out1"},
            ],
        }
        r_pl = client.post(
            "/api/v1/pipelines",
            headers=headers,
            json={"pipeline_id": "pl_isolation_test", "name": "Isolation Test", "config": pl_cfg},
        )
        assert r_pl.status_code == 201

        dep = client.post("/api/v1/pipelines/pl_isolation_test/deploy", headers=headers)
        assert dep.status_code == 200
        dep_data = dep.json()
        first_pid = dep_data["worker_pid"]
        port = dep_data["control_port"]

        # Wait for worker HTTP server to respond and produce simulated JPEG frame
        worker_up = False
        for _ in range(30):
            try:
                r = httpx.get(f"http://127.0.0.1:{port}/health", timeout=0.5)
                if r.status_code == 200 and r.json().get("status") == "running":
                    worker_up = True
                    break
            except Exception:
                pass
            time.sleep(0.2)
        assert worker_up, "Worker failed to come up"

        # Confirm snapshot endpoint fetches live JPEG from worker
        got_frame = False
        for _ in range(20):
            snap = client.get(f"/api/v1/cameras/{cam_id}/snapshot", headers=headers)
            if snap.status_code == 200 and len(snap.content) > 500:
                got_frame = True
                break
            time.sleep(0.2)
        assert got_frame

        # Kill the worker subprocess directly to simulate a native DeepStream/plugin crash
        os.kill(first_pid, signal.SIGTERM)

        # Verify FastAPI control plane remains healthy
        assert client.get("/health").status_code == 200

        # Wait for orchestrator monitor loop to restart the worker under a new PID
        restarted = False
        for _ in range(30):
            deps = client.get("/api/v1/deployments", headers=headers).json()
            cur = next((d for d in deps if d["pipeline_id"] == "pl_isolation_test"), None)
            if cur and cur["restart_count"] >= 1 and cur["worker_pid"] != first_pid:
                restarted = True
                break
            time.sleep(0.25)
        assert restarted, "Orchestrator did not recover crashed worker"

        # Clean stop
        stop_resp = client.post("/api/v1/pipelines/pl_isolation_test/stop", headers=headers)
        assert stop_resp.status_code == 200
