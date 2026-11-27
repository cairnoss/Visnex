"""Fernet credential encryption and log/API secret redaction."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Optional

from cryptography.fernet import Fernet

from engine.sources.rtsp import redact_rtsp_url

_SECRET_KEYS = {"password", "secret", "token", "api_key", "authorization", "encrypted_credentials"}
_URL_PASS_RE = re.compile(r"(rtsps?://[^:\s/]+:)([^@\s/]+)(@)", re.IGNORECASE)


class CredentialVault:
    """Encrypts and decrypts stored camera/destination credentials using Fernet."""

    def __init__(self, key_str: str = "", fallback_key_file: Optional[Path] = None) -> None:
        if key_str:
            key = key_str.encode("utf-8")
        elif fallback_key_file is not None:
            fallback_key_file.parent.mkdir(parents=True, exist_ok=True)
            if fallback_key_file.exists():
                key = fallback_key_file.read_bytes().strip()
            else:
                key = Fernet.generate_key()
                fallback_key_file.write_bytes(key)
        else:
            key = Fernet.generate_key()
        self._fernet = Fernet(key)

    def encrypt_dict(self, payload: dict[str, Any]) -> str:
        raw = json.dumps(payload).encode("utf-8")
        return self._fernet.encrypt(raw).decode("utf-8")

    def decrypt_dict(self, token: str) -> dict[str, Any]:
        if not token:
            return {}
        raw = self._fernet.decrypt(token.encode("utf-8"))
        return json.loads(raw.decode("utf-8"))


def redact_text(text: str) -> str:
    return _URL_PASS_RE.sub(r"\1***\3", text)


def redact_dict(data: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in data.items():
        if k.lower() in _SECRET_KEYS:
            out[k] = "***REDACTED***" if v else ""
        elif isinstance(v, dict):
            out[k] = redact_dict(v)
        elif isinstance(v, str) and ("rtsp://" in v.lower() or "rtsps://" in v.lower()):
            out[k] = redact_rtsp_url(v)
        else:
            out[k] = v
    return out
