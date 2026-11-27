# DeepStream Studio — API Contracts (`/api/v1`)

All endpoints (except `/health`, `/ready`, `/metrics`, and `/api/v1/auth/login`) require `Authorization: Bearer <jwt>` or WebSocket `?token=<jwt>` query auth.

## 1. Health & Observability
- `GET /health` — Liveness probe (`status`, `runtime_mode`, `version`, `uptime_seconds`)
- `GET /ready` — Readiness probe (DB connectivity check + storage writability)
- `GET /metrics` — Prometheus text exposition (`deepstream_studio_*` metrics with `runtime_mode` label)

## 2. Authentication & Users (`/api/v1/auth`)
- `POST /api/v1/auth/login` — Returns `{ access_token, token_type, user }`
- `GET /api/v1/auth/me` — Current user profile & role (`admin`, `operator`, `viewer`)
- `GET /api/v1/auth/users` *(admin)* — List users
- `POST /api/v1/auth/users` *(admin)* — Create user
- `DELETE /api/v1/auth/users/{user_id}` *(admin)* — Delete user

## 3. Cameras & ROIs (`/api/v1/cameras`)
- `GET /api/v1/cameras` — List cameras (credentials always redacted: `has_credentials: bool`, never plaintext password)
- `POST /api/v1/cameras` *(admin/operator)* — Add camera; encrypts username/password with Fernet
- `GET /api/v1/cameras/{camera_id}` — Camera detail + assigned ROIs + assigned logic
- `PUT /api/v1/cameras/{camera_id}` *(admin/operator)* — Update camera config/credentials
- `DELETE /api/v1/cameras/{camera_id}` *(admin/operator)* — Delete camera
- `POST /api/v1/cameras/{camera_id}/test` *(admin/operator)* — Non-blocking RTSP TCP/`OPTIONS` probe (returns latency & redacted URI)
- `GET /api/v1/cameras/{camera_id}/snapshot` — Latest JPEG snapshot from active worker or stored snapshot
- `GET /api/v1/cameras/{camera_id}/rois` & `PUT /api/v1/cameras/{camera_id}/rois` — Manage normalized `[0..1]` polygons & virtual lines
- `GET /api/v1/cameras/groups` & `POST /api/v1/cameras/groups` — Camera groups

## 4. AI Models (`/api/v1/models`)
- `GET /api/v1/models` — List registered AI models & versions
- `POST /api/v1/models/upload` *(admin/operator)* — Multipart upload (`model_file`, optional `config_file`, `labels_file`, `parser_lib`, metadata JSON)
- `POST /api/v1/models/{model_id}/validate` *(admin/operator)* — Validates ONNX/engine/config compatibility
- `POST /api/v1/models/{model_id}/generate-config` *(admin/operator)* — Generates DeepStream `nvinfer` INI config
- `POST /api/v1/models/{model_id}/build-engine` *(admin/operator)* — Triggers TensorRT `trtexec` compilation if available on GPU host
- `DELETE /api/v1/models/{model_id}` *(admin)* — Delete model & versions

## 5. Logic Modules & Native Plugins (`/api/v1/logic`, `/api/v1/native-plugins`)
- `GET /api/v1/logic` — List logic modules, versions, manifests, trust status
- `POST /api/v1/logic/upload` *(admin/operator)* — Upload `.py` + `manifest.json` (or `.zip` validated against zip-slip); validates manifest against schema v1.0 without importing user code in API process
- `PUT /api/v1/logic/{logic_id}/manifest` *(admin/operator)* — Update & re-validate manifest JSON
- `POST /api/v1/logic/{logic_id}/approve` *(admin)* — Approve module (required for Mode B raw probes or trusted execution)
- `POST /api/v1/logic/{logic_id}/rollback/{version}` *(admin)* — Roll back active version
- `GET /api/v1/logic/assignments` & `PUT /api/v1/logic/assignments/{camera_id}` — Assign multiple logic modules + manifest-validated parameters to a camera (hot-reloads running worker if deployed)
- `GET /api/v1/native-plugins`, `POST /api/v1/native-plugins/upload` *(admin)*, `POST /api/v1/native-plugins/{plugin_id}/approve` *(admin)* — Manage `.so` GStreamer plugins

## 6. Pipelines & Deployments (`/api/v1/pipelines`)
- `GET /api/v1/pipelines` — List pipeline definitions & templates
- `POST /api/v1/pipelines` *(admin/operator)* — Create/save pipeline JSON/YAML config
- `PUT /api/v1/pipelines/{pipeline_id}` — Update pipeline config
- `POST /api/v1/pipelines/{pipeline_id}/duplicate` — Duplicate pipeline
- `POST /api/v1/pipelines/validate` — Run `PipelineValidator` + `PipelineCompiler` dry-run without deploying
- `POST /api/v1/pipelines/{pipeline_id}/deploy` *(admin/operator)* — Start isolated worker subprocess
- `POST /api/v1/pipelines/{pipeline_id}/stop` — Gracefully stop worker
- `POST /api/v1/pipelines/{pipeline_id}/restart` — Restart worker
- `POST /api/v1/pipelines/{pipeline_id}/rollback` — Roll back to previous deployment snapshot
- `GET /api/v1/deployments` — List deployments, worker PIDs, restart counts, FPS, errors

## 7. Events, Streams, Monitoring, Logs, Settings
- `GET /api/v1/events`, `POST /api/v1/events/{event_id}/acknowledge`, `POST /api/v1/events/ingest` (internal worker callback)
- `GET/POST/PUT/DELETE /api/v1/settings/destinations` + `POST /api/v1/settings/destinations/{id}/test`
- `GET /api/v1/monitoring/overview` & `GET /api/v1/monitoring/metrics-history`
- `GET /api/v1/logs`
- `GET/PUT /api/v1/settings` & `GET /api/v1/settings/audit-logs`
- `POST /api/v1/streams/{camera_id}/webrtc/offer` — WebRTC / WHEP signaling descriptor
- WebSockets: `/ws/streams/{camera_id}`, `/ws/events`, `/ws/logs`, `/ws/telemetry`
