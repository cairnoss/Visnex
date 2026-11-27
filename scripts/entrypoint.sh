#!/usr/bin/env bash
set -euo pipefail

mkdir -p /data/db /data/models /data/engines /data/plugins/native /data/configs /data/snapshots /data/recordings /data/logs

export PORT="${PORT:-8080}"
export PYTHONPATH="/app:${PYTHONPATH:-}"

echo "[DeepStream Studio] Running database migrations..."
alembic upgrade head || echo "[DeepStream Studio] Warning: alembic upgrade returned non-zero; continuing startup"

echo "[DeepStream Studio] Starting supervisord (ENGINE_MODE=${ENGINE_MODE:-deepstream})..."
exec /usr/bin/supervisord -n -c /app/configs/supervisord.conf
