"""Tests for EventBus deduplication, cooldowns, and webhook delivery."""

import asyncio
import json
from http.server import BaseHTTPRequestHandler, HTTPServer
import threading
import pytest

from engine.events.bus import EventBus
from plugin_sdk.models import AnalyticsEvent


@pytest.mark.asyncio
async def test_event_bus_cooldown_dedup_and_webhook_delivery():
    received_webhooks = []

    class _Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            received_webhooks.append(body)
            self.send_response(200)
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"ok")

        def log_message(self, format, *args):
            pass

    srv = HTTPServer(("127.0.0.1", 0), _Handler)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()

    ingested = []

    async def ingest(payload):
        ingested.append(payload)

    bus = EventBus(
        default_cooldown_sec=5.0,
        ingest_callback=ingest,
        destinations=[{"dest_type": "webhook", "enabled": True, "config": {"url": f"http://127.0.0.1:{port}/hook"}}],
    )
    await bus.start()
    try:
        ev1 = AnalyticsEvent("intrusion_detected", "cam_01", "pl_1", "intrusion_detection", tracking_id=42)
        ev2 = AnalyticsEvent("intrusion_detected", "cam_01", "pl_1", "intrusion_detection", tracking_id=42)
        assert bus.publish_nowait(ev1) is True
        assert bus.publish_nowait(ev2) is False  # suppressed by cooldown dedup

        for _ in range(30):
            if received_webhooks:
                break
            await asyncio.sleep(0.1)
        assert len(ingested) == 1
        assert len(received_webhooks) == 1, f"metrics={bus.get_metrics()}"
        assert received_webhooks[0]["tracking_id"] == 42
        assert bus.get_metrics()["dedup_suppressed"] == 1
    finally:
        await bus.stop()
        srv.shutdown()
        srv.server_close()
