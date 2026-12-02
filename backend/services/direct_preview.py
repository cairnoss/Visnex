"""On-demand direct GStreamer RTSP preview reader when no AI pipeline is deployed for a camera."""

from __future__ import annotations

import io
import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Optional

from PIL import Image

logger = logging.getLogger("deepstream_studio.direct_preview")


@dataclass
class _PreviewSession:
    camera_id: str
    rtsp_url: str
    pipeline: Any = None
    last_access: float = field(default_factory=time.monotonic)
    latest_jpeg: bytes = b""
    frame_number: int = 0
    fps: float = 0.0
    last_frame_ts: float = 0.0
    width: int = 0
    height: int = 0
    error: Optional[str] = None


class DirectPreviewManager:
    """Streams live frames directly from an RTSP camera when no AI pipeline owns it."""

    def __init__(self, idle_timeout_sec: float = 20.0) -> None:
        self.idle_timeout_sec = idle_timeout_sec
        self._lock = threading.RLock()
        self._sessions: dict[str, _PreviewSession] = {}
        self._gst_available: Optional[bool] = None
        self._Gst: Any = None
        self._GLib: Any = None
        self._loop: Any = None
        self._loop_thread: Optional[threading.Thread] = None
        self._reaper_thread: Optional[threading.Thread] = None
        self._running = True

    def _ensure_gst(self) -> bool:
        if self._gst_available is not None:
            return self._gst_available
        try:
            import gi  # type: ignore

            gi.require_version("Gst", "1.0")
            from gi.repository import GLib, Gst  # type: ignore

            Gst.init(None)
            self._Gst = Gst
            self._GLib = GLib
            self._loop = GLib.MainLoop()
            self._loop_thread = threading.Thread(target=self._loop.run, name="direct-preview-gst", daemon=True)
            self._loop_thread.start()
            self._reaper_thread = threading.Thread(target=self._reap_loop, name="direct-preview-reaper", daemon=True)
            self._reaper_thread.start()
            self._gst_available = True
        except Exception as exc:
            logger.debug("Direct GStreamer preview unavailable: %s", exc)
            self._gst_available = False
        return self._gst_available

    def _start_session(self, camera_id: str, rtsp_url: str, transport: str = "tcp") -> _PreviewSession:
        Gst = self._Gst
        sess = _PreviewSession(camera_id=camera_id, rtsp_url=rtsp_url)
        pipe = Gst.Pipeline.new(f"direct_preview_{camera_id[:12]}")

        use_nv = Gst.ElementFactory.find("nvurisrcbin") is not None and Gst.ElementFactory.find("nvvideoconvert") is not None
        if use_nv:
            src = Gst.ElementFactory.make("nvurisrcbin", "src")
            src.set_property("uri", rtsp_url)
            if src.find_property("rtsp-reconnect-interval") is not None:
                src.set_property("rtsp-reconnect-interval", 5)
            if src.find_property("latency") is not None:
                src.set_property("latency", 200)
            if src.find_property("select-rtp-protocol") is not None:
                src.set_property("select-rtp-protocol", 4 if transport == "tcp" else 0)
            conv = Gst.ElementFactory.make("nvvideoconvert", "conv")
        else:
            src = Gst.ElementFactory.make("uridecodebin", "src")
            src.set_property("uri", rtsp_url)
            conv = Gst.ElementFactory.make("videoconvert", "conv")

        q = Gst.ElementFactory.make("queue", "q")
        q.set_property("leaky", 2)
        q.set_property("max-size-buffers", 2)
        capsfilter = Gst.ElementFactory.make("capsfilter", "caps")
        capsfilter.set_property("caps", Gst.Caps.from_string("video/x-raw, format=RGBA"))
        appsink = Gst.ElementFactory.make("appsink", "sink")
        appsink.set_property("emit-signals", True)
        appsink.set_property("sync", False)
        appsink.set_property("max-buffers", 2)
        appsink.set_property("drop", True)

        for el in (src, q, conv, capsfilter, appsink):
            if el is None:
                sess.error = "Failed to instantiate GStreamer preview elements"
                return sess
            pipe.add(el)

        q.link(conv)
        conv.link(capsfilter)
        capsfilter.link(appsink)

        q_sinkpad = q.get_static_pad("sink")

        def _on_pad_added(_el: Any, pad: Any) -> None:
            caps = pad.get_current_caps() or pad.query_caps(None)
            st = caps.get_structure(0) if caps else None
            if st and st.get_name().startswith("video/") and not q_sinkpad.is_linked():
                pad.link(q_sinkpad)

        src.connect("pad-added", _on_pad_added)

        def _on_new_sample(sink: Any) -> Any:
            sample = sink.emit("pull-sample")
            if sample is None:
                return Gst.FlowReturn.OK
            buf = sample.get_buffer()
            scaps = sample.get_caps()
            if buf is None or scaps is None:
                return Gst.FlowReturn.OK
            st = scaps.get_structure(0)
            w = int(st.get_value("width"))
            h = int(st.get_value("height"))
            ok, info = buf.map(Gst.MapFlags.READ)
            if not ok:
                return Gst.FlowReturn.OK
            try:
                expected = w * h * 4
                data = bytes(info.data)
                if len(data) >= expected:
                    img = Image.frombytes("RGBA", (w, h), data[:expected]).convert("RGB")
                    if w > 960:
                        nh = int(h * (960 / w))
                        img = img.resize((960, max(1, nh)))
                    out = io.BytesIO()
                    img.save(out, format="JPEG", quality=72)
                    now = time.monotonic()
                    dt = max(1e-4, now - sess.last_frame_ts) if sess.last_frame_ts else 0.1
                    inst = 1.0 / dt
                    sess.fps = round(inst if sess.frame_number == 0 else (sess.fps * 0.85 + inst * 0.15), 2)
                    sess.last_frame_ts = now
                    sess.frame_number += 1
                    sess.width = img.width
                    sess.height = img.height
                    sess.latest_jpeg = out.getvalue()
            except Exception as exc:
                sess.error = str(exc)
            finally:
                buf.unmap(info)
            return Gst.FlowReturn.OK

        appsink.connect("new-sample", _on_new_sample)

        bus = pipe.get_bus()
        bus.add_signal_watch()

        def _on_msg(_bus: Any, msg: Any) -> bool:
            if msg.type == Gst.MessageType.ERROR:
                err, _ = msg.parse_error()
                sess.error = str(err)
            return True

        bus.connect("message", _on_msg)
        pipe.set_state(Gst.State.PLAYING)
        sess.pipeline = pipe
        return sess

    def get_live_state(self, camera_id: str, rtsp_url: str, transport: str = "tcp") -> Optional[dict[str, Any]]:
        if not rtsp_url or not self._ensure_gst():
            return None
        with self._lock:
            sess = self._sessions.get(camera_id)
            if sess is None or sess.rtsp_url != rtsp_url:
                if sess is not None:
                    self._stop_session(sess)
                sess = self._start_session(camera_id, rtsp_url, transport)
                self._sessions[camera_id] = sess
            sess.last_access = time.monotonic()
            if not sess.latest_jpeg:
                return None
            return {
                "camera_id": camera_id,
                "frame_number": sess.frame_number,
                "fps": sess.fps,
                "width": sess.width,
                "height": sess.height,
                "jpeg_bytes": sess.latest_jpeg,
                "runtime_mode": "direct_preview",
            }

    def stop_camera(self, camera_id: str) -> None:
        with self._lock:
            sess = self._sessions.pop(camera_id, None)
            if sess:
                self._stop_session(sess)

    def stop_all(self) -> None:
        self._running = False
        with self._lock:
            for sess in list(self._sessions.values()):
                self._stop_session(sess)
            self._sessions.clear()
        if self._loop is not None:
            try:
                self._loop.quit()
            except Exception:
                pass

    def _stop_session(self, sess: _PreviewSession) -> None:
        if sess.pipeline is not None and self._Gst is not None:
            try:
                sess.pipeline.set_state(self._Gst.State.NULL)
            except Exception:
                pass
            sess.pipeline = None

    def _reap_loop(self) -> None:
        while self._running:
            time.sleep(5.0)
            now = time.monotonic()
            with self._lock:
                expired = [
                    cid for cid, s in self._sessions.items() if (now - s.last_access) > self.idle_timeout_sec
                ]
                for cid in expired:
                    sess = self._sessions.pop(cid, None)
                    if sess:
                        self._stop_session(sess)
