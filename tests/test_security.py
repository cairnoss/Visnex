"""Security tests: RBAC, Fernet encryption, zip-slip, path traversal, size limits, and admin gates."""

import io
import json
import zipfile
from fastapi.testclient import TestClient

from backend.authentication.secrets import CredentialVault, redact_dict, redact_text
from backend.config import Settings
from backend.main import create_app


def test_fernet_vault_and_redaction(tmp_path):
    vault = CredentialVault("", fallback_key_file=tmp_path / ".key")
    token = vault.encrypt_dict({"username": "camuser", "password": "VerySecretPassword!"})
    assert "VerySecretPassword!" not in token
    decrypted = vault.decrypt_dict(token)
    assert decrypted["password"] == "VerySecretPassword!"

    assert "VerySecretPassword!" not in redact_text("rtsp://camuser:VerySecretPassword!@10.0.0.5/stream")
    red = redact_dict({"password": "abc", "rtsp_url": "rtsp://u:p@1.2.3.4/s"})
    assert red["password"] == "***REDACTED***"
    assert "p@" not in red["rtsp_url"]


def test_rbac_upload_validation_and_zip_slip_blocked(tmp_path):
    settings = Settings(
        data_dir=tmp_path / "data",
        database_url=f"sqlite+aiosqlite:///{(tmp_path / 'sec.db').as_posix()}",
        engine_mode="simulation",
        jwt_secret="test-jwt-secret-key-at-least-32-chars-long",
        default_admin_user="admin",
        default_admin_password="adminpassword123",
        max_upload_mb=1,
    )
    with TestClient(create_app(settings)) as client:
        admin_tok = client.post(
            "/api/v1/auth/login", json={"username": "admin", "password": "adminpassword123"}
        ).json()["access_token"]
        admin_hdr = {"Authorization": f"Bearer {admin_tok}"}

        # Create viewer and operator users
        assert (
            client.post(
                "/api/v1/auth/users",
                headers=admin_hdr,
                json={"username": "viewer1", "password": "viewerpass123", "role": "viewer"},
            ).status_code
            == 201
        )
        assert (
            client.post(
                "/api/v1/auth/users",
                headers=admin_hdr,
                json={"username": "op1", "password": "oppassword123", "role": "operator"},
            ).status_code
            == 201
        )

        viewer_tok = client.post(
            "/api/v1/auth/login", json={"username": "viewer1", "password": "viewerpass123"}
        ).json()["access_token"]
        op_tok = client.post(
            "/api/v1/auth/login", json={"username": "op1", "password": "oppassword123"}
        ).json()["access_token"]

        # Viewer cannot create cameras (403)
        assert (
            client.post(
                "/api/v1/cameras",
                headers={"Authorization": f"Bearer {viewer_tok}"},
                json={"name": "C", "rtsp_url": "rtsp://127.0.0.1/s"},
            ).status_code
            == 403
        )

        # Operator cannot approve Mode B probes or upload native .so plugins (403)
        assert (
            client.post(
                "/api/v1/logic/advanced_raw_probe/approve",
                headers={"Authorization": f"Bearer {op_tok}"},
            ).status_code
            == 403
        )
        assert (
            client.post(
                "/api/v1/native-plugins/upload",
                headers={"Authorization": f"Bearer {op_tok}"},
                data={"name": "bad", "gst_element_name": "bad_elem"},
                files={"plugin_file": ("bad.so", io.BytesIO(b"ELF"), "application/octet-stream")},
            ).status_code
            == 403
        )

        # Zip-slip archive attack rejected (400)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("../../evil.py", "print('pwned')")
            zf.writestr("manifest.json", json.dumps({"id": "x", "name": "x", "version": "1.0.0", "entrypoint": "x.py"}))
        buf.seek(0)
        z_resp = client.post(
            "/api/v1/logic/upload",
            headers=admin_hdr,
            files={"archive_file": ("attack.zip", buf, "application/zip")},
        )
        assert z_resp.status_code == 400
        assert "Unsafe archive path" in z_resp.text

        # Disallowed file extension rejected (400)
        bad_ext = client.post(
            "/api/v1/models/upload",
            headers=admin_hdr,
            data={"name": "bad_ext"},
            files={"model_file": ("malware.exe", io.BytesIO(b"MZ"), "application/octet-stream")},
        )
        assert bad_ext.status_code == 400

        # Oversized upload rejected (413) when max_upload_mb=1
        big_bytes = b"0" * (1024 * 1024 + 512)
        too_big = client.post(
            "/api/v1/models/upload",
            headers=admin_hdr,
            data={"name": "too_big"},
            files={"model_file": ("big.onnx", io.BytesIO(big_bytes), "application/octet-stream")},
        )
        assert too_big.status_code == 413
