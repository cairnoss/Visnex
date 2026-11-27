"""Asynchronous bounded event bus with deduplication, cooldowns, and non-blocking delivery."""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any, Callable, Coroutine, Optional

from engine.events.dispatchers import dispatch_to_destination
from plugin_sdk.models import AnalyticsEvent

logger = logging.getLogger("deepstream_studio.events.bus")


class EventBus:
    """Processes emitted AnalyticsEvents off the video thread with cooldown & retries."""

    def __init__(
        self,
        *,
        max_queue_size: int = 1024,
        default_cooldown_sec: float = 0.0,
        ingest_callback: Optional[Callable[[dict[str, Any]], Coroutine[Any, Any, None]]] = None,
        destinations: Optional[list[dict[str, Any]]] = None,
    ) -> None:
        self.max_queue_size = max_queue_size
        self.default_cooldown_sec = default_cooldown_sec
        self.ingest_callback = ingest_callback
        self.destinations: list[dict[str, Any]] = destinations or []

        self._queue: asyncio.Queue[AnalyticsEvent] = asyncio.Queue(maxsize=max_queue_size)
        self._last_seen: dict[str, float] = {}
        self._running = False
        self._task: Optional[asyncio.Task] = None
        self.delivered_count = 0
        self.dropped_count = 0
        self.dedup_suppressed_count = 0
        self.delivery_failures = 0

    def _is_suppressed(self, event: AnalyticsEvent) -> bool:
        cooldown = float(event.metadata.get("_cooldown_sec", self.default_cooldown_sec))
        if cooldown <= 0:
            return False
        key = event.dedup_key or f"{event.camera_id}:{event.logic_id}:{event.event_type}:{event.tracking_id}"
        now = time.monotonic()
        last = self._last_seen.get(key)
        if last is not None and (now - last) < cooldown:
            self.dedup_suppressed_count += 1
            return True
        self._last_seen[key] = now
        return False

    def publish_nowait(self, event: AnalyticsEvent) -> bool:
        if self._is_suppressed(event):
            return False
        try:
            self._queue.put_nowait(event)
            return True
        except asyncio.QueueFull:
            self.dropped_count += 1
            return False

    async def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        self._running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass

    async def process_one(self, event: AnalyticsEvent) -> None:
        payload = event.to_dict()
        if self.ingest_callback:
            try:
                await self.ingest_callback(payload)
                self.delivered_count += 1
            except Exception as exc:
                self.delivery_failures += 1
                logger.warning("Failed ingest callback for event %s: %s", event.event_id, exc)

        for dest in self.destinations:
            if not dest.get("enabled", True):
                continue
            ok, _ = await dispatch_to_destination(dest, payload)
            if ok:
                self.delivered_count += 1
            else:
                self.delivery_failures += 1

    async def _run(self) -> None:
        while self._running:
            try:
                event = await asyncio.wait_for(self._queue.get(), timeout=0.25)
                await self.process_one(event)
            except asyncio.TimeoutError:
                continue
            except asyncio.CancelledError:
                break
            except Exception as exc:
                logger.exception("Unexpected EventBus error: %s", exc)

    def get_metrics(self) -> dict[str, int]:
        return {
            "queue_depth": self._queue.qsize(),
            "delivered": self.delivered_count,
            "dropped": self.dropped_count,
            "dedup_suppressed": self.dedup_suppressed_count,
            "delivery_failures": self.delivery_failures,
        }
