"""External event dispatchers (HTTP Webhook, MQTT, Kafka) with retries."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

import httpx

logger = logging.getLogger("deepstream_studio.events.dispatch")


async def dispatch_to_destination(
    dest: dict[str, Any], event_payload: dict[str, Any], max_retries: int = 3
) -> tuple[bool, str]:
    """Deliver an event dict to a configured external destination with exponential backoff."""
    dtype = dest.get("dest_type", "").lower()
    cfg = dest.get("config", {})

    for attempt in range(max_retries):
        try:
            if dtype == "webhook":
                url = cfg["url"]
                headers = dict(cfg.get("headers") or {})
                async with httpx.AsyncClient(timeout=5.0) as client:
                    resp = await client.post(url, json=event_payload, headers=headers)
                    resp.raise_for_status()
                return True, f"HTTP {resp.status_code}"

            if dtype == "mqtt":
                import paho.mqtt.publish as publish

                host = cfg.get("host", "localhost")
                port = int(cfg.get("port", 1883))
                topic = cfg.get("topic", "deepstream/events")
                auth = None
                if cfg.get("username"):
                    auth = {"username": cfg["username"], "password": cfg.get("password", "")}
                await asyncio.to_thread(
                    publish.single,
                    topic,
                    payload=json.dumps(event_payload),
                    hostname=host,
                    port=port,
                    auth=auth,
                )
                return True, f"MQTT published to {topic}"

            if dtype == "kafka":
                try:
                    from aiokafka import AIOKafkaProducer  # type: ignore
                except ImportError:
                    return False, "aiokafka optional dependency not installed"
                brokers = cfg.get("bootstrap_servers", "localhost:9092")
                topic = cfg.get("topic", "deepstream-events")
                producer = AIOKafkaProducer(bootstrap_servers=brokers)
                await producer.start()
                try:
                    await producer.send_and_wait(topic, json.dumps(event_payload).encode("utf-8"))
                finally:
                    await producer.stop()
                return True, f"Kafka sent to {topic}"

            return False, f"Unsupported destination type '{dtype}'"
        except Exception as exc:
            if attempt == max_retries - 1:
                logger.warning("Event delivery failed (%s): %s", dtype, exc)
                return False, str(exc)
            await asyncio.sleep(0.25 * (2**attempt))

    return False, "Max retries exceeded"
