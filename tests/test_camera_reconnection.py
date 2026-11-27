"""Tests for RTSP credential redaction, connectivity probing, and exponential backoff."""

import asyncio
import pytest

from engine.sources.rtsp import (
    ReconnectBackoff,
    inject_rtsp_credentials,
    probe_rtsp_connectivity,
    redact_rtsp_url,
    strip_rtsp_credentials,
)


def test_rtsp_credential_stripping_injection_and_redaction():
    raw = "rtsp://admin:SuperSecret123!@10.0.0.15:554/Streaming/Channels/101"
    redacted = redact_rtsp_url(raw)
    assert "SuperSecret123!" not in redacted
    assert "admin" not in redacted
    assert "***:***@" in redacted

    clean, user, pwd = strip_rtsp_credentials(raw)
    assert clean == "rtsp://10.0.0.15:554/Streaming/Channels/101"
    assert user == "admin"
    assert pwd == "SuperSecret123!"

    rebuilt = inject_rtsp_credentials(clean, user, pwd)
    assert "10.0.0.15:554" in rebuilt
    assert "SuperSecret123%21" in rebuilt


def test_reconnect_backoff_progression_and_reset():
    backoff = ReconnectBackoff(base_interval_sec=2.0, max_interval_sec=16.0)
    assert backoff.record_failure() == 2.0
    assert backoff.record_failure() == 4.0
    assert backoff.record_failure() == 8.0
    assert backoff.record_failure() == 16.0
    assert backoff.record_failure() == 16.0
    backoff.record_success()
    assert backoff.connected is True
    assert backoff.attempts == 0


@pytest.mark.asyncio
async def test_rtsp_connectivity_against_local_mock_server():
    async def handle_client(reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        await reader.read(1024)
        writer.write(b"RTSP/1.0 200 OK\r\nCSeq: 1\r\nPublic: OPTIONS, DESCRIBE\r\n\r\n")
        await writer.drain()
        writer.close()

    server = await asyncio.start_server(handle_client, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    try:
        res = await probe_rtsp_connectivity(f"rtsp://user:pass@127.0.0.1:{port}/live", timeout_sec=2.0)
        assert res.reachable is True
        assert "200 OK" in (res.rtsp_status or "")
        assert "pass" not in res.redacted_url
    finally:
        server.close()
        await server.wait_closed()
