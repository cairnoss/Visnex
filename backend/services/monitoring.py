"""Real host/GPU telemetry (psutil + NVML) and Prometheus metrics exporter."""

from __future__ import annotations

import ctypes
from pathlib import Path
import time
from collections import deque
from datetime import datetime, timezone
from typing import Any

import psutil
from prometheus_client import CollectorRegistry, Gauge, generate_latest


def _load_pynvml_wsl_fallback(pynvml_mod: Any) -> bool:
    """Load NVIDIA WSL2 host-mounted libnvidia-ml.so.1 when /usr/lib/x86_64-linux-gnu contains a 0-byte stub."""
    drivers_root = Path("/usr/lib/wsl/drivers")
    if not drivers_root.is_dir():
        return False
    candidates = [
        p
        for p in sorted(drivers_root.glob("*/libnvidia-ml.so.1"))
        if p.is_file() and p.stat().st_size > 0
    ]
    if not candidates:
        return False

    dxcore = Path("/usr/lib/wsl/lib/libdxcore.so")
    if dxcore.is_file():
        try:
            ctypes.CDLL(str(dxcore), mode=ctypes.RTLD_GLOBAL)
        except OSError:
            pass

    pynvml_mod.nvmlLib = ctypes.CDLL(str(candidates[0]))
    return True


class TelemetryCollector:
    """Collects genuine CPU, RAM, disk, and NVIDIA NVML GPU metrics + worker FPS."""

    def __init__(self, runtime_mode: str) -> None:
        self.runtime_mode = runtime_mode
        self.started_at = time.monotonic()
        self.history: deque[dict[str, Any]] = deque(maxlen=120)

        self.registry = CollectorRegistry()
        self.g_cpu = Gauge("deepstream_studio_cpu_percent", "Host CPU utilization percent", ["runtime_mode"], registry=self.registry)
        self.g_ram = Gauge("deepstream_studio_ram_percent", "Host RAM utilization percent", ["runtime_mode"], registry=self.registry)
        self.g_gpu_util = Gauge("deepstream_studio_gpu_utilization_percent", "NVIDIA GPU utilization percent", ["gpu_index", "gpu_name", "runtime_mode"], registry=self.registry)
        self.g_gpu_mem_used = Gauge("deepstream_studio_gpu_memory_used_mb", "NVIDIA GPU used memory MB", ["gpu_index", "gpu_name", "runtime_mode"], registry=self.registry)
        self.g_gpu_mem_total = Gauge("deepstream_studio_gpu_memory_total_mb", "NVIDIA GPU total memory MB", ["gpu_index", "gpu_name", "runtime_mode"], registry=self.registry)
        self.g_pipeline_fps = Gauge("deepstream_studio_pipeline_fps", "Pipeline processing FPS", ["pipeline_id", "runtime_mode"], registry=self.registry)
        self.g_active_pipelines = Gauge("deepstream_studio_active_pipelines", "Active running pipeline count", ["runtime_mode"], registry=self.registry)

    @staticmethod
    def read_gpus() -> list[dict[str, Any]]:
        gpus: list[dict[str, Any]] = []
        try:
            import pynvml  # type: ignore

            try:
                pynvml.nvmlInit()
            except Exception:
                if not _load_pynvml_wsl_fallback(pynvml):
                    raise
                pynvml.nvmlInit()

            try:
                count = pynvml.nvmlDeviceGetCount()
                for idx in range(count):
                    handle = pynvml.nvmlDeviceGetHandleByIndex(idx)
                    name = pynvml.nvmlDeviceGetName(handle)
                    if isinstance(name, bytes):
                        name = name.decode("utf-8", errors="ignore")

                    try:
                        util_rates = pynvml.nvmlDeviceGetUtilizationRates(handle)
                        util_pct = int(util_rates.gpu)
                    except Exception:
                        util_pct = 0

                    try:
                        mem = pynvml.nvmlDeviceGetMemoryInfo(handle)
                        mem_used_mb = round(mem.used / (1024 * 1024), 1)
                        mem_total_mb = round(mem.total / (1024 * 1024), 1)
                        mem_pct = round((mem.used / max(1, mem.total)) * 100.0, 1)
                    except Exception:
                        mem_used_mb = 0.0
                        mem_total_mb = 0.0
                        mem_pct = 0.0

                    try:
                        temp = pynvml.nvmlDeviceGetTemperature(handle, pynvml.NVML_TEMPERATURE_GPU)
                    except Exception:
                        temp = None

                    gpus.append(
                        {
                            "index": idx,
                            "name": name,
                            "utilization_percent": util_pct,
                            "memory_used_mb": mem_used_mb,
                            "memory_total_mb": mem_total_mb,
                            "memory_percent": mem_pct,
                            "temperature_c": temp,
                        }
                    )
            finally:
                pynvml.nvmlShutdown()
        except Exception:
            pass
        return gpus

    def collect_snapshot(self, worker_metrics: list[dict[str, Any]]) -> dict[str, Any]:
        cpu_pct = round(psutil.cpu_percent(interval=None), 1)
        vm = psutil.virtual_memory()
        ram_pct = round(vm.percent, 1)
        ram_used_mb = round(vm.used / (1024 * 1024), 1)
        ram_total_mb = round(vm.total / (1024 * 1024), 1)
        gpus = self.read_gpus()

        agg_fps = round(sum(float(w.get("fps", 0.0)) for w in worker_metrics), 2)
        active_count = sum(1 for w in worker_metrics if w.get("status") == "running")

        self.g_cpu.labels(runtime_mode=self.runtime_mode).set(cpu_pct)
        self.g_ram.labels(runtime_mode=self.runtime_mode).set(ram_pct)
        self.g_active_pipelines.labels(runtime_mode=self.runtime_mode).set(active_count)

        for g in gpus:
            idx_s = str(g["index"])
            self.g_gpu_util.labels(gpu_index=idx_s, gpu_name=g["name"], runtime_mode=self.runtime_mode).set(g["utilization_percent"])
            self.g_gpu_mem_used.labels(gpu_index=idx_s, gpu_name=g["name"], runtime_mode=self.runtime_mode).set(g["memory_used_mb"])
            self.g_gpu_mem_total.labels(gpu_index=idx_s, gpu_name=g["name"], runtime_mode=self.runtime_mode).set(g["memory_total_mb"])

        for w in worker_metrics:
            self.g_pipeline_fps.labels(pipeline_id=w.get("pipeline_id", "unknown"), runtime_mode=self.runtime_mode).set(
                float(w.get("fps", 0.0))
            )

        snap = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "runtime_mode": self.runtime_mode,
            "uptime_seconds": round(time.monotonic() - self.started_at, 1),
            "cpu_percent": cpu_pct,
            "ram_percent": ram_pct,
            "ram_used_mb": ram_used_mb,
            "ram_total_mb": ram_total_mb,
            "gpu_available": len(gpus) > 0,
            "gpus": gpus,
            "aggregate_fps": agg_fps,
            "active_pipelines": active_count,
            "workers": worker_metrics,
        }
        self.history.append(snap)
        return snap

    def prometheus_bytes(self) -> bytes:
        return generate_latest(self.registry)
