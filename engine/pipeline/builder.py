"""Genuine NVIDIA DeepStream 8.0 / GStreamer pipeline builder.

Imports gi/Gst lazily so schema validation, compilation, and simulation mode
work cleanly on development hosts without GStreamer/DeepStream installed.
"""

from __future__ import annotations

import logging
from typing import Any, Callable, Optional

from engine.pipeline.compiler import CompiledPipelinePlan, CompiledSource
from engine.schemas import AttachmentPoint

logger = logging.getLogger("deepstream_studio.builder")


class DeepStreamUnavailableError(RuntimeError):
    """Raised when attempting to build a native GStreamer pipeline without GStreamer/DeepStream."""


def _import_gst():
    try:
        import gi  # type: ignore

        gi.require_version("Gst", "1.0")
        from gi.repository import GLib, Gst  # type: ignore

        return Gst, GLib
    except Exception as exc:
        raise DeepStreamUnavailableError(
            f"GStreamer / PyGObject runtime is not available on this host: {exc}"
        ) from exc


class DeepStreamPipelineBuilder:
    """Constructs and manages a hardware-accelerated GStreamer/DeepStream pipeline."""

    def __init__(
        self,
        plan: CompiledPipelinePlan,
        on_eos: Optional[Callable[[], None]] = None,
        on_error: Optional[Callable[[str, str], None]] = None,
    ) -> None:
        self.plan = plan
        self.on_eos = on_eos
        self.on_error = on_error
        self.Gst = None
        self.GLib = None
        self.pipeline: Any = None
        self.main_loop: Any = None
        self.elements: dict[str, Any] = {}
        self.attachment_points: dict[str, tuple[Any, str]] = {}
        self.source_id_to_camera: dict[int, str] = {}
        self._bus_watch_id: Optional[int] = None

    @staticmethod
    def check_available_elements(required: Optional[list[str]] = None) -> dict[str, bool]:
        Gst, _ = _import_gst()
        Gst.init(None)
        targets = required or [
            "nvurisrcbin",
            "nvmultiurisrcbin",
            "nvv4l2decoder",
            "nvstreammux",
            "nvinfer",
            "nvtracker",
            "nvvideoconvert",
            "nvmultistreamtiler",
            "nvdsosd",
            "nvv4l2h264enc",
            "fakesink",
        ]
        return {name: Gst.ElementFactory.find(name) is not None for name in targets}

    def _make_element(self, factory: str, name: str) -> Any:
        elem = self.Gst.ElementFactory.make(factory, name)
        if elem is None:
            raise DeepStreamUnavailableError(
                f"Failed to create GStreamer element '{factory}' (name='{name}'). "
                "Verify NVIDIA DeepStream SDK and GStreamer plugins are installed."
            )
        self.elements[name] = elem
        self.pipeline.add(elem)
        return elem

    def build(self) -> Any:
        """Create elements, configure properties, negotiate caps, and link the pipeline."""
        Gst, GLib = _import_gst()
        self.Gst = Gst
        self.GLib = GLib
        Gst.init(None)

        self.pipeline = Gst.Pipeline.new(f"ds_pipeline_{self.plan.pipeline_id}")
        if self.pipeline is None:
            raise RuntimeError("Unable to create Gst.Pipeline")

        # 1. Streammux
        streammux = self._make_element("nvstreammux", "streammux")
        streammux.set_property("batch-size", max(1, self.plan.batch_size))
        streammux.set_property("width", self.plan.mux_width)
        streammux.set_property("height", self.plan.mux_height)
        streammux.set_property("batched-push-timeout", self.plan.batched_push_timeout_us)
        streammux.set_property("live-source", 1 if self.plan.live_source else 0)
        if streammux.find_property("gpu-id") is not None:
            streammux.set_property("gpu-id", self.plan.gpu_id)

        # 2. Sources -> nvurisrcbin -> streammux.sink_%u
        for idx, src in enumerate(self.plan.sources):
            self.source_id_to_camera[idx] = src.camera_id
            src_bin = self._create_source_bin(idx, src, streammux)
            if idx == 0:
                self.attachment_points[AttachmentPoint.POST_DECODER.value] = (src_bin, "src")

        self.attachment_points[AttachmentPoint.POST_STREAMMUX.value] = (streammux, "src")
        tail = streammux

        # 3. Inference stages (PGIE -> Tracker -> SGIEs)
        pgie_stages = [s for s in self.plan.inference_stages if s.role in {"primary", "segmentation"}]
        sgie_stages = [s for s in self.plan.inference_stages if s.role == "secondary"]

        if pgie_stages:
            self.attachment_points[AttachmentPoint.PRE_INFERENCE.value] = (tail, "src")

        for i, stage in enumerate(pgie_stages):
            pgie = self._make_element("nvinfer", f"pgie_{stage.unique_id}")
            if stage.config_file_path:
                pgie.set_property("config-file-path", stage.config_file_path)
            pgie.set_property("unique-id", stage.unique_id)
            pgie.set_property("batch-size", stage.batch_size)
            pgie.set_property("interval", stage.interval)
            if pgie.find_property("gpu-id") is not None:
                pgie.set_property("gpu-id", self.plan.gpu_id)
            if not tail.link(pgie):
                raise RuntimeError(f"Failed to link {tail.get_name()} -> {pgie.get_name()}")
            tail = pgie
            if i == len(pgie_stages) - 1:
                self.attachment_points[AttachmentPoint.POST_INFERENCE.value] = (tail, "src")

        if self.plan.tracker is not None:
            tracker = self._make_element("nvtracker", "tracker")
            tracker.set_property("ll-lib-file", self.plan.tracker.ll_lib_file)
            if self.plan.tracker.ll_config_file:
                tracker.set_property("ll-config-file", self.plan.tracker.ll_config_file)
            tracker.set_property("tracker-width", self.plan.tracker.width)
            tracker.set_property("tracker-height", self.plan.tracker.height)
            if tracker.find_property("gpu-id") is not None:
                tracker.set_property("gpu-id", self.plan.gpu_id)
            if not tail.link(tracker):
                raise RuntimeError("Failed to link upstream element to nvtracker")
            tail = tracker
            self.attachment_points[AttachmentPoint.POST_TRACKER.value] = (tail, "src")
        else:
            self.attachment_points.setdefault(AttachmentPoint.POST_TRACKER.value, (tail, "src"))

        for stage in sgie_stages:
            sgie = self._make_element("nvinfer", f"sgie_{stage.unique_id}")
            if stage.config_file_path:
                sgie.set_property("config-file-path", stage.config_file_path)
            sgie.set_property("unique-id", stage.unique_id)
            sgie.set_property("batch-size", stage.batch_size)
            if sgie.find_property("gpu-id") is not None:
                sgie.set_property("gpu-id", self.plan.gpu_id)
            if not tail.link(sgie):
                raise RuntimeError(f"Failed to link upstream element to {sgie.get_name()}")
            tail = sgie
            self.attachment_points[AttachmentPoint.POST_SECONDARY_INFERENCE.value] = (tail, "src")

        # 4. Native approved GStreamer plugins (if any)
        for idx, nnode in enumerate(self.plan.native_plugins):
            factory_name = str(nnode.config.get("gst_element_name", ""))
            elem = self._make_element(factory_name, f"native_{idx}_{nnode.id}")
            for k, v in (nnode.config.get("properties") or {}).items():
                if elem.find_property(k) is not None:
                    elem.set_property(k, v)
            if not tail.link(elem):
                raise RuntimeError(f"Failed to link native plugin '{factory_name}'")
            tail = elem

        # 5. Tiler + VideoConvert + OSD
        num_sources = max(1, len(self.plan.sources))
        if num_sources > 1:
            tiler = self._make_element("nvmultistreamtiler", "tiler")
            rows = int(num_sources**0.5)
            cols = (num_sources + rows - 1) // rows
            tiler.set_property("rows", rows)
            tiler.set_property("columns", cols)
            tiler.set_property("width", self.plan.mux_width)
            tiler.set_property("height", self.plan.mux_height)
            if tiler.find_property("gpu-id") is not None:
                tiler.set_property("gpu-id", self.plan.gpu_id)
            if not tail.link(tiler):
                raise RuntimeError("Failed to link to nvmultistreamtiler")
            tail = tiler

        nvvidconv = self._make_element("nvvideoconvert", "nvvidconv_osd")
        if nvvidconv.find_property("gpu-id") is not None:
            nvvidconv.set_property("gpu-id", self.plan.gpu_id)
        if not tail.link(nvvidconv):
            raise RuntimeError("Failed to link to nvvideoconvert")
        tail = nvvidconv

        self.attachment_points[AttachmentPoint.PRE_OSD.value] = (tail, "src")

        if self.plan.enable_osd:
            nvosd = self._make_element("nvdsosd", "nvosd")
            if nvosd.find_property("gpu-id") is not None:
                nvosd.set_property("gpu-id", self.plan.gpu_id)
            if not tail.link(nvosd):
                raise RuntimeError("Failed to link to nvdsosd")
            tail = nvosd
            self.attachment_points[AttachmentPoint.POST_OSD.value] = (tail, "src")

        # 6. Output branching via Tee
        tee = self._make_element("tee", "output_tee")
        if not tail.link(tee):
            raise RuntimeError("Failed to link to output_tee")
        self.attachment_points[AttachmentPoint.PRE_SINK.value] = (tee, "sink")

        if not self.plan.outputs:
            self._attach_fakesink(tee, 0)
        else:
            for idx, out in enumerate(self.plan.outputs):
                if out.sink_type in {"live_preview", "rest_endpoint"}:
                    self._attach_appsink(tee, idx)
                elif out.sink_type == "video_recording":
                    self._attach_recording_sink(tee, idx, out.config)
                elif out.sink_type == "rtsp_output":
                    self._attach_rtsp_sink(tee, idx, out.config)
                else:
                    # Metadata-only sinks (mqtt/kafka/webhook/database) are handled asynchronously by EventBus;
                    # ensure tee has at least a lightweight fakesink if no video sink exists.
                    if idx == 0 and not any(
                        o.sink_type in {"live_preview", "video_recording", "rtsp_output"} for o in self.plan.outputs
                    ):
                        self._attach_fakesink(tee, idx)

        # 7. GStreamer Bus Message Handling
        bus = self.pipeline.get_bus()
        bus.add_signal_watch()
        self._bus_watch_id = bus.connect("message", self._on_bus_message)
        return self.pipeline

    def _create_source_bin(self, idx: int, src: CompiledSource, streammux: Any) -> Any:
        uri_bin = self._make_element("nvurisrcbin", f"source_bin_{idx}")
        uri_bin.set_property("uri", src.uri)
        if uri_bin.find_property("gpu-id") is not None:
            uri_bin.set_property("gpu-id", self.plan.gpu_id)
        if uri_bin.find_property("rtsp-reconnect-interval") is not None and src.source_type == "rtsp":
            uri_bin.set_property("rtsp-reconnect-interval", src.reconnect_interval_sec)
        if uri_bin.find_property("latency") is not None and src.source_type == "rtsp":
            uri_bin.set_property("latency", src.latency_ms)
        if uri_bin.find_property("cudadec-memtype") is not None:
            uri_bin.set_property("cudadec-memtype", 0)  # memtype_device

        sinkpad = streammux.request_pad_simple(f"sink_{idx}")
        if sinkpad is None:
            raise RuntimeError(f"Unable to request sink_{idx} pad on nvstreammux")

        def _on_pad_added(_element: Any, new_pad: Any) -> None:
            caps = new_pad.get_current_caps() or new_pad.query_caps(None)
            struct = caps.get_structure(0) if caps else None
            name = struct.get_name() if struct else ""
            if name.startswith("video/") and not sinkpad.is_linked():
                res = new_pad.link(sinkpad)
                if res != self.Gst.PadLinkReturn.OK:
                    logger.error("Failed to link source %s pad to streammux: %s", idx, res)

        uri_bin.connect("pad-added", _on_pad_added)
        return uri_bin

    def _attach_fakesink(self, tee: Any, idx: int) -> None:
        q = self._make_element("queue", f"sink_q_{idx}")
        sink = self._make_element("fakesink", f"fakesink_{idx}")
        sink.set_property("sync", False)
        self._link_tee_branch(tee, q)
        q.link(sink)

    def _attach_appsink(self, tee: Any, idx: int) -> None:
        q = self._make_element("queue", f"appsink_q_{idx}")
        q.set_property("leaky", 2)  # downstream leaky to prevent preview blocking pipeline
        q.set_property("max-size-buffers", 4)
        conv = self._make_element("nvvideoconvert", f"appsink_conv_{idx}")
        capsfilter = self._make_element("capsfilter", f"appsink_caps_{idx}")
        caps = self.Gst.Caps.from_string("video/x-raw, format=RGBA")
        capsfilter.set_property("caps", caps)
        appsink = self._make_element("appsink", f"preview_appsink_{idx}")
        appsink.set_property("emit-signals", True)
        appsink.set_property("sync", False)
        appsink.set_property("max-buffers", 2)
        appsink.set_property("drop", True)

        self._link_tee_branch(tee, q)
        q.link(conv)
        conv.link(capsfilter)
        capsfilter.link(appsink)

    def _attach_recording_sink(self, tee: Any, idx: int, cfg: dict[str, Any]) -> None:
        q = self._make_element("queue", f"rec_q_{idx}")
        conv = self._make_element("nvvideoconvert", f"rec_conv_{idx}")
        enc = self._make_element("nvv4l2h264enc", f"rec_enc_{idx}")
        parse = self._make_element("h264parse", f"rec_parse_{idx}")
        mux = self._make_element("mp4mux", f"rec_mux_{idx}")
        sink = self._make_element("filesink", f"rec_filesink_{idx}")
        sink.set_property("location", str(cfg.get("location", f"/data/recordings/{self.plan.pipeline_id}.mp4")))
        self._link_tee_branch(tee, q)
        q.link(conv)
        conv.link(enc)
        enc.link(parse)
        parse.link(mux)
        mux.link(sink)

    def _attach_rtsp_sink(self, tee: Any, idx: int, cfg: dict[str, Any]) -> None:
        q = self._make_element("queue", f"rtsp_q_{idx}")
        conv = self._make_element("nvvideoconvert", f"rtsp_conv_{idx}")
        enc = self._make_element("nvv4l2h264enc", f"rtsp_enc_{idx}")
        parse = self._make_element("h264parse", f"rtsp_parse_{idx}")
        sink = self._make_element("rtspclientsink", f"rtsp_sink_{idx}")
        sink.set_property("location", str(cfg.get("rtsp_url", f"rtsp://127.0.0.1:8554/{self.plan.pipeline_id}")))
        self._link_tee_branch(tee, q)
        q.link(conv)
        conv.link(enc)
        enc.link(parse)
        parse.link(sink)

    def _link_tee_branch(self, tee: Any, target: Any) -> None:
        tee_pad = tee.request_pad_simple("src_%u")
        target_pad = target.get_static_pad("sink")
        if tee_pad is None or target_pad is None:
            raise RuntimeError("Failed to acquire pads for tee branch")
        if tee_pad.link(target_pad) != self.Gst.PadLinkReturn.OK:
            raise RuntimeError(f"Failed to link tee to {target.get_name()}")

    def get_attachment_pad(self, attach_point: str) -> Optional[Any]:
        target = self.attachment_points.get(attach_point)
        if not target:
            return None
        element, pad_name = target
        return element.get_static_pad(pad_name)

    def _on_bus_message(self, _bus: Any, message: Any) -> bool:
        t = message.type
        if t == self.Gst.MessageType.EOS:
            logger.info("Pipeline '%s' received EOS", self.plan.pipeline_id)
            if self.on_eos:
                self.on_eos()
        elif t == self.Gst.MessageType.ERROR:
            err, debug = message.parse_error()
            logger.error("Pipeline '%s' GStreamer error: %s (%s)", self.plan.pipeline_id, err, debug)
            if self.on_error:
                self.on_error(str(err), str(debug or ""))
        elif t == self.Gst.MessageType.WARNING:
            warn, debug = message.parse_warning()
            logger.warning("Pipeline '%s' warning: %s (%s)", self.plan.pipeline_id, warn, debug)
        return True

    def start(self) -> None:
        if self.pipeline is None:
            self.build()
        ret = self.pipeline.set_state(self.Gst.State.PLAYING)
        if ret == self.Gst.StateChangeReturn.FAILURE:
            raise RuntimeError(f"Failed to set pipeline '{self.plan.pipeline_id}' to PLAYING")

    def stop(self) -> None:
        if self.pipeline is not None and self.Gst is not None:
            self.pipeline.send_event(self.Gst.Event.new_eos())
            self.pipeline.set_state(self.Gst.State.NULL)
            if self._bus_watch_id is not None:
                bus = self.pipeline.get_bus()
                if bus:
                    bus.remove_signal_watch()
                self._bus_watch_id = None
