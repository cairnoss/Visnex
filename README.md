# DeepStream Studio

A modular, configuration-driven, self-hosted **NVIDIA DeepStream Video Analytics Platform**. Add RTSP cameras, upload ONNX/TensorRT AI models, upload Python analytics modules or native GStreamer plugins, draw normalized ROIs/lines, compose pipelines visually, and deploy isolated GPU-accelerated worker processes — **without modifying core source code or rebuilding the Docker image**.

> **Version 0.1.0** · Simulation mode has been verified. Linux NVIDIA GPU and container checks are pending in the implementation record. [Version and project details](version.md)

## Quickstart (NVIDIA GPU Host)

```bash
cp .env.example .env
# Edit JWT_SECRET and DEFAULT_ADMIN_PASSWORD in .env
docker compose up -d
```

Open **http://localhost:8080** and sign in (`admin` / `changeme123` by default).

### Optional Docker Compose Profiles
- `--profile postgres` — PostgreSQL 16 database
- `--profile mqtt` — Eclipse Mosquitto MQTT broker
- `--profile kafka` — Redpanda Kafka-compatible event broker
- `--profile webrtc` — MediaMTX WebRTC WHEP gateway
- `--profile monitoring` — Prometheus scraper (`configs/prometheus.yml`)

## Compatibility Matrix Summary
- **Primary Base Image**: `nvcr.io/nvidia/deepstream:8.0-triton-multiarch` (Ubuntu 24.04, CUDA 12.8, TensorRT 10.9 GA, GStreamer 1.24.2, Python 3.12, `pyds v1.2.2` + `numpy==1.26.4`).
- **Supported GPUs**: Turing (SM 7.5), Ampere, Ada Lovelace, Hopper, and Blackwell (RTX 50-series) with NVIDIA Driver `>= 570.x` + NVIDIA Container Toolkit.
- **Legacy Image Option**: `DEEPSTREAM_IMAGE=nvcr.io/nvidia/deepstream:7.1-triton-multiarch` for Turing–Hopper hosts on R560+ drivers.
- Full details: [Compatibility Matrix](docs/COMPATIBILITY_MATRIX.md).

## Architecture & Key Capabilities
- **8-Layer Isolated Architecture**: React/TypeScript UI → FastAPI REST/WebSocket API → SQLAlchemy + Fernet Vault → Pipeline Compiler & Shared-Inference Deduplicator → **Isolated Worker Subprocesses** → GStreamer/DeepStream Runtime → NVIDIA NVDEC/TensorRT/NvDCF/NVENC/NVML → Bounded Async Event Bus.
- **Dynamic Plugin Framework**:
  - **Mode A (`Logic`)**: Receives detached normalized `FrameMetadata` and `ObjectMetadata` without touching GStreamer/C pointers; supports trusted in-worker and isolated `SandboxLogicRunner` child processes.
  - **Mode B (`RawProbe`)**: Administrator-approved native `pyds.NvDsBatchMeta` pad probes attached to stable points (`post_decoder`, `post_streammux`, `pre_inference`, `post_inference`, `post_tracker`, `post_secondary_inference`, `pre_osd`, `post_osd`, `pre_sink`).
- **9 Bundled Example Plugins** (`example_plugins/`): `people_counting`, `crowd_detection`, `intrusion_detection`, `line_crossing`, `loitering_detection`, `vehicle_counting`, `object_dwell_time`, `custom_event_generation`, and `advanced_raw_probe`.

## Local Development / Simulation Mode (Windows / CPU / CI)
When running outside the Linux NVIDIA DeepStream container, set `ENGINE_MODE=simulation`:

```bash
# Backend + isolated simulation workers
uv venv .venv
uv pip install --python .venv/Scripts/python.exe -r requirements.txt
.venv/Scripts/python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8080

# Frontend dev server (optional, or build static assets with npm run build)
cd frontend && npm install && npm run dev
```

Simulation mode is explicitly labeled across API responses, Prometheus labels (`runtime_mode="simulation"`), and the UI topbar, and never disguises synthetic frames as real DeepStream GPU processing.

## Documentation
- [Architecture](docs/ARCHITECTURE.md)
- [API Contracts](docs/API_CONTRACTS.md)
- [Database Schema](docs/DATABASE_SCHEMA.md)
- [Pipeline Schema](docs/PIPELINE_SCHEMA.md)
- [Plugin SDK](docs/PLUGIN_SDK.md)
- [Deployment Guide](docs/DEPLOYMENT.md)
