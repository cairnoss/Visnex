"""Tests for multi-module per-camera execution, bounded queue backpressure, sandbox, and probe manager."""

from datetime import datetime, timezone
from pathlib import Path
import pytest

from engine.plugins.loader import PluginLoader
from engine.plugins.runner import AsyncLogicDispatcher
from engine.probes.manager import ProbeManager
from plugin_sdk.models import BoundingBox, FrameMetadata, ObjectMetadata, ROIRegion


class _FakePad:
    def __init__(self) -> None:
        self.probes: dict[int, object] = {}
        self.next_id = 1

    def add_probe(self, _ptype, cb, _udata):
        pid = self.next_id
        self.next_id += 1
        self.probes[pid] = cb
        return pid

    def remove_probe(self, pid: int) -> None:
        self.probes.pop(pid, None)


def test_multiple_logic_modules_per_camera_and_hot_config_reload():
    loader = PluginLoader()
    pc = loader.load_from_directory(Path("example_plugins/people_counting"))
    cd = loader.load_from_directory(Path("example_plugins/crowd_detection"))

    emitted = []
    dispatcher = AsyncLogicDispatcher("pl_multi", on_events=lambda evs: emitted.extend(evs))
    roi = ROIRegion(id="r1", name="Lobby", roi_type="polygon", points=[(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)])
    dispatcher.register_module(camera_id="cam_01", loaded=pc, raw_config={"emit_interval_frames": 1}, rois=[roi])
    dispatcher.register_module(camera_id="cam_01", loaded=cd, raw_config={"threshold": 2, "alert_cooldown": 0.0}, rois=[roi])

    frame = FrameMetadata("cam_01", 0, "pl_multi", 1, datetime.now(timezone.utc), 0, 1000, 1000)
    objs = [
        ObjectMetadata(0, "person", 0.9, 1, BoundingBox.from_pixels(100, 100, 50, 100, 1000, 1000)),
        ObjectMetadata(0, "person", 0.9, 2, BoundingBox.from_pixels(200, 100, 50, 100, 1000, 1000)),
    ]
    evs, overlays = dispatcher.process_sync(frame, objs)
    types = {e.event_type for e in evs}
    assert "people_count_update" in types
    assert "crowd_detected" in types
    assert len(overlays) >= 2

    # Hot-disable crowd_detection
    assert dispatcher.update_module_config("cam_01", "crowd_detection", {"threshold": 2}, enabled=False)
    evs2, _ = dispatcher.process_sync(frame, objs)
    assert all(e.event_type != "crowd_detected" for e in evs2)
    dispatcher.stop()


def test_backpressure_drop_newest_policy():
    dispatcher = AsyncLogicDispatcher("pl_bp", max_queue_size=2, backpressure_policy="drop_newest")
    frame = FrameMetadata("cam_01", 0, "pl_bp", 1, datetime.now(timezone.utc), 0, 640, 360)
    assert dispatcher.submit(frame, []) is True
    assert dispatcher.submit(frame, []) is True
    assert dispatcher.submit(frame, []) is False
    assert dispatcher.get_metrics()["dropped_frames"] == 1


def test_probe_manager_requires_admin_approval():
    loader = PluginLoader()
    loaded = loader.load_from_directory(Path("example_plugins/advanced_raw_probe"))
    inst = loaded.plugin_class({"annotate_osd": True}, None)
    pm = ProbeManager()
    pad = _FakePad()

    with pytest.raises(PermissionError):
        pm.attach_probe(
            probe_id="advanced_raw_probe",
            attach_point="post_tracker",
            pad=pad,
            probe_instance=inst,
            context=None,
            approved=False,
        )

    rec = pm.attach_probe(
        probe_id="advanced_raw_probe",
        attach_point="post_tracker",
        pad=pad,
        probe_instance=inst,
        context=None,
        approved=True,
    )
    assert rec.gst_probe_id == 1
    assert len(pad.probes) == 1
    pm.detach_all()
    assert len(pad.probes) == 0


def test_sandbox_logic_runner_executes_in_child_process():
    loader = PluginLoader()
    pc = loader.load_from_directory(Path("example_plugins/people_counting"))
    dispatcher = AsyncLogicDispatcher("pl_sb")
    dispatcher.register_module(
        camera_id="cam_01",
        loaded=pc,
        raw_config={"emit_interval_frames": 1},
        sandboxed=True,
    )
    frame = FrameMetadata("cam_01", 0, "pl_sb", 1, datetime.now(timezone.utc), 0, 1000, 1000)
    objs = [ObjectMetadata(0, "person", 0.95, 11, BoundingBox.from_pixels(200, 200, 80, 160, 1000, 1000))]
    evs, overlays = dispatcher.process_sync(frame, objs)
    dispatcher.stop()
    assert len(evs) == 1
    assert evs[0].metadata["active_count"] == 1
    assert len(overlays) >= 1
