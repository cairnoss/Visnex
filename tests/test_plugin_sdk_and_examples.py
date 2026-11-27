"""Tests for Plugin SDK, Manifest validation (all 13 parameter types), and all 9 example plugins."""

from datetime import datetime, timezone
from pathlib import Path
import time

from engine.plugins.loader import PluginLoader
from plugin_sdk.manifest import ParameterType, PluginManifest, validate_config_against_manifest
from plugin_sdk.models import BoundingBox, FrameMetadata, LogicContext, ObjectMetadata, ROIRegion, VirtualLine


EXPECTED_PLUGINS = [
    "people_counting",
    "crowd_detection",
    "intrusion_detection",
    "line_crossing",
    "loitering_detection",
    "vehicle_counting",
    "object_dwell_time",
    "custom_event_generation",
    "advanced_raw_probe",
]


def _make_frame(frame_num: int = 1, cam: str = "cam_01") -> FrameMetadata:
    return FrameMetadata(
        camera_id=cam,
        source_id=0,
        pipeline_id="pl_test",
        frame_number=frame_num,
        timestamp=datetime.now(timezone.utc),
        pts_ns=frame_num * 33_000_000,
        width=1000,
        height=1000,
        fps=30.0,
        runtime_mode="simulation",
    )


def _make_obj(label: str, tid: int, cx: float, cy: float, conf: float = 0.9) -> ObjectMetadata:
    w, h = 100.0, 200.0
    left = cx * 1000.0 - w / 2.0
    top = cy * 1000.0 - h / 2.0
    return ObjectMetadata(
        class_id=0,
        label=label,
        confidence=conf,
        tracking_id=tid,
        bbox=BoundingBox.from_pixels(left, top, w, h, 1000, 1000),
    )


def test_all_9_example_plugins_load_and_validate_manifests():
    loader = PluginLoader()
    for pid in EXPECTED_PLUGINS:
        pdir = Path("example_plugins") / pid
        assert (pdir / "manifest.json").exists(), f"Missing manifest for {pid}"
        assert (pdir / "example_config.json").exists(), f"Missing example_config for {pid}"
        assert (pdir / "README.md").exists(), f"Missing README for {pid}"
        loaded = loader.load_from_directory(pdir)
        assert loaded.manifest.id == pid


def test_manifest_supports_all_13_parameter_types():
    manifest = PluginManifest.model_validate(
        {
            "id": "all_params_test",
            "name": "All Params",
            "version": "1.0.0",
            "api_version": "1.0",
            "entrypoint": "mod.py",
            "parameters": {
                "p_str": {"type": "string", "default": "abc"},
                "p_int": {"type": "integer", "default": 5, "min": 1, "max": 10},
                "p_float": {"type": "float", "default": 0.5, "min": 0.0, "max": 1.0},
                "p_bool": {"type": "boolean", "default": True},
                "p_drop": {"type": "dropdown", "default": "a", "options": ["a", "b"]},
                "p_multi": {"type": "multi_select", "default": ["x"], "options": ["x", "y"]},
                "p_poly": {"type": "polygon", "default": "zone_1"},
                "p_line": {"type": "line", "default": "line_1"},
                "p_dur": {"type": "duration", "default": 10.0, "min": 0},
                "p_cls": {"type": "object_class", "default": ["person"]},
                "p_cam": {"type": "camera", "default": "cam_01"},
                "p_color": {"type": "color", "default": "#76B900"},
                "p_sched": {"type": "schedule", "default": {"days": ["mon"], "start": "08:00", "end": "18:00"}},
            },
        }
    )
    assert len(manifest.parameters) == 13
    resolved = validate_config_against_manifest(manifest, {"p_int": 8, "p_color": "#FF00AA"})
    assert resolved["p_int"] == 8
    assert resolved["p_color"] == "#FF00AA"
    assert ParameterType.SCHEDULE.value == "schedule"


def test_people_crowd_intrusion_line_vehicle_loitering_dwell_custom_behavior(monkeypatch):
    loader = PluginLoader()
    roi = ROIRegion(
        id="zone_1",
        name="Restricted Zone",
        roi_type="restricted_zone",
        points=[(0.2, 0.2), (0.8, 0.2), (0.8, 0.8), (0.2, 0.8)],
    )
    line = VirtualLine(id="line_1", name="Gate Line", start=(0.5, 0.0), end=(0.5, 1.0))

    # 1. People counting
    pc_loaded = loader.load_from_directory(Path("example_plugins/people_counting"))
    pc_ctx = LogicContext("cam_01", "pl_1", "people_counting", rois=[roi])
    pc = loader.instantiate(pc_loaded, {"emit_interval_frames": 1}, pc_ctx)
    pc.on_start()
    evs = pc.process(_make_frame(1), [_make_obj("person", 1, 0.5, 0.4), _make_obj("person", 2, 0.6, 0.4)])
    assert len(evs) == 1 and evs[0].metadata["active_count"] == 2 and evs[0].metadata["unique_total"] == 2

    # 2. Crowd detection
    cd_loaded = loader.load_from_directory(Path("example_plugins/crowd_detection"))
    cd_ctx = LogicContext("cam_01", "pl_1", "crowd_detection", rois=[roi])
    cd = loader.instantiate(cd_loaded, {"threshold": 2, "alert_cooldown": 0.0}, cd_ctx)
    cd.on_start()
    evs = cd.process(_make_frame(1), [_make_obj("person", 1, 0.5, 0.5), _make_obj("person", 2, 0.55, 0.55)])
    assert len(evs) == 1 and evs[0].event_type == "crowd_detected"

    # 3. Intrusion detection
    id_loaded = loader.load_from_directory(Path("example_plugins/intrusion_detection"))
    id_ctx = LogicContext("cam_01", "pl_1", "intrusion_detection", rois=[roi])
    intr = loader.instantiate(id_loaded, {"target_classes": ["person"], "alert_cooldown": 0.0}, id_ctx)
    intr.on_start()
    evs = intr.process(_make_frame(1), [_make_obj("person", 3, 0.5, 0.4)])
    assert len(evs) == 1 and evs[0].event_type == "intrusion_detected"

    # 4. Line crossing
    lc_loaded = loader.load_from_directory(Path("example_plugins/line_crossing"))
    lc_ctx = LogicContext("cam_01", "pl_1", "line_crossing", lines=[line])
    lc = loader.instantiate(lc_loaded, {"target_classes": ["person"]}, lc_ctx)
    lc.on_start()
    assert lc.process(_make_frame(1), [_make_obj("person", 4, 0.4, 0.5)]) == []
    evs = lc.process(_make_frame(2), [_make_obj("person", 4, 0.6, 0.5)])
    assert len(evs) == 1 and evs[0].event_type == "line_crossed"

    # 5. Loitering & Dwell time (advance monotonic clock cleanly)
    fake_now = [100.0]
    monkeypatch.setattr(time, "monotonic", lambda: fake_now[0])

    lt_loaded = loader.load_from_directory(Path("example_plugins/loitering_detection"))
    lt_ctx = LogicContext("cam_01", "pl_1", "loitering_detection", rois=[roi])
    lt = loader.instantiate(lt_loaded, {"max_dwell_seconds": 5.0, "alert_cooldown": 10.0}, lt_ctx)
    lt.on_start()
    lt.process(_make_frame(1), [_make_obj("person", 5, 0.5, 0.4)])
    fake_now[0] = 106.0
    evs = lt.process(_make_frame(2), [_make_obj("person", 5, 0.5, 0.4)])
    assert len(evs) == 1 and evs[0].event_type == "loitering_detected"

    dw_loaded = loader.load_from_directory(Path("example_plugins/object_dwell_time"))
    dw_ctx = LogicContext("cam_01", "pl_1", "object_dwell_time", rois=[roi])
    dw = loader.instantiate(dw_loaded, {"alert_threshold_sec": 5.0}, dw_ctx)
    dw.on_start()
    dw.process(_make_frame(1), [_make_obj("car", 6, 0.5, 0.4)])
    fake_now[0] = 112.0
    evs = dw.process(_make_frame(2), [_make_obj("car", 6, 0.5, 0.4)])
    assert any(e.event_type == "dwell_threshold_exceeded" for e in evs)

    # 6. Vehicle counting
    vc_loaded = loader.load_from_directory(Path("example_plugins/vehicle_counting"))
    vc_ctx = LogicContext("cam_01", "pl_1", "vehicle_counting", lines=[line])
    vc = loader.instantiate(vc_loaded, {"line_id": "line_1"}, vc_ctx)
    vc.on_start()
    vc.process(_make_frame(1), [_make_obj("car", 9, 0.4, 0.5)])
    evs = vc.process(_make_frame(2), [_make_obj("car", 9, 0.6, 0.5)])
    assert len(evs) == 1 and evs[0].event_type == "vehicle_counted"

    # 7. Custom event generation
    ce_loaded = loader.load_from_directory(Path("example_plugins/custom_event_generation"))
    ce_ctx = LogicContext("cam_01", "pl_1", "custom_event_generation")
    ce = loader.instantiate(ce_loaded, {"event_type": "forklift_alert", "match_class": "forklift", "cooldown_seconds": 0}, ce_ctx)
    ce.on_start()
    evs = ce.process(_make_frame(1), [_make_obj("forklift", 10, 0.5, 0.5)])
    assert len(evs) == 1 and evs[0].event_type == "forklift_alert"
