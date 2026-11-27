# DeepStream Studio — Database Schema

Backed by SQLAlchemy 2.0 Async ORM + Alembic migrations. Default engine: SQLite (`WAL` mode enabled); PostgreSQL (`asyncpg`) supported via `DATABASE_URL`.

## Tables

| Table | Primary Key | Key Columns & Relationships |
| :--- | :--- | :--- |
| `users` | `id` (UUID str) | `username` (unique), `password_hash`, `role` (`admin`/`operator`/`viewer`), `is_active`, `created_at` |
| `camera_groups` | `id` | `name` (unique), `description`, `created_at` |
| `cameras` | `id` | `name`, `rtsp_url` (stored without plaintext user:pass), `encrypted_credentials` (Fernet), `location`, `description`, `width`, `height`, `expected_fps`, `transport_protocol`, `reconnect_interval_sec`, `latency_ms`, `enabled`, `group_id` FK, `status`, `current_fps`, `last_frame_at` |
| `roi_configs` | `id` | `camera_id` FK (`cameras.id`), `name`, `roi_type` (`polygon`/`rectangle`/`restricted_zone`/`entry_exit_line`/`counting_line`/`parking_zone`), `points_json` (normalized `[0..1]`), `color`, `assigned_logic_ids_json`, `direction_metadata_json` |
| `ai_models` | `id` | `name`, `model_type` (`detection`/`classification`/`segmentation`), `role` (`primary`/`secondary`), `framework` (`onnx`/`tensorrt`), `active_version`, `labels_json`, `config_json`, `created_at` |
| `model_versions` | `id` | `model_id` FK, `version`, `onnx_path`, `engine_path`, `config_path`, `labels_path`, `parser_lib_path`, `precision` (`fp32`/`fp16`/`int8`), `validation_status`, `engine_build_status`, `metadata_json` |
| `logic_modules` | `id` | `name`, `description`, `execution_mode` (`metadata`/`probe`), `attach_point`, `trust_level` (`trusted`/`sandboxed`), `approved`, `approved_by`, `active_version`, `is_builtin`, `created_at` |
| `logic_versions` | `id` | `logic_id` FK, `version`, `entrypoint_path`, `manifest_json`, `checksum_sha256`, `created_at` |
| `native_plugins` | `id` | `name`, `gst_element_name`, `so_path`, `approved`, `approved_by`, `compatible_deepstream`, `metadata_json`, `created_at` |
| `pipelines` | `id` | `name`, `description`, `schema_version`, `config_json`, `is_template`, `version`, `created_at`, `updated_at` |
| `pipeline_deployments` | `id` | `pipeline_id` FK, `pipeline_version`, `config_snapshot_json`, `status` (`pending`/`running`/`stopped`/`error`/`degraded`), `runtime_mode`, `worker_pid`, `control_port`, `restart_count`, `restart_policy`, `last_error`, `metrics_json`, `started_at`, `stopped_at` |
| `camera_logic_assignments` | `id` | `camera_id` FK, `logic_id` FK, `enabled`, `parameters_json`, `priority`, `updated_at` |
| `events` | `id` | `event_type`, `camera_id`, `pipeline_id`, `logic_id`, `timestamp`, `severity`, `tracking_id`, `metadata_json`, `snapshot_path`, `acknowledged`, `acknowledged_by`, `acknowledged_at` |
| `event_destinations` | `id` | `name`, `dest_type` (`webhook`/`mqtt`/`kafka`), `config_json` (encrypted secrets redacted), `enabled`, `created_at` |
| `audit_logs` | `id` | `user_id`, `username`, `action`, `resource_type`, `resource_id`, `details_json`, `ip_address`, `timestamp` |
| `system_settings` | `key` | `value_json`, `updated_at` |
