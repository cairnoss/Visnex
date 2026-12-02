#!/usr/bin/env bash
set -euo pipefail

mkdir -p /data/db /data/models /data/engines /data/plugins/native /data/configs /data/snapshots /data/recordings /data/logs

export PORT="${PORT:-8080}"
export PYTHONPATH="/app:/opt/nvidia/deepstream/deepstream/sources/deepstream_python_apps/pyds/lib/python3.12/site-packages:${PYTHONPATH:-}"

# On WSL2 Docker Desktop, the base DeepStream image ships a 0-byte libnvidia-ml stub in
# /usr/lib/x86_64-linux-gnu while the real NVML library is mounted under /usr/lib/wsl/drivers.
if [ ! -s /usr/lib/x86_64-linux-gnu/libnvidia-ml.so.1 ] && [ -d /usr/lib/wsl/drivers ]; then
  WSL_NVML_FILE="$(find /usr/lib/wsl/drivers -maxdepth 2 -name 'libnvidia-ml.so.1' -size +0c 2>/dev/null | head -n 1 || true)"
  if [ -n "${WSL_NVML_FILE}" ]; then
    WSL_NVML_DIR="$(dirname "${WSL_NVML_FILE}")"
    export LD_LIBRARY_PATH="${WSL_NVML_DIR}:/usr/lib/wsl/lib:${LD_LIBRARY_PATH:-}"
  fi
fi

echo "[DeepStream Studio] Running database migrations..."
alembic upgrade head || echo "[DeepStream Studio] Warning: alembic upgrade returned non-zero; continuing startup"

if [ "${DEV_RELOAD:-false}" = "true" ]; then
  echo "[DeepStream Studio] Starting uvicorn with hot-reload (ENGINE_MODE=${ENGINE_MODE:-deepstream})..."
  exec python3 -m uvicorn backend.main:app \
    --host 0.0.0.0 \
    --port "${PORT}" \
    --reload \
    --reload-dir /app/backend \
    --reload-dir /app/engine \
    --reload-dir /app/plugin_sdk
fi

echo "[DeepStream Studio] Starting supervisord (ENGINE_MODE=${ENGINE_MODE:-deepstream})..."
exec /usr/bin/supervisord -n -c /app/configs/supervisord.conf
