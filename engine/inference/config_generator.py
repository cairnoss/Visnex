"""Generates DeepStream nvinfer INI configuration files from model metadata."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional


PRECISION_TO_NETWORK_MODE = {
    "fp32": 0,
    "int8": 1,
    "fp16": 2,
}

MODEL_TYPE_TO_NETWORK_TYPE = {
    "detection": 0,
    "classification": 1,
    "segmentation": 2,
}


@dataclass
class NvInferConfigSpec:
    gie_unique_id: int = 1
    role: str = "primary"  # primary | secondary
    model_type: str = "detection"  # detection | classification | segmentation
    onnx_file: Optional[str] = None
    model_engine_file: Optional[str] = None
    labelfile_path: Optional[str] = None
    int8_calib_file: Optional[str] = None
    batch_size: int = 1
    interval: int = 0
    precision: str = "fp16"  # fp32 | fp16 | int8
    infer_dims: str = "3;640;640"  # C;H;W
    net_scale_factor: float = 0.0039215697906911373  # 1/255
    offsets: Optional[str] = None
    model_color_format: int = 0  # 0=RGB, 1=BGR, 2=GRAY
    num_detected_classes: int = 80
    confidence_threshold: float = 0.4
    nms_iou_threshold: float = 0.45
    cluster_mode: int = 2  # 2=NMS, 4=No clustering
    operate_on_gie_id: int = 1
    operate_on_class_ids: Optional[str] = None
    classifier_threshold: float = 0.5
    custom_lib_path: Optional[str] = None
    parse_bbox_func_name: Optional[str] = None
    parse_classifier_func_name: Optional[str] = None
    extra_properties: dict[str, str] = field(default_factory=dict)


def generate_nvinfer_config(spec: NvInferConfigSpec) -> str:
    """Render a valid DeepStream 7.1/8.0 nvinfer INI configuration string."""
    network_mode = PRECISION_TO_NETWORK_MODE.get(spec.precision.lower(), 2)
    network_type = MODEL_TYPE_TO_NETWORK_TYPE.get(spec.model_type.lower(), 0)
    process_mode = 2 if spec.role == "secondary" else 1

    lines = [
        "[property]",
        "gpu-id=0",
        f"net-scale-factor={spec.net_scale_factor}",
        f"model-color-format={spec.model_color_format}",
        f"batch-size={max(1, spec.batch_size)}",
        f"network-mode={network_mode}",
        f"network-type={network_type}",
        f"process-mode={process_mode}",
        f"gie-unique-id={spec.gie_unique_id}",
        f"interval={max(0, spec.interval)}",
        f"infer-dims={spec.infer_dims}",
        f"cluster-mode={spec.cluster_mode}",
    ]

    if spec.offsets:
        lines.append(f"offsets={spec.offsets}")
    if spec.onnx_file:
        lines.append(f"onnx-file={spec.onnx_file}")
    if spec.model_engine_file:
        lines.append(f"model-engine-file={spec.model_engine_file}")
    if spec.labelfile_path:
        lines.append(f"labelfile-path={spec.labelfile_path}")
    if spec.int8_calib_file and network_mode == 1:
        lines.append(f"int8-calib-file={spec.int8_calib_file}")

    if spec.model_type == "detection":
        lines.append(f"num-detected-classes={spec.num_detected_classes}")
    if spec.role == "secondary":
        lines.append(f"operate-on-gie-id={spec.operate_on_gie_id}")
        if spec.operate_on_class_ids:
            lines.append(f"operate-on-class-ids={spec.operate_on_class_ids}")
        lines.append(f"classifier-threshold={spec.classifier_threshold}")

    if spec.custom_lib_path:
        lines.append(f"custom-lib-path={spec.custom_lib_path}")
    if spec.parse_bbox_func_name:
        lines.append(f"parse-bbox-func-name={spec.parse_bbox_func_name}")
    if spec.parse_classifier_func_name:
        lines.append(f"parse-classifier-func-name={spec.parse_classifier_func_name}")

    for k, v in spec.extra_properties.items():
        lines.append(f"{k}={v}")

    if spec.model_type == "detection":
        lines.extend(
            [
                "",
                "[class-attrs-all]",
                f"pre-cluster-threshold={spec.confidence_threshold}",
                f"nms-iou-threshold={spec.nms_iou_threshold}",
                "topk=300",
            ]
        )

    return "\n".join(lines) + "\n"


def write_nvinfer_config(spec: NvInferConfigSpec, output_path: Path) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(generate_nvinfer_config(spec), encoding="utf-8")
    return output_path
