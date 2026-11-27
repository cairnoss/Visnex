# DeepStream Studio — Pipeline Configuration Schema (`v1.0`)

Pipelines are authored as JSON or YAML graphs and validated by `engine/pipeline/validator.py` before compilation or deployment.

## 1. Document Structure

```json
{
  "schema_version": "1.0",
  "pipeline_id": "pl_intersection_01",
  "name": "Intersection Multi-Camera Analytics",
  "description": "Shared PGIE YOLO + NvDCF tracker feeding counting and intrusion logic",
  "settings": {
    "gpu_id": 0,
    "batch_size": 2,
    "batched_push_timeout_us": 40000,
    "mux_width": 1280,
    "mux_height": 720,
    "restart_policy": "on-failure",
    "max_restarts": 5,
    "backpressure_policy": "drop_oldest",
    "max_queue_size": 32
  },
  "nodes": [
    { "id": "cam_1", "type": "rtsp_camera", "label": "North Gate", "config": { "camera_id": "cam_01" } }
  ],
  "edges": [
    { "id": "e1", "source": "cam_1", "source_port": "video_out", "target": "mux_1", "target_port": "video_in" }
  ]
}
```

## 2. Supported Node Types & DeepStream Element Mapping

| Category | Node Type | DeepStream / GStreamer Element(s) |
| :--- | :--- | :--- |
| **Input** | `rtsp_camera`, `video_file`, `usb_camera`, `camera_group` | `nvurisrcbin` / `nvmultiurisrcbin` / `v4l2src` |
| **Processing** | `decoder` | `nvv4l2decoder` |
| **Processing** | `streammux` | `nvstreammux` |
| **Processing** | `object_detector`, `segmentation` | `nvinfer` (or `nvinferserver`) as PGIE (`process-mode=1`) |
| **Processing** | `classifier` | `nvinfer` (or `nvinferserver`) as SGIE (`process-mode=2`) |
| **Processing** | `tracker` | `nvtracker` (`libnvds_nvmultiobjecttracker.so`) |
| **Processing** | `video_converter` | `nvvideoconvert` |
| **Processing** | `analytics` | `nvdsanalytics` |
| **Processing** | `custom_logic` | Mode A `Logic` module attached to shared metadata fan-out |
| **Processing** | `custom_probe` | Mode B `RawProbe` attached via `ProbeManager` |
| **Processing** | `native_plugin` | Approved custom GStreamer element loaded from `/data/plugins/native` |
| **Processing** | `queue`, `tee`, `streamdemux` | `queue`, `tee`, `nvstreamdemux` |
| **Output** | `live_preview` | `nvmultistreamtiler` → `nvdsosd` → `nvvideoconvert` → `appsink` (WebSocket / WebRTC hub) |
| **Output** | `rtsp_output` | `nvv4l2h264enc` → `h264parse` → `rtph264pay` → `rtspclientsink` |
| **Output** | `video_recording` | `nvv4l2h264enc` → `h264parse` → `mp4mux` → `filesink` |
| **Output** | `mqtt`, `kafka`, `webhook`, `database`, `rest_endpoint` | `nvmsgconv` / `nvmsgbroker` or asynchronous `EventBus` dispatcher |

## 3. Stable Attachment Point Identifiers

Mode B probes and metadata extractors attach using stable logical IDs rather than internal GStreamer element names:

- `post_decoder`
- `post_streammux`
- `pre_inference`
- `post_inference`
- `post_tracker`
- `post_secondary_inference`
- `pre_osd`
- `post_osd`
- `pre_sink`

## 4. Validation Rules

1. Graph must be a valid DAG (no cycles).
2. At least one Input node and one Output node must exist.
3. Ports must respect pad compatibility (`video` ↔ `video`, `nvmm_batch` ↔ `nvmm_batch`, `metadata` ↔ `metadata`).
4. `custom_probe` and `native_plugin` nodes require administrator approval before deployment.
5. All file paths, URIs, and element names are checked against traversal (`..`) and shell metacharacters.
