# DeepStream Studio — Deployment Guide

## 1. Prerequisites (Linux Production Host)
1. **NVIDIA GPU**: Turing, Ampere, Ada Lovelace, Hopper, or Blackwell (RTX 50-series) dGPU.
2. **NVIDIA Driver**: `>= 570.x` (R570+/R595+ for DeepStream 8.0 / Blackwell; `>= 560.x` if targeting legacy DeepStream 7.1).
3. **Docker Engine** (`>= 24.0`) + **Docker Compose v2** (`>= 2.20`).
4. **NVIDIA Container Toolkit** (`nvidia-ctk`):
   ```bash
   sudo nvidia-ctk runtime configure --runtime=docker
   sudo systemctl restart docker
   ```

## 2. Quickstart (Single Command)

```bash
cp .env.example .env
# Edit JWT_SECRET and ENCRYPTION_KEY in .env for production!
docker compose up -d
```

Open: **http://localhost:8080**

## 3. Persistent Docker Volumes
Rebuilding the container is **never** required to add cameras, models, engines, or Python logic modules:
- `ds_db` → `/data/db` (SQLite database & Alembic state)
- `ds_models` → `/data/models` (ONNX weights, configs, labels, parsers)
- `ds_engines` → `/data/engines` (Generated TensorRT `.engine` files)
- `ds_plugins` → `/data/plugins` (Uploaded Mode A/B Python modules & native `.so` plugins)
- `ds_configs` → `/data/configs` (Generated `nvinfer`/`nvtracker` & pipeline configs)
- `ds_snapshots` → `/data/snapshots` (Event snapshots)
- `ds_recordings` → `/data/recordings` (MP4 pipeline recordings)
- `ds_logs` → `/data/logs` (Backend, supervisord, and worker logs)

## 4. Optional Docker Compose Profiles
- `docker compose --profile postgres up -d` — External PostgreSQL 16 database
- `docker compose --profile mqtt up -d` — Local Eclipse Mosquitto MQTT broker
- `docker compose --profile kafka up -d` — Local Redpanda Kafka-compatible broker
- `docker compose --profile webrtc up -d` — MediaMTX RTSP/WebRTC WHEP gateway
- `docker compose --profile monitoring up -d` — Prometheus scraper (`configs/prometheus.yml`)

## 5. Development / Simulation Mode (No GPU / Windows / macOS)
Set `ENGINE_MODE=simulation` in `.env`. All pipeline compilation, worker process isolation, logic execution, ROI evaluation, event delivery, WebSockets, and UI operate end-to-end with `runtime_mode: "simulation"` explicitly displayed.
