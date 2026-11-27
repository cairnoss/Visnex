"""RTSP URL parsing, credential redaction, connectivity testing, and reconnection backoff."""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from typing import Optional
from urllib.parse import quote, urlparse, urlunparse


def redact_rtsp_url(url: str) -> str:
    """Replace embedded username/password in any URL with ***:***."""
    if not url:
        return url
    try:
        parsed = urlparse(url)
        if parsed.username or parsed.password:
            host = parsed.hostname or ""
            port = f":{parsed.port}" if parsed.port else ""
            netloc = f"***:***@{host}{port}"
            return urlunparse(
                (parsed.scheme, netloc, parsed.path, parsed.params, parsed.query, parsed.fragment)
            )
    except Exception:
        pass
    return url


def inject_rtsp_credentials(url: str, username: Optional[str], password: Optional[str]) -> str:
    """Safely inject decrypted credentials into an RTSP URL inside worker runtime only."""
    if not url or not username:
        return url
    parsed = urlparse(url)
    host = parsed.hostname or ""
    port = f":{parsed.port}" if parsed.port else ""
    user_enc = quote(username, safe="")
    pass_enc = quote(password or "", safe="")
    netloc = f"{user_enc}:{pass_enc}@{host}{port}"
    return urlunparse(
        (parsed.scheme, netloc, parsed.path, parsed.params, parsed.query, parsed.fragment)
    )


def strip_rtsp_credentials(url: str) -> tuple[str, Optional[str], Optional[str]]:
    """Strip credentials from an RTSP URL before persisting it."""
    parsed = urlparse(url)
    username = parsed.username
    password = parsed.password
    if username or password:
        host = parsed.hostname or ""
        port = f":{parsed.port}" if parsed.port else ""
        clean = urlunparse(
            (parsed.scheme, f"{host}{port}", parsed.path, parsed.params, parsed.query, parsed.fragment)
        )
        return clean, username, password
    return url, None, None


@dataclass
class RTSPProbeResult:
    reachable: bool
    latency_ms: float
    redacted_url: str
    rtsp_status: Optional[str] = None
    error: Optional[str] = None


async def probe_rtsp_connectivity(rtsp_url: str, timeout_sec: float = 5.0) -> RTSPProbeResult:
    """Non-blocking asyncio TCP + RTSP OPTIONS connectivity check (no shell calls)."""
    redacted = redact_rtsp_url(rtsp_url)
    parsed = urlparse(rtsp_url)
    if parsed.scheme.lower() not in {"rtsp", "rtsps"}:
        return RTSPProbeResult(
            reachable=False,
            latency_ms=0.0,
            redacted_url=redacted,
            error=f"Unsupported URL scheme '{parsed.scheme}'; expected rtsp:// or rtsps://",
        )
    host = parsed.hostname
    port = parsed.port or 554
    if not host:
        return RTSPProbeResult(
            reachable=False,
            latency_ms=0.0,
            redacted_url=redacted,
            error="Missing hostname in RTSP URL.",
        )

    start = time.perf_counter()
    try:
        reader, writer = await asyncio.wait_for(asyncio.open_connection(host, port), timeout=timeout_sec)
        options_req = f"OPTIONS {redacted} RTSP/1.0\r\nCSeq: 1\r\nUser-Agent: DeepStreamStudio/0.1\r\n\r\n"
        writer.write(options_req.encode("ascii"))
        await writer.drain()
        line = await asyncio.wait_for(reader.readline(), timeout=timeout_sec)
        latency_ms = round((time.perf_counter() - start) * 1000.0, 2)
        writer.close()
        try:
            await writer.wait_closed()
        except Exception:
            pass
        status_line = line.decode("utf-8", errors="ignore").strip()
        return RTSPProbeResult(
            reachable=True,
            latency_ms=latency_ms,
            redacted_url=redacted,
            rtsp_status=status_line or "TCP connected",
        )
    except Exception as exc:
        latency_ms = round((time.perf_counter() - start) * 1000.0, 2)
        return RTSPProbeResult(
            reachable=False,
            latency_ms=latency_ms,
            redacted_url=redacted,
            error=str(exc) or exc.__class__.__name__,
        )


class ReconnectBackoff:
    """Exponential backoff controller for camera RTSP reconnection."""

    def __init__(self, base_interval_sec: float = 5.0, max_interval_sec: float = 60.0) -> None:
        self.base_interval_sec = max(1.0, base_interval_sec)
        self.max_interval_sec = max(self.base_interval_sec, max_interval_sec)
        self.attempts = 0
        self.connected = False

    def record_failure(self) -> float:
        self.connected = False
        self.attempts += 1
        delay = min(self.max_interval_sec, self.base_interval_sec * (2 ** min(self.attempts - 1, 6)))
        return delay

    def record_success(self) -> None:
        self.connected = True
        self.attempts = 0
