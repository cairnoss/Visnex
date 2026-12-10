ARG DEEPSTREAM_IMAGE=nvcr.io/nvidia/deepstream:8.0-triton-multiarch

# Stage 1: Build React + TypeScript Frontend
FROM node:24-alpine AS frontend-builder
WORKDIR /frontend
COPY frontend/package*.json ./
RUN npm ci --no-audit --no-fund || npm install --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# Stage 2: NVIDIA DeepStream Runtime + Backend + Pipeline Engine
FROM ${DEEPSTREAM_IMAGE}

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    ENGINE_MODE=deepstream \
    DATA_DIR=/data \
    DATABASE_URL=sqlite+aiosqlite:////data/db/deepstream_studio.db \
    PORT=8080 \
    PYTHONPATH=/app:/opt/nvidia/deepstream/deepstream/sources/deepstream_python_apps/pyds/lib/python3.12/site-packages \
    GST_PLUGIN_PATH=/data/plugins/native:/opt/nvidia/deepstream/deepstream/lib/gst-plugins

RUN apt-get update && apt-get install -y --no-install-recommends \
    supervisor \
    python3-pip \
    python3-venv \
    python3-gi \
    python3-gst-1.0 \
    gir1.2-gst-rtsp-server-1.0 \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Build/install DeepStream Python bindings (pyds v1.2.2 for DS 8.0) and pin numpy<2
RUN if [ -x /opt/nvidia/deepstream/deepstream/user_deepstream_python_apps_install.sh ]; then \
      /opt/nvidia/deepstream/deepstream/user_deepstream_python_apps_install.sh -b -r v1.2.2 || true; \
    fi && \
    pip3 install --no-cache-dir --break-system-packages "numpy==1.26.4"

WORKDIR /app
COPY requirements.txt /app/requirements.txt
RUN pip3 install --no-cache-dir --break-system-packages --ignore-installed -r /app/requirements.txt

COPY backend /app/backend
COPY engine /app/engine
COPY plugin_sdk /app/plugin_sdk
COPY example_plugins /app/example_plugins
COPY example_pipelines /app/example_pipelines
COPY migrations /app/migrations
COPY alembic.ini /app/alembic.ini
COPY configs /app/configs
COPY scripts /app/scripts
COPY --from=frontend-builder /frontend/dist /app/frontend/dist

RUN sed -i 's/\r$//' /app/scripts/entrypoint.sh && \
    chmod +x /app/scripts/entrypoint.sh && \
    mkdir -p /data/db /data/models /data/engines /data/plugins/native /data/configs /data/snapshots /data/recordings /data/logs

VOLUME ["/data/db", "/data/models", "/data/engines", "/data/plugins", "/data/configs", "/data/snapshots", "/data/recordings", "/data/logs"]

EXPOSE 8080 8554

HEALTHCHECK --interval=30s --timeout=5s --start-period=25s --retries=3 \
  CMD curl -fsS http://localhost:8080/health || exit 1

ENTRYPOINT ["/app/scripts/entrypoint.sh"]
