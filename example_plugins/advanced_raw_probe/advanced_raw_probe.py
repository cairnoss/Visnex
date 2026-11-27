"""Advanced Mode B Native DeepStream Pad Probe reference plugin."""

from __future__ import annotations

from typing import Any

from plugin_sdk import RawProbe


class ProbeModule(RawProbe):
    """Attaches directly to a GStreamer pad (e.g., post_tracker) and reads pyds NvDsBatchMeta."""

    def on_attach(self, pad: Any, context: Any) -> None:
        self.frames_processed = 0

    def probe_callback(self, pad: Any, info: Any, user_data: Any) -> str:
        gst_buffer = info.get_buffer() if hasattr(info, "get_buffer") else None
        if gst_buffer is None:
            return "ok"

        try:
            import pyds  # type: ignore

            batch_meta = pyds.gst_buffer_get_nvds_batch_meta(hash(gst_buffer))
            if batch_meta is None:
                return "ok"

            l_frame = batch_meta.frame_meta_list
            while l_frame is not None:
                try:
                    frame_meta = pyds.NvDsFrameMeta.cast(l_frame.data)
                except StopIteration:
                    break

                self.frames_processed += 1
                if self.config.get("annotate_osd", True):
                    display_meta = pyds.nvds_acquire_display_meta_from_pool(batch_meta)
                    display_meta.num_labels = 1
                    txt = display_meta.text_params[0]
                    txt.display_text = (
                        f"Probe Frame #{frame_meta.frame_num} | Objects: {frame_meta.num_obj_meta}"
                    )
                    txt.x_offset = 16
                    txt.y_offset = 16
                    txt.font_params.font_name = "Serif"
                    txt.font_params.font_size = 12
                    txt.font_params.font_color.set(0.46, 0.73, 0.0, 1.0)
                    txt.set_bg_clr = 1
                    txt.text_bg_clr.set(0.0, 0.0, 0.0, 0.75)
                    pyds.nvds_add_display_meta_to_frame(frame_meta, display_meta)
                l_frame = l_frame.next
        except ImportError:
            # Allows unit testing pad probe invocation without pyds.so loaded
            self.frames_processed += 1

        return "ok"

    def on_detach(self) -> None:
        self.frames_processed = 0
