"""Tests for dual video feeds (Raw Live Input + AI Detection Output) across engine, API, and WebSocket."""

import io
import time
from fastapi.testclient import TestClient
from PIL import Image

from backend.config import Settings
from backend.main import create_app
from engine.outputs.stream_hub import StreamHub
from engine.pipeline.builder import rgba_buffer_to_camera_jpegs
from engine.plugins.runner import AsyncLogicDispatcher
from engine.workers.protocol import WorkerCameraSpec
from engine.workers.simulator import SimulationPipelineRunner


def test_rgba_buffer_to_camera_jpegs_single_and_tiled():
    # Single camera 64x32 RGBA
    img1 = Image.new("RGBA", (64, 32), (255, 0, 0, 255))
    res1 = rgba_buffer_to_camera_jpegs(img1.tobytes(), 64, 32, ["cam_a"], rows=1, cols=1)
    assert list(res1.keys()) == ["cam_a"]
    parsed1 = Image.open(io.BytesIO(res1["cam_a"]))
    assert parsed1.size == (64, 32)

    # 2x2 tiled multi-camera buffer (128x64 -> four 64x32 tiles)
    tiled = Image.new("RGBA", (128, 64), (10, 20, 30, 255))
    res4 = rgba_buffer_to_camera_jpegs(
        tiled.tobytes(),
        128,
        64,
        ["cam_1", "cam_2", "cam_3", "cam_4"],
        rows=2,
        cols=2,
    )
    assert set(res4.keys()) == {"cam_1", "cam_2", "cam_3", "cam_4"}
    for jpg in res4.values():
        tile = Image.open(io.BytesIO(jpg))
        assert tile.size == (64, 32)


def test_simulation_runner_publishes_distinct_raw_and_ai_feeds():
    hub = StreamHub()
    disp = AsyncLogicDispatcher("pl_sim_dual")
    cam = WorkerCameraSpec(
        camera_id="cam_dual_1",
        name="Lobby",
        rois=[
            {
                "id": "r1",
                "name": "Zone A",
                "roi_type": "restricted_zone",
                "points": [[0.2, 0.2], [0.8, 0.2], [0.8, 0.8], [0.2, 0.8]],
                "color": "#76B900",
            }
        ],
    )
    runner = SimulationPipelineRunner("pl_sim_dual", [cam], disp, hub, target_fps=15.0)
    runner.start()
    try:
        state = None
        for _ in range(30):
            state = hub.get_latest("cam_dual_1")
            if state and state.raw_jpeg_bytes and state.annotated_jpeg_bytes:
                break
            time.sleep(0.05)
        assert state is not None
        assert len(state.raw_jpeg_bytes) > 500
        assert len(state.annotated_jpeg_bytes) > 500
        assert state.raw_jpeg_bytes != state.annotated_jpeg_bytes
        assert len(state.objects) >= 2
        assert len(state.rois) == 1
        # Verify both are valid JPEG images
        assert Image.open(io.BytesIO(state.raw_jpeg_bytes)).size == (640, 360)
        assert Image.open(io.BytesIO(state.annotated_jpeg_bytes)).size == (640, 360)
    finally:
        runner.stop()
        disp.stop()


def test_dual_feed_rest_and_websocket_endpoints(tmp_path):
    settings = Settings(
        data_dir=tmp_path / "data",
        database_url=f"sqlite+aiosqlite:///{(tmp_path / 'dual_feed.db').as_posix()}",
        engine_mode="simulation",
        jwt_secret="test-jwt-secret-key-at-least-32-chars-long",
        default_admin_user="admin",
        default_admin_password="testpassword123",
        worker_heartbeat_interval_sec=0.5,
    )
    app = create_app(settings)
    with TestClient(app) as client:
        tok = client.post(
            "/api/v1/auth/login",
            json={"username": "admin", "password": "testpassword123"},
        ).json()["access_token"]
        headers = {"Authorization": f"Bearer {tok}"}

        cam = client.post(
            "/api/v1/cameras",
            headers=headers,
            json={"name": "Front Gate", "rtsp_url": "rtsp://127.0.0.1:8554/front"},
        ).json()
        cam_id = cam["id"]

        pl_cfg = {
            "schema_version": "1.0",
            "pipeline_id": "pl_dual_ws",
            "name": "Dual Feed Pipeline",
            "nodes": [
                {"id": "cam1", "type": "rtsp_camera", "label": "Front Gate", "config": {"camera_id": cam_id}},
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
        assert (
            client.post(
                "/api/v1/pipelines",
                headers=headers,
                json={"pipeline_id": "pl_dual_ws", "name": "Dual Feed Pipeline", "config": pl_cfg},
            ).status_code
            == 201
        )
        assert client.post("/api/v1/pipelines/pl_dual_ws/deploy", headers=headers).status_code == 200

        # Wait for active stream entry
        active = []
        for _ in range(30):
            r = client.get("/api/v1/streams/active", headers=headers)
            if r.status_code == 200 and len(r.json()) > 0:
                active = r.json()
                break
            time.sleep(0.2)
        assert any(a["camera_id"] == cam_id and a["has_raw"] and a["has_annotated"] for a in active)

        # Verify distinct raw vs annotated JPEG endpoints
        raw_jpg = client.get(f"/api/v1/streams/{cam_id}/frame.jpg?feed=raw", headers=headers)
        ai_jpg = client.get(f"/api/v1/streams/{cam_id}/frame.jpg?feed=annotated", headers=headers)
        assert raw_jpg.status_code == 200 and ai_jpg.status_code == 200
        assert raw_jpg.content != ai_jpg.content

        # Verify dual-feed WebSocket delivers raw_frame_b64, frame_b64, and objects
        with client.websocket_connect(f"/ws/streams/{cam_id}?token={tok}&feed=both") as ws:
            msg = ws.receive_json()
            assert msg["camera_id"] == cam_id
            assert msg.get("raw_frame_b64")
            assert msg.get("frame_b64")
            assert msg["raw_frame_b64"] != msg["frame_b64"]
            assert len(msg["objects"]) >= 2

        client.post("/api/v1/pipelines/pl_dual_ws/stop", headers=headers)
