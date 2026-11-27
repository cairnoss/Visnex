"""DeepStream metadata adapter: extracts NvDsBatchMeta into detached Python SDK objects."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Mapping, Optional, Sequence

from plugin_sdk.models import (
    BoundingBox,
    ClassifierResult,
    FrameMetadata,
    ObjectMetadata,
    OverlayInstruction,
)


def _hex_to_rgba(hex_color: str, alpha: float = 1.0) -> tuple[float, float, float, float]:
    h = hex_color.lstrip("#")
    if len(h) != 6:
        return (0.46, 0.73, 0.0, alpha)
    r = int(h[0:2], 16) / 255.0
    g = int(h[2:4], 16) / 255.0
    b = int(h[4:6], 16) / 255.0
    return (r, g, b, alpha)


def normalize_raw_batch(
    raw_frames: Sequence[Mapping[str, Any]],
    *,
    pipeline_id: str,
    source_id_to_camera: Mapping[int, str],
    labels: Optional[Sequence[str]] = None,
    runtime_mode: str = "deepstream",
) -> list[tuple[FrameMetadata, list[ObjectMetadata]]]:
    """Convert raw metadata dictionaries (or test fixtures) into detached Plugin SDK objects."""
    results: list[tuple[FrameMetadata, list[ObjectMetadata]]] = []
    now = datetime.now(timezone.utc)

    for raw_frame in raw_frames:
        source_id = int(raw_frame.get("source_id", 0))
        camera_id = str(raw_frame.get("camera_id") or source_id_to_camera.get(source_id) or f"src_{source_id}")
        width = int(raw_frame.get("width", 1280))
        height = int(raw_frame.get("height", 720))

        frame_meta = FrameMetadata(
            camera_id=camera_id,
            source_id=source_id,
            pipeline_id=pipeline_id,
            frame_number=int(raw_frame.get("frame_number", 0)),
            timestamp=raw_frame.get("timestamp") or now,
            pts_ns=int(raw_frame.get("pts_ns", 0)),
            width=width,
            height=height,
            fps=float(raw_frame.get("fps", 0.0)),
            runtime_mode=runtime_mode,  # type: ignore[arg-type]
        )

        objects: list[ObjectMetadata] = []
        for raw_obj in raw_frame.get("objects", []):
            class_id = int(raw_obj.get("class_id", -1))
            label = str(raw_obj.get("label") or "")
            if not label and labels and 0 <= class_id < len(labels):
                label = labels[class_id]
            if not label:
                label = f"class_{class_id}"

            raw_tid = raw_obj.get("tracking_id")
            tracking_id = int(raw_tid) if raw_tid is not None and int(raw_tid) >= 0 else None

            bbox = BoundingBox.from_pixels(
                left=float(raw_obj.get("left", 0.0)),
                top=float(raw_obj.get("top", 0.0)),
                width=float(raw_obj.get("width", 0.0)),
                height=float(raw_obj.get("height", 0.0)),
                frame_width=width,
                frame_height=height,
            )

            classifiers: list[ClassifierResult] = []
            for cls_item in raw_obj.get("classifiers", []):
                classifiers.append(
                    ClassifierResult(
                        component_id=int(cls_item.get("component_id", 0)),
                        class_id=int(cls_item.get("class_id", 0)),
                        label=str(cls_item.get("label", "")),
                        confidence=float(cls_item.get("confidence", 0.0)),
                        attribute_name=str(cls_item.get("attribute_name", "")),
                    )
                )

            objects.append(
                ObjectMetadata(
                    class_id=class_id,
                    label=label,
                    confidence=float(raw_obj.get("confidence", 0.0)),
                    tracking_id=tracking_id,
                    bbox=bbox,
                    classifiers=classifiers,
                    roi_ids=list(raw_obj.get("roi_ids", [])),
                )
            )
        results.append((frame_meta, objects))
    return results


class DeepStreamMetadataAdapter:
    """Extracts NvDsBatchMeta via pyds and copies all fields before buffer release."""

    def __init__(
        self,
        pipeline_id: str,
        source_id_to_camera: Mapping[int, str],
        labels: Optional[Sequence[str]] = None,
        mux_width: int = 1280,
        mux_height: int = 720,
    ) -> None:
        self.pipeline_id = pipeline_id
        self.source_id_to_camera = dict(source_id_to_camera)
        self.labels = list(labels or [])
        self.mux_width = mux_width
        self.mux_height = mux_height

    def extract_from_gst_buffer(
        self, gst_buffer: Any, fps: float = 0.0
    ) -> list[tuple[FrameMetadata, list[ObjectMetadata]]]:
        """Extract all frame and object metadata into detached Python objects."""
        import pyds  # type: ignore

        batch_meta = pyds.gst_buffer_get_nvds_batch_meta(hash(gst_buffer))
        if batch_meta is None:
            return []

        raw_frames: list[dict[str, Any]] = []
        l_frame = batch_meta.frame_meta_list
        while l_frame is not None:
            try:
                frame_meta = pyds.NvDsFrameMeta.cast(l_frame.data)
            except StopIteration:
                break

            fw = int(getattr(frame_meta, "source_frame_width", 0) or self.mux_width)
            fh = int(getattr(frame_meta, "source_frame_height", 0) or self.mux_height)
            raw_objs: list[dict[str, Any]] = []

            l_obj = frame_meta.obj_meta_list
            while l_obj is not None:
                try:
                    obj_meta = pyds.NvDsObjectMeta.cast(l_obj.data)
                except StopIteration:
                    break

                rect = obj_meta.rect_params
                classifiers: list[dict[str, Any]] = []
                l_cls = obj_meta.classifier_meta_list
                while l_cls is not None:
                    try:
                        cls_meta = pyds.NvDsClassifierMeta.cast(l_cls.data)
                    except StopIteration:
                        break
                    l_lbl = cls_meta.label_info_list
                    while l_lbl is not None:
                        try:
                            lbl_info = pyds.NvDsLabelInfo.cast(l_lbl.data)
                            classifiers.append(
                                {
                                    "component_id": int(cls_meta.unique_component_id),
                                    "class_id": int(lbl_info.result_class_id),
                                    "label": str(lbl_info.result_label or ""),
                                    "confidence": float(lbl_info.result_prob),
                                }
                            )
                        except StopIteration:
                            break
                        l_lbl = l_lbl.next
                    l_cls = l_cls.next

                obj_label = str(getattr(obj_meta, "obj_label", "") or "")
                raw_objs.append(
                    {
                        "class_id": int(obj_meta.class_id),
                        "label": obj_label,
                        "confidence": float(obj_meta.confidence),
                        "tracking_id": int(obj_meta.object_id),
                        "left": float(rect.left),
                        "top": float(rect.top),
                        "width": float(rect.width),
                        "height": float(rect.height),
                        "classifiers": classifiers,
                    }
                )
                l_obj = l_obj.next

            raw_frames.append(
                {
                    "source_id": int(frame_meta.source_id),
                    "frame_number": int(frame_meta.frame_num),
                    "pts_ns": int(frame_meta.buf_pts),
                    "width": fw,
                    "height": fh,
                    "fps": fps,
                    "objects": raw_objs,
                }
            )
            l_frame = l_frame.next

        return normalize_raw_batch(
            raw_frames,
            pipeline_id=self.pipeline_id,
            source_id_to_camera=self.source_id_to_camera,
            labels=self.labels,
            runtime_mode="deepstream",
        )

    def apply_overlays_to_gst_buffer(
        self,
        gst_buffer: Any,
        overlays_by_source: Mapping[int, Sequence[OverlayInstruction]],
    ) -> None:
        """Write OverlayInstructions into NvDsDisplayMeta before nvdsosd renders."""
        import pyds  # type: ignore

        batch_meta = pyds.gst_buffer_get_nvds_batch_meta(hash(gst_buffer))
        if batch_meta is None:
            return

        l_frame = batch_meta.frame_meta_list
        while l_frame is not None:
            try:
                frame_meta = pyds.NvDsFrameMeta.cast(l_frame.data)
            except StopIteration:
                break

            instructions = overlays_by_source.get(int(frame_meta.source_id))
            if instructions:
                fw = int(getattr(frame_meta, "source_frame_width", 0) or self.mux_width)
                fh = int(getattr(frame_meta, "source_frame_height", 0) or self.mux_height)
                display_meta = pyds.nvds_acquire_display_meta_from_pool(batch_meta)
                rect_idx = 0
                text_idx = 0
                line_idx = 0
                for inst in instructions:
                    r, g, b, a = _hex_to_rgba(inst.color)
                    if inst.kind == "rect" and inst.rect and rect_idx < 16:
                        rx, ry, rw, rh = inst.rect
                        rp = display_meta.rect_params[rect_idx]
                        rp.left = rx * fw
                        rp.top = ry * fh
                        rp.width = rw * fw
                        rp.height = rh * fh
                        rp.border_width = inst.thickness
                        rp.border_color.set(r, g, b, a)
                        rect_idx += 1
                    elif inst.kind == "line" and len(inst.points) >= 2 and line_idx < 16:
                        lp = display_meta.line_params[line_idx]
                        lp.x1 = int(inst.points[0][0] * fw)
                        lp.y1 = int(inst.points[0][1] * fh)
                        lp.x2 = int(inst.points[1][0] * fw)
                        lp.y2 = int(inst.points[1][1] * fh)
                        lp.line_width = inst.thickness
                        lp.line_color.set(r, g, b, a)
                        line_idx += 1
                    elif inst.kind == "text" and inst.text and text_idx < 16:
                        tx, ty = inst.position or (0.02, 0.05)
                        tp = display_meta.text_params[text_idx]
                        tp.display_text = inst.text
                        tp.x_offset = int(tx * fw)
                        tp.y_offset = int(ty * fh)
                        tp.font_params.font_name = "Serif"
                        tp.font_params.font_size = 12
                        tp.font_params.font_color.set(r, g, b, a)
                        tp.set_bg_clr = 1
                        tp.text_bg_clr.set(0.05, 0.08, 0.12, 0.75)
                        text_idx += 1
                display_meta.num_rects = rect_idx
                display_meta.num_labels = text_idx
                display_meta.num_lines = line_idx
                pyds.nvds_add_display_meta_to_frame(frame_meta, display_meta)
            l_frame = l_frame.next
