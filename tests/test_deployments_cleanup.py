"""Tests for deleting individual pipeline deployments and cleaning up inactive deployments."""

from __future__ import annotations

from pathlib import Path
import time

from fastapi.testclient import TestClient

from backend.config import Settings
from backend.main import create_app


def _make_client(tmp_path: Path):
    s = Settings(
        data_dir=tmp_path / "data",
        database_url=f"sqlite+aiosqlite:///{(tmp_path / 'test_dep_cleanup.db').as_posix()}",
        engine_mode="simulation",
        jwt_secret="test-jwt-secret-key-at-least-32-chars-long",
        default_admin_user="admin",
        default_admin_password="testpassword123",
    )
    return TestClient(create_app(s))


def test_delete_single_and_cleanup_inactive_deployments(tmp_path: Path):
    with _make_client(tmp_path) as client:
        token = client.post(
            "/api/v1/auth/login",
            json={"username": "admin", "password": "testpassword123"},
        ).json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        # Deploy twice so first deployment becomes inactive/stopped and second stays running
        d1 = client.post("/api/v1/pipelines/single_camera_detection/deploy", headers=headers)
        assert d1.status_code == 200
        dep1_id = d1.json()["deployment_id"]

        time.sleep(0.05)

        d2 = client.post("/api/v1/pipelines/single_camera_detection/deploy", headers=headers)
        assert d2.status_code == 200
        dep2_id = d2.json()["deployment_id"]

        deps = client.get("/api/v1/deployments", headers=headers).json()
        assert len(deps) == 2
        by_id = {d["id"]: d for d in deps}
        assert by_id[dep2_id]["is_active"] is True
        assert by_id[dep1_id]["is_active"] is False

        # Bulk cleanup should remove only the inactive deployment
        cleanup_resp = client.delete("/api/v1/deployments", headers=headers)
        assert cleanup_resp.status_code == 200
        assert cleanup_resp.json()["deleted_count"] == 1

        remaining = client.get("/api/v1/deployments", headers=headers).json()
        assert len(remaining) == 1
        assert remaining[0]["id"] == dep2_id
        assert remaining[0]["is_active"] is True

        # Deleting the active deployment should stop its worker and remove the record
        del_active = client.delete(f"/api/v1/deployments/{dep2_id}", headers=headers)
        assert del_active.status_code == 200
        assert del_active.json()["deleted"] is True

        assert client.get("/api/v1/deployments", headers=headers).json() == []
        assert client.get("/api/v1/streams/active", headers=headers).json() == []

        # Deleting an unknown deployment returns 404
        missing = client.delete(f"/api/v1/deployments/{dep2_id}", headers=headers)
        assert missing.status_code == 404


def test_delete_pipeline_stops_worker_and_cleans_deployments(tmp_path: Path):
    with _make_client(tmp_path) as client:
        token = client.post(
            "/api/v1/auth/login",
            json={"username": "admin", "password": "testpassword123"},
        ).json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        dup = client.post("/api/v1/pipelines/single_camera_detection/duplicate", headers=headers)
        assert dup.status_code == 201
        dup_id = dup.json()["id"]

        dep = client.post(f"/api/v1/pipelines/{dup_id}/deploy", headers=headers)
        assert dep.status_code == 200

        del_pl = client.delete(f"/api/v1/pipelines/{dup_id}", headers=headers)
        assert del_pl.status_code == 200
        assert del_pl.json()["deleted"] is True

        pls = client.get("/api/v1/pipelines", headers=headers).json()
        assert all(p["id"] != dup_id for p in pls)

        deps = client.get("/api/v1/deployments", headers=headers).json()
        assert all(d["pipeline_id"] != dup_id for d in deps)
        assert client.get("/api/v1/streams/active", headers=headers).json() == []

        missing_pl = client.delete(f"/api/v1/pipelines/{dup_id}", headers=headers)
        assert missing_pl.status_code == 404
