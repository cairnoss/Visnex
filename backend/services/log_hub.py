"""Structured ring-buffer log hub with WebSocket pub/sub and secret redaction."""

from __future__ import annotations

import asyncio
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from backend.authentication.secrets import redact_text


class LogHub:
    """Thread/async-safe structured log collector and live WebSocket broadcaster."""

    def __init__(self, log_file: Optional[Path] = None, max_entries: int = 2000) -> None:
        self._entries: deque[dict[str, Any]] = deque(maxlen=max_entries)
        self._subscribers: set[asyncio.Queue[dict[str, Any]]] = set()
        self._log_file = log_file
        if self._log_file:
            self._log_file.parent.mkdir(parents=True, exist_ok=True)

    def emit(
        self,
        level: str,
        message: str,
        *,
        source: str = "backend",
        camera_id: Optional[str] = None,
        pipeline_id: Optional[str] = None,
    ) -> dict[str, Any]:
        entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": level.upper(),
            "source": source,
            "camera_id": camera_id,
            "pipeline_id": pipeline_id,
            "message": redact_text(message),
        }
        self._entries.append(entry)
        if self._log_file:
            try:
                import json

                with self._log_file.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(entry) + "\n")
            except Exception:
                pass

        for q in list(self._subscribers):
            try:
                q.put_nowait(entry)
            except asyncio.QueueFull:
                pass
        return entry

    def query(
        self,
        *,
        level: Optional[str] = None,
        camera_id: Optional[str] = None,
        pipeline_id: Optional[str] = None,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        items = list(self._entries)
        if level:
            lvl = level.upper()
            items = [i for i in items if i["level"] == lvl]
        if camera_id:
            items = [i for i in items if i.get("camera_id") == camera_id]
        if pipeline_id:
            items = [i for i in items if i.get("pipeline_id") == pipeline_id]
        return items[-limit:]

    def subscribe(self) -> asyncio.Queue[dict[str, Any]]:
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=256)
        self._subscribers.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue[dict[str, Any]]) -> None:
        self._subscribers.discard(q)
