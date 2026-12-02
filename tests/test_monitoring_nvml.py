"""Tests for TelemetryCollector NVML WSL2 fallback and partial-metric resilience."""

from __future__ import annotations

import sys
from types import SimpleNamespace

import backend.services.monitoring as mon_mod
from backend.services.monitoring import TelemetryCollector


def test_read_gpus_retries_with_wsl_fallback_and_handles_partial_errors(monkeypatch):
    calls = {"init": 0, "shutdown": 0}

    class FakePynvml:
        NVML_TEMPERATURE_GPU = 0

        @staticmethod
        def nvmlInit():
            calls["init"] += 1
            if calls["init"] == 1:
                raise RuntimeError("Shared library not found")

        @staticmethod
        def nvmlShutdown():
            calls["shutdown"] += 1

        @staticmethod
        def nvmlDeviceGetCount():
            return 2

        @staticmethod
        def nvmlDeviceGetHandleByIndex(idx: int):
            return idx

        @staticmethod
        def nvmlDeviceGetName(handle: int):
            return b"NVIDIA GeForce RTX 5050" if handle == 0 else "NVIDIA L4"

        @staticmethod
        def nvmlDeviceGetUtilizationRates(handle: int):
            if handle == 1:
                raise RuntimeError("Not supported")
            return SimpleNamespace(gpu=42)

        @staticmethod
        def nvmlDeviceGetMemoryInfo(handle: int):
            return SimpleNamespace(used=1024 * 1024 * 1500, total=1024 * 1024 * 8192)

        @staticmethod
        def nvmlDeviceGetTemperature(handle: int, _sensor: int):
            if handle == 1:
                raise RuntimeError("Temp unavailable")
            return 55

    monkeypatch.setitem(sys.modules, "pynvml", FakePynvml)
    monkeypatch.setattr(mon_mod, "_load_pynvml_wsl_fallback", lambda _mod: True)

    gpus = TelemetryCollector.read_gpus()
    assert calls["init"] == 2
    assert calls["shutdown"] == 1
    assert len(gpus) == 2

    assert gpus[0] == {
        "index": 0,
        "name": "NVIDIA GeForce RTX 5050",
        "utilization_percent": 42,
        "memory_used_mb": 1500.0,
        "memory_total_mb": 8192.0,
        "memory_percent": 18.3,
        "temperature_c": 55,
    }
    assert gpus[1]["name"] == "NVIDIA L4"
    assert gpus[1]["utilization_percent"] == 0
    assert gpus[1]["temperature_c"] is None
