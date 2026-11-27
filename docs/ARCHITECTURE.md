# DeepStream Studio — System Architecture

DeepStream Studio is an API-first, configuration-driven, modular video analytics platform designed so operators can add cameras, AI models, Python business logic, and native GStreamer plugins without modifying core engine source code or rebuilding the container image.

## 1. Eight-Layer Architecture

```mermaid
flowchart TB
    L1["1. Web Frontend (React + TypeScript + React Flow + ROI Canvas)"]
    L2["2. REST & WebSocket API Gateway (FastAPI + RBAC + Audit)"]
    L3["3. Configuration & Asset Management (SQLAlchemy + Alembic + Encrypted Vault + File Storage)"]
    L4["4. Pipeline Orchestration Engine (Compiler + Shared-Inference Deduplicator + Process Supervisor)"]
    L5["5. Independent Pipeline Worker Processes (Isolated OS Subprocesses per Pipeline)"]
    L6["6. DeepStream & GStreamer Runtime (Gst Pipeline Builder + Metadata Adapter + Probe Manager)"]
    L7["7. NVIDIA GPU Acceleration (NVDEC, NVMM Zero-Copy, TensorRT, NvDCF/IOU, NVENC, NVML)"]
    L8["8. Event Processing & External Integrations (Bounded Event Bus, Cooldowns, MQTT/Kafka/Webhook/DB/WS)"]

    L1 <-->|HTTPS REST / WSS| L2
    L2 <--> L3
    L2 <--> L4
    L4 -->|Spawn / Monitor / Hot-Reload / Restart| L5
    L5 --> L6
    L6 --> L7
    L5 -->|Normalized Metadata -> Logic SDK| L8
    L8 -->|Persisted Events & Snapshots| L3
    L8 -->|Live Alerts| L1
```

## 2. Process & Fault Isolation Model

1. **Control Plane (`backend/`)**: Runs FastAPI, authentication, DB persistence, asset validation, telemetry aggregation, and `PipelineOrchestrator`. **Uploaded user Python modules and native `.so` plugins are never imported or executed inside the backend API process.**
2. **Data Plane (`engine/workers/worker_main.py`)**: Each deployed pipeline runs in an independent OS worker subprocess managed by the orchestrator over a local loopback HTTP control/telemetry socket.
   - If a pipeline worker crashes (e.g., GStreamer segfault, bad native plugin, OOM, or RTSP storm), the FastAPI control plane, frontend UI, database, and other pipeline workers remain healthy.
   - The orchestrator detects missed heartbeats or unexpected exit codes and restarts the worker according to the deployment's `restart_policy` (`on-failure`, `always`, `never`) with exponential backoff.

## 3. Hardware-Accelerated Zero-Copy & Shared Inference

- **Zero-Copy NVMM Memory**: Inside `ENGINE_MODE=deepstream`, frames stay in `memory:NVMM` GPU buffers from `nvurisrcbin` / `nvv4l2decoder` → `nvstreammux` → `nvinfer` (PGIE) → `nvtracker` → `nvinfer` (SGIE) → `nvvideoconvert` → `nvmultistreamtiler` → `nvdsosd` → hardware encoder/sink.
- **Metadata Copy-Before-Release**: Pad probes extract `NvDsBatchMeta -> NvDsFrameMeta -> NvDsObjectMeta -> NvDsClassifierMeta` into plain detached Python dataclasses (`FrameMetadata`, `ObjectMetadata`) before returning `Gst.PadProbeReturn.OK`, preventing dangling buffer references and keeping GStreamer streaming threads non-blocking.
- **Shared Inference Deduplication**: `PipelineCompiler` detects multiple analytics modules assigned to the same camera/model pair and compiles a single upstream inference + tracker stage feeding a shared metadata fan-out dispatcher.
- **Bounded Queues & Backpressure**: `AsyncLogicDispatcher` assigns an independent per-(camera, logic_module) state dict and bounded `asyncio`/thread queue with configurable policy (`drop_oldest`, `drop_newest`, `block_timeout`) so slow business logic or webhook delivery never stalls GStreamer video streaming.

## 4. Security & Sandboxing Trust Boundary

- **Mode A (High-level `Logic` modules)**:
  - `trust_level = "trusted"` (admin-approved): executes inside the dedicated pipeline worker subprocess via `AsyncLogicDispatcher`.
  - `trust_level = "untrusted"` / `"sandboxed"`: executes inside `SandboxLogicRunner`, a separate child subprocess communicating over JSON-lines stdio with scrubbed environment variables, restricted working directory, per-frame execution timeout, and Linux `resource.setrlimit` memory/CPU bounds.
  - **Important**: Standard Python import restrictions or ordinary OS subprocesses do **not** constitute a kernel-level security boundary against malicious native/Python exploits. For multi-tenant untrusted code in production, deploy untrusted runners inside separate hardened microVMs/containers (e.g., gVisor/Kata/seccomp) without mounting `/var/run/docker.sock`.
- **Mode B (Raw GStreamer Pad Probes) & Native `.so` Plugins**: Restricted strictly to `admin` approval because they operate directly on native GStreamer buffers inside the pipeline worker.
