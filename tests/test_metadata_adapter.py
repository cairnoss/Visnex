"""Tests for metadata adapter normalization, inference config, and tracker config."""

from engine.inference.config_generator import NvInferConfigSpec, generate_nvinfer_config
from engine.metadata.adapter import normalize_raw_batch
from engine.tracking.config_builder import write_tracker_config


def test_normalize_raw_batch_extracts_normalized_coordinates_and_classifiers():
    raw = [
        {
            "source_id": 0,
            "frame_number": 42,
            "pts_ns": 1_500_000_000,
            "width": 1920,
            "height": 1080,
            "fps": 29.97,
            "objects": [
                {
                    "class_id": 0,
                    "confidence": 0.92,
                    "tracking_id": 7,
                    "left": 192.0,
                    "top": 108.0,
                    "width": 192.0,
                    "height": 540.0,
                    "classifiers": [
                        {"component_id": 2, "class_id": 1, "label": "helmet", "confidence": 0.88}
                    ],
                }
            ],
        }
    ]
    batch = normalize_raw_batch(
        raw,
        pipeline_id="pl_1",
        source_id_to_camera={0: "cam_north"},
        labels=["person", "car"],
        runtime_mode="deepstream",
    )
    assert len(batch) == 1
    frame, objs = batch[0]
    assert frame.camera_id == "cam_north"
    assert frame.frame_number == 42
    assert len(objs) == 1
    obj = objs[0]
    assert obj.label == "person"
    assert obj.tracking_id == 7
    assert abs(obj.bbox.norm_left - 0.1) < 1e-6
    assert abs(obj.bbox.norm_top - 0.1) < 1e-6
    assert abs(obj.bbox.norm_width - 0.1) < 1e-6
    assert abs(obj.bbox.norm_height - 0.5) < 1e-6
    assert obj.classifiers[0].label == "helmet"


def test_nvinfer_and_tracker_config_generation(tmp_path):
    cfg = generate_nvinfer_config(
        NvInferConfigSpec(
            gie_unique_id=1,
            role="primary",
            model_type="detection",
            onnx_file="/data/models/yolov8n.onnx",
            model_engine_file="/data/engines/yolov8n_fp16.engine",
            labelfile_path="/data/models/labels.txt",
            batch_size=4,
            precision="fp16",
            confidence_threshold=0.45,
        )
    )
    assert "[property]" in cfg
    assert "network-mode=2" in cfg
    assert "batch-size=4" in cfg
    assert "pre-cluster-threshold=0.45" in cfg

    trk_file = write_tracker_config("NvDCF", tmp_path / "tracker.yml")
    assert trk_file.exists()
    assert "VisualTracker" in trk_file.read_text(encoding="utf-8")
