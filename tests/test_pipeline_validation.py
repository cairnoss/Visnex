"""Tests for pipeline configuration validation and shared-inference compilation."""

import yaml
from pathlib import Path

from engine.pipeline.compiler import PipelineCompiler
from engine.pipeline.validator import PipelineValidator
from engine.schemas import AttachmentPoint, PipelineConfig


def test_single_camera_example_valid():
    data = Path("example_pipelines/single_camera_detection.json").read_text(encoding="utf-8")
    cfg = PipelineConfig.model_validate_json(data)
    res = PipelineValidator().validate(cfg)
    assert res.valid, res.errors


def test_multi_camera_yaml_example_valid():
    data = yaml.safe_load(
        Path("example_pipelines/multi_camera_shared_inference.yaml").read_text(encoding="utf-8")
    )
    cfg = PipelineConfig.model_validate(data)
    res = PipelineValidator().validate(cfg)
    assert res.valid, res.errors


def test_rejects_cycle_and_shell_injection():
    cfg = PipelineConfig.model_validate(
        {
            "pipeline_id": "bad_pipe",
            "name": "Bad Pipe",
            "nodes": [
                {"id": "cam1", "type": "rtsp_camera", "config": {"rtsp_url": "rtsp://host/stream;rm -rf /"}},
                {"id": "mux", "type": "streammux", "config": {}},
                {"id": "out", "type": "live_preview", "config": {}},
            ],
            "edges": [
                {"id": "e1", "source": "cam1", "target": "mux"},
                {"id": "e2", "source": "mux", "target": "mux"},
                {"id": "e3", "source": "mux", "target": "out"},
            ],
        }
    )
    res = PipelineValidator().validate(cfg)
    assert not res.valid
    assert any("shell metacharacters" in e for e in res.errors)
    assert any("self-loop" in e or "cycle" in e for e in res.errors)


def test_rejects_unapproved_mode_b_probe_and_native_plugin():
    cfg = PipelineConfig.model_validate(
        {
            "pipeline_id": "probe_pipe",
            "name": "Probe Gate",
            "nodes": [
                {"id": "cam1", "type": "rtsp_camera", "config": {"camera_id": "cam_01"}},
                {
                    "id": "p1",
                    "type": "custom_probe",
                    "config": {"logic_id": "raw_probe_1", "attach_point": AttachmentPoint.POST_TRACKER.value},
                },
                {"id": "np1", "type": "native_plugin", "config": {"gst_element_name": "my_custom_filter"}},
                {"id": "out", "type": "live_preview", "config": {}},
            ],
            "edges": [
                {"id": "e1", "source": "cam1", "target": "p1"},
                {"id": "e2", "source": "p1", "target": "np1"},
                {"id": "e3", "source": "np1", "target": "out"},
            ],
        }
    )
    res = PipelineValidator().validate(
        cfg,
        approved_probe_ids=set(),
        approved_native_plugins=set(),
        require_approvals=True,
    )
    assert not res.valid
    assert any("administrator-approved" in e for e in res.errors)


def test_shared_inference_deduplication_in_compiler():
    cfg = PipelineConfig.model_validate(
        {
            "pipeline_id": "dedup_pipe",
            "name": "Dedup",
            "nodes": [
                {"id": "cam1", "type": "rtsp_camera", "config": {"camera_id": "cam_01"}},
                {"id": "cam2", "type": "rtsp_camera", "config": {"camera_id": "cam_02"}},
                {"id": "mux", "type": "streammux", "config": {}},
                {"id": "det1", "type": "object_detector", "config": {"model_id": "yolo_v8"}},
                {"id": "det2", "type": "object_detector", "config": {"model_id": "yolo_v8"}},
                {"id": "trk", "type": "tracker", "config": {"tracker_type": "NvDCF"}},
                {"id": "out", "type": "live_preview", "config": {}},
            ],
            "edges": [
                {"id": "e1", "source": "cam1", "target": "mux"},
                {"id": "e2", "source": "cam2", "target": "mux"},
                {"id": "e3", "source": "mux", "target": "det1"},
                {"id": "e4", "source": "det1", "target": "det2"},
                {"id": "e5", "source": "det2", "target": "trk"},
                {"id": "e6", "source": "trk", "target": "out"},
            ],
        }
    )
    plan = PipelineCompiler().compile(
        cfg,
        camera_logic_assignments={
            "cam_01": [{"logic_id": "people_counting", "parameters": {"min_confidence": 0.5}}],
            "cam_02": [{"logic_id": "crowd_detection", "parameters": {"threshold": 4}}],
        },
    )
    assert len(plan.inference_stages) == 1
    assert plan.deduplicated_inference_count == 1
    assert plan.batch_size == 2
    assert len(plan.logic_consumers) == 2


def test_compiler_clamps_batch_size_to_actual_source_count():
    cfg = PipelineConfig.model_validate(
        {
            "pipeline_id": "clamped_pipe",
            "name": "Clamped",
            "settings": {"batch_size": 4},
            "nodes": [
                {"id": "cam1", "type": "rtsp_camera", "config": {"camera_id": "cam_01"}},
                {"id": "mux", "type": "streammux", "config": {"batch_size": 4}},
                {"id": "det1", "type": "object_detector", "config": {"model_id": "deepstream_trafficcamnet", "batch_size": 4}},
                {"id": "out", "type": "live_preview", "config": {}},
            ],
            "edges": [
                {"id": "e1", "source": "cam1", "target": "mux"},
                {"id": "e2", "source": "mux", "target": "det1"},
                {"id": "e3", "source": "det1", "target": "out"},
            ],
        }
    )
    plan = PipelineCompiler().compile(cfg)
    assert plan.batch_size == 1
    assert plan.inference_stages[0].batch_size == 1
