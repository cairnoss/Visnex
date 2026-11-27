"""Hardware-dependent GPU & NVIDIA DeepStream SDK integration tests.

Automatically skipped on non-DeepStream hosts (e.g., Windows dev or CPU CI).
Run inside nvcr.io/nvidia/deepstream:8.0-triton-multiarch with `--gpus all`.
"""

from __future__ import annotations

import pytest

from engine.pipeline.builder import DeepStreamPipelineBuilder, DeepStreamUnavailableError
from engine.pipeline.compiler import PipelineCompiler
from engine.schemas import PipelineConfig


@pytest.mark.gpu
def test_deepstream_gstreamer_elements_and_pyds_available():
    try:
        availability = DeepStreamPipelineBuilder.check_available_elements()
    except DeepStreamUnavailableError as exc:
        pytest.skip(str(exc))

    pyds = pytest.importorskip("pyds", reason="pyds DeepStream Python bindings not installed on this host")
    assert hasattr(pyds, "gst_buffer_get_nvds_batch_meta")
    for elem in ("nvurisrcbin", "nvstreammux", "nvinfer", "nvtracker", "nvvideoconvert", "nvdsosd"):
        assert availability.get(elem) is True, f"Required DeepStream element '{elem}' missing"


@pytest.mark.gpu
def test_deepstream_pipeline_builder_constructs_gst_pipeline():
    try:
        DeepStreamPipelineBuilder.check_available_elements(["nvstreammux"])
    except DeepStreamUnavailableError as exc:
        pytest.skip(str(exc))

    cfg = PipelineConfig.model_validate(
        {
            "pipeline_id": "gpu_smoke",
            "name": "GPU Smoke",
            "nodes": [
                {"id": "cam1", "type": "rtsp_camera", "config": {"camera_id": "cam_01", "rtsp_url": "rtsp://127.0.0.1:8554/test"}},
                {"id": "mux", "type": "streammux", "config": {}},
                {"id": "det", "type": "object_detector", "config": {"model_id": "m1"}},
                {"id": "trk", "type": "tracker", "config": {}},
                {"id": "out", "type": "live_preview", "config": {}},
            ],
            "edges": [
                {"id": "e1", "source": "cam1", "target": "mux"},
                {"id": "e2", "source": "mux", "target": "det"},
                {"id": "e3", "source": "det", "target": "trk"},
                {"id": "e4", "source": "trk", "target": "out"},
            ],
        }
    )
    plan = PipelineCompiler().compile(cfg)
    builder = DeepStreamPipelineBuilder(plan)
    gst_pipeline = builder.build()
    assert gst_pipeline is not None
    assert "streammux" in builder.elements
    assert "tracker" in builder.elements
    builder.stop()
