"""Mode B Raw GStreamer Pad Probe Manager with stable attachment points and trust gate."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Any, Callable, Optional

from engine.schemas import AttachmentPoint

logger = logging.getLogger("deepstream_studio.probes")


@dataclass
class AttachedProbe:
    probe_id: str
    attach_point: str
    pad: Any
    gst_probe_id: int
    instance: Any
    invocation_count: int = 0
    error_count: int = 0
    avg_exec_ms: float = 0.0


class ProbeManager:
    """Manages attaching, monitoring, and detaching Mode B RawProbe instances."""

    def __init__(self) -> None:
        self._attached: dict[str, AttachedProbe] = {}

    def attach_probe(
        self,
        *,
        probe_id: str,
        attach_point: str,
        pad: Any,
        probe_instance: Any,
        context: Any,
        approved: bool,
        pad_probe_type: Optional[Any] = None,
    ) -> AttachedProbe:
        """Attach an administrator-approved Mode B RawProbe to a GStreamer pad."""
        if not approved:
            raise PermissionError(
                f"Mode B raw probe '{probe_id}' requires administrator approval before attachment."
            )
        valid_points = {p.value for p in AttachmentPoint}
        if attach_point not in valid_points:
            raise ValueError(f"Unknown attachment point '{attach_point}'.")
        if pad is None:
            raise ValueError(f"Target pad for attachment point '{attach_point}' is unavailable.")

        if hasattr(probe_instance, "on_attach"):
            probe_instance.on_attach(pad, context)

        record = AttachedProbe(
            probe_id=probe_id,
            attach_point=attach_point,
            pad=pad,
            gst_probe_id=0,
            instance=probe_instance,
        )

        def _wrapped_callback(p: Any, info: Any, u_data: Any) -> Any:
            t0 = time.perf_counter()
            try:
                res = probe_instance.probe_callback(p, info, u_data)
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                record.invocation_count += 1
                record.avg_exec_ms = (
                    elapsed_ms
                    if record.invocation_count == 1
                    else (record.avg_exec_ms * 0.9 + elapsed_ms * 0.1)
                )
                return self._map_probe_return(res)
            except Exception as exc:
                record.error_count += 1
                logger.exception("Mode B probe '%s' error: %s", probe_id, exc)
                return self._map_probe_return("ok")

        if pad_probe_type is None:
            try:
                from gi.repository import Gst  # type: ignore

                pad_probe_type = Gst.PadProbeType.BUFFER
            except Exception:
                pad_probe_type = 1  # mock/test fallback

        gst_id = pad.add_probe(pad_probe_type, _wrapped_callback, None)
        record.gst_probe_id = int(gst_id or 0)
        self._attached[probe_id] = record
        return record

    @staticmethod
    def _map_probe_return(res: Any) -> Any:
        if isinstance(res, str):
            try:
                from gi.repository import Gst  # type: ignore

                mapping = {
                    "ok": Gst.PadProbeReturn.OK,
                    "drop": Gst.PadProbeReturn.DROP,
                    "remove": Gst.PadProbeReturn.REMOVE,
                    "pass": Gst.PadProbeReturn.PASS,
                }
                return mapping.get(res.lower(), Gst.PadProbeReturn.OK)
            except Exception:
                return res
        return res

    def detach_probe(self, probe_id: str) -> None:
        record = self._attached.pop(probe_id, None)
        if not record:
            return
        try:
            if hasattr(record.pad, "remove_probe") and record.gst_probe_id:
                record.pad.remove_probe(record.gst_probe_id)
        finally:
            if hasattr(record.instance, "on_detach"):
                record.instance.on_detach()

    def detach_all(self) -> None:
        for pid in list(self._attached.keys()):
            self.detach_probe(pid)

    def get_stats(self) -> dict[str, dict[str, Any]]:
        return {
            pid: {
                "attach_point": rec.attach_point,
                "invocations": rec.invocation_count,
                "errors": rec.error_count,
                "avg_exec_ms": round(rec.avg_exec_ms, 3),
            }
            for pid, rec in self._attached.items()
        }
