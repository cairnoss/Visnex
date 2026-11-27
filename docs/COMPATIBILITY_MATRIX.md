# DeepStream Studio — Compatibility Matrix

This document defines the tested, pinned, and mutually compatible software stack for **DeepStream Studio**. Do **not** assume DeepStream Python APIs (`pyds` vs `pyservicemaker`), GStreamer element properties, or TensorRT engine binaries are portable across SDK versions or GPU architectures.

## 1. Primary Production Container Stack (Recommended)

| Layer | Component | Pinned Version / Tag | Notes |
| :--- | :--- | :--- | :--- |
| **Container Base** | NVIDIA DeepStream NGC | `nvcr.io/nvidia/deepstream:8.0-triton-multiarch` | Includes DeepStream SDK 8.0, Triton Inference Server, dev headers, and `user_deepstream_python_apps_install.sh`. |
| **Base OS** | Ubuntu LTS | `24.04` (x86_64) | Reference dGPU OS for DeepStream 8.0. |
| **NVIDIA CUDA** | CUDA Toolkit (in-container) | `12.8` | Requires host NVIDIA Driver supporting CUDA 12.8+ (`>= 570.x` on Linux, `>= 570.x` / R595+ for Blackwell). |
| **TensorRT** | TensorRT | `10.9 GA` | Engine `.plan`/`.engine` files are **GPU-architecture & TensorRT-version specific**. |
| **GStreamer** | GStreamer + `gst-python` | `1.24.2` | Core multimedia pipeline runtime. |
| **Python Bindings** | `pyds` (`deepstream_python_apps`) | `v1.2.2` | Built from source during Docker build; requires `numpy==1.26.4` (NumPy 2.x is unsupported by `pyds` 1.2.x). |
| **Python Runtime** | Python | `3.12` (Ubuntu 24.04 container) / `3.11–3.13` (local dev/simulation) | Backend API + worker processes. |
| **Host GPU Support** | NVIDIA dGPU Architectures | Turing (SM 7.5), Ampere (SM 8.0/8.6), Ada Lovelace (SM 8.9), Hopper (SM 9.0), Blackwell (SM 10.0/12.0, RTX 50-series) | Pascal (GTX 10-series) is **not supported** by TensorRT 10.x / DeepStream 8.0. |
| **Container Runtime** | NVIDIA Container Toolkit | `>= 1.16.0` | Required for `--gpus all` / Docker Compose `driver: nvidia` GPU passthrough. |

## 2. Legacy Compatibility Stack (DeepStream 7.1)

| Component | Version / Tag | Notes |
| :--- | :--- | :--- |
| **Container Base** | `nvcr.io/nvidia/deepstream:7.1-triton-multiarch` | Override via `DEEPSTREAM_IMAGE` build arg. |
| **Base OS** | Ubuntu `22.04` | Python `3.10`. |
| **CUDA / TensorRT** | CUDA `12.6` / TensorRT `10.x` | Requires Linux host driver `>= 560.x`. |
| **GStreamer** | `1.20.x` | Compatible with `nvurisrcbin`, `nvmultiurisrcbin`, `nvstreammux`, `nvinfer`, `nvtracker`, `nvdsosd`. |
| **GPU Support** | Turing, Ampere, Ada Lovelace, Hopper | Does **not** support Blackwell / RTX 50-series. |

> **Important API Note (`pyds` vs `pyservicemaker`):** NVIDIA DeepStream 9.x deprecates `pyds` in favor of `pyservicemaker`. DeepStream Studio pins **DeepStream 8.0** (`pyds v1.2.2`) for full `Gst` pad-probe + `NvDsBatchMeta` compatibility and isolates all `pyds`/`Gst` calls inside `engine/pipeline/builder.py`, `engine/metadata/adapter.py`, and `engine/probes/manager.py` so future `pyservicemaker` migration requires no plugin SDK or backend changes.

## 3. Application Stack (Pinned)

| Component | Package / Tool | Pinned Version |
| :--- | :--- | :--- |
| **Backend Web Framework** | `fastapi` / `uvicorn[standard]` | `0.115.6` / `0.34.0` |
| **Validation & Config** | `pydantic` / `pydantic-settings` | `2.10.4` / `2.7.1` |
| **ORM & Migrations** | `sqlalchemy` / `aiosqlite` / `alembic` | `2.0.36` / `0.20.0` / `1.14.0` |
| **Optional PostgreSQL** | `asyncpg` | `0.30.0` |
| **Security** | `cryptography` / `PyJWT` / `bcrypt` | `44.0.0` / `2.10.1` / `4.2.1` |
| **Telemetry & GPU NVML** | `nvidia-ml-py` / `psutil` / `prometheus-client` | `12.560.30` / `6.1.1` / `0.21.1` |
| **Frontend Build** | Node.js / Vite / TypeScript | `24.x` (or `>=20`) / `6.0.x` / `5.7.x` |
| **Frontend UI** | React / Tailwind CSS / `@xyflow/react` | `19.0.x` / `4.0.x` / `12.4.x` |
| **State & Data Fetching** | `@tanstack/react-query` / `zustand` | `5.62.x` / `5.0.x` |

## 4. Development Host Observed Environment

- **OS**: Windows x86_64 (native DeepStream SDK is Linux-only)
- **GPU**: NVIDIA GeForce RTX 5050 Laptop GPU (8151 MiB VRAM, Driver 610.62, CUDA UMD 13.3)
- **Local Runtime Mode**: `ENGINE_MODE=simulation` on Windows dev host; `ENGINE_MODE=deepstream` inside Linux Docker container with NVIDIA Container Toolkit.
