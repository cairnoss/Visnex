"""API integration tests against FastAPI backend, SQLite DB, and bootstrapper."""

import io
import json
from fastapi.testclient import TestClient

from backend.config import Settings
from backend.main import create_app


def _make_client(tmp_path):
    s = Settings(
        data_dir=tmp_path / "data",
        database_url=f"sqlite+aiosqlite:///{(tmp_path / 'test.db').as_posix()}",
        engine_mode="simulation",
        jwt_secret="test-jwt-secret-key-at-least-32-chars-long",
        default_admin_user="admin",
        default_admin_password="testpassword123",
    )
    app = create_app(s)
    return TestClient(app)


def test_full_api_workflow(tmp_path):
    with _make_client(tmp_path) as client:
        # 1. Health & Ready & Metrics
        h = client.get("/health")
        assert h.status_code == 200
        assert h.json()["runtime_mode"] == "simulation"
        assert client.get("/ready").status_code == 200
        assert client.get("/metrics").status_code == 200

        # 2. Login
        login = client.post("/api/v1/auth/login", json={"username": "admin", "password": "testpassword123"})
        assert login.status_code == 200
        token = login.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        # 3. Bootstrapped 9 plugins & example pipelines
        logic_list = client.get("/api/v1/logic", headers=headers).json()
        assert len(logic_list) >= 9
        pls = client.get("/api/v1/pipelines", headers=headers).json()
        assert any(p["id"] == "single_camera_detection" for p in pls)

        # 4. Create Camera with credentials -> verify redaction
        cam_resp = client.post(
            "/api/v1/cameras",
            headers=headers,
            json={
                "name": "Gate Cam 1",
                "rtsp_url": "rtsp://admin:TopSecret99@192.168.1.50:554/stream1",
                "location": "Main Gate",
            },
        )
        assert cam_resp.status_code == 201
        cam = cam_resp.json()
        assert cam["has_credentials"] is True
        assert "TopSecret99" not in cam["rtsp_url"]
        cam_id = cam["id"]

        # 5. Update ROIs
        roi_resp = client.put(
            f"/api/v1/cameras/{cam_id}/rois",
            headers=headers,
            json={
                "rois": [
                    {
                        "name": "Entry Zone",
                        "roi_type": "restricted_zone",
                        "points": [[0.1, 0.1], [0.9, 0.1], [0.9, 0.9], [0.1, 0.9]],
                    }
                ]
            },
        )
        assert roi_resp.status_code == 200
        assert len(roi_resp.json()["rois"]) == 1

        # 6. Upload AI model (ONNX + labels) -> auto nvinfer config + validate
        m_resp = client.post(
            "/api/v1/models/upload",
            headers=headers,
            data={"name": "test_yolov8", "version": "1.0.0", "model_type": "detection", "role": "primary"},
            files={
                "model_file": ("yolov8n.onnx", io.BytesIO(b"\x08\x07dummy_onnx_bytes"), "application/octet-stream"),
                "labels_file": ("labels.txt", io.BytesIO(b"person\ncar\n"), "text/plain"),
            },
        )
        assert m_resp.status_code == 201
        model_id = m_resp.json()["id"]
        val_m = client.post(f"/api/v1/models/{model_id}/validate", headers=headers)
        assert val_m.status_code == 200

        # 7. Upload custom Mode A logic module dynamically
        custom_manifest = {
            "id": "custom_smoke_logic",
            "name": "Smoke Test Logic",
            "version": "1.0.0",
            "api_version": "1.0",
            "entrypoint": "smoke_logic.py",
            "class_name": "Logic",
            "execution_mode": "metadata",
            "parameters": {"min_conf": {"type": "float", "default": 0.5, "min": 0.0, "max": 1.0}},
        }
        custom_py = (
            "from plugin_sdk import Logic\n"
            "class Logic(Logic):\n"
            "    def process(self, frame, objects):\n"
            "        return []\n"
        )
        l_up = client.post(
            "/api/v1/logic/upload",
            headers=headers,
            files={
                "manifest_file": ("manifest.json", io.BytesIO(json.dumps(custom_manifest).encode()), "application/json"),
                "code_file": ("smoke_logic.py", io.BytesIO(custom_py.encode()), "text/x-python"),
            },
        )
        assert l_up.status_code == 201
        assert l_up.json()["id"] == "custom_smoke_logic"

        # 8. Assign multiple logic modules to camera
        assign = client.put(
            f"/api/v1/logic/assignments/{cam_id}",
            headers=headers,
            json={
                "assignments": [
                    {"logic_id": "people_counting", "enabled": True, "parameters": {"emit_interval_frames": 5}},
                    {"logic_id": "custom_smoke_logic", "enabled": True, "parameters": {"min_conf": 0.6}},
                ]
            },
        )
        assert assign.status_code == 200
        assert len(assign.json()["assignments"]) == 2

        # 9. Ingest event & acknowledge
        ev_ingest = client.post(
            "/api/v1/events/ingest",
            headers={"X-Worker-Token": s.internal_worker_token if False else "ds-internal-worker-secret"},
            json={
                "event_id": "ev_test_001",
                "event_type": "intrusion_detected",
                "camera_id": cam_id,
                "pipeline_id": "single_camera_detection",
                "logic_id": "intrusion_detection",
                "severity": "warning",
                "tracking_id": 12,
                "metadata": {"zone": "Entry Zone"},
            },
        )
        assert ev_ingest.status_code == 202
        evs = client.get(f"/api/v1/events?camera_id={cam_id}", headers=headers).json()
        assert len(evs) == 1
        ack = client.post("/api/v1/events/ev_test_001/acknowledge", headers=headers)
        assert ack.status_code == 200 and ack.json()["acknowledged"] is True

        # 10. Monitoring overview
        mon = client.get("/api/v1/monitoring/overview", headers=headers)
        assert mon.status_code == 200
        assert mon.json()["cameras"]["total"] == 1
