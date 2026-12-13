import React, { useEffect, useState } from "react";
import { ManifestForm, ManifestParamDef } from "../components/ManifestForm";
import { Badge } from "../components/ui/Primitives";

export interface PipelineBuilderResources {
  cameras: Array<{
    id: string;
    name: string;
    rtsp_url?: string;
    width?: number;
    height?: number;
    expected_fps?: number;
    transport_protocol?: string;
  }>;
  models: Array<{ id: string; name: string; role: string; model_type: string }>;
  logicModules: Array<{
    id: string;
    name: string;
    execution_mode: "metadata" | "probe";
    approved: boolean;
    attach_point?: string;
    manifest?: { parameters?: Record<string, ManifestParamDef> };
  }>;
  nativePlugins: Array<{ id: string; name: string; gst_element_name: string; approved: boolean }>;
}

interface Props {
  nodeId: string;
  nodeType: string;
  config: Record<string, unknown>;
  pipelineSettings?: Record<string, unknown>;
  resources?: PipelineBuilderResources;
  onChange: (nextConfig: Record<string, unknown>) => void;
  onJsonValidityChange?: (valid: boolean) => void;
}

const ATTACHMENT_POINTS = [
  "post_decoder",
  "post_streammux",
  "pre_inference",
  "post_inference",
  "post_tracker",
  "post_secondary_inference",
  "pre_osd",
  "post_osd",
  "pre_sink",
];

const inputCls =
  "w-full rounded border border-[#2d3b4e] bg-[#0b0f14] px-2.5 py-1.5 text-xs text-[#e6edf3] focus:border-[#76b900] focus:outline-none";
const labelCls = "mb-1 block text-[11px] font-medium text-[#cbd5e1]";

const NODE_DEFAULTS: Record<string, Record<string, unknown>> = {
  usb_camera: { device: "/dev/video0" },
  object_detector: { interval: 0 },
  classifier: { interval: 0 },
  segmentation: { interval: 0 },
  tracker: { tracker_type: "NvDCF", tracker_width: 640, tracker_height: 384 },
  custom_logic: { attach_point: "post_tracker" },
  custom_probe: { attach_point: "post_tracker" },
};

export function summarizeNodeConfig(
  nodeType: string,
  config: Record<string, unknown>,
  resources?: PipelineBuilderResources
): string {
  if (!config) return "";
  if (nodeType === "rtsp_camera") {
    const cid = String(config.camera_id || "");
    if (cid) {
      const cam = resources?.cameras.find((c) => c.id === cid);
      return cam ? `${cam.name} (${cid.slice(0, 8)})` : cid;
    }
    return String(config.rtsp_url || "");
  }
  if (nodeType === "camera_group") {
    const ids = Array.isArray(config.camera_ids) ? config.camera_ids : [];
    return ids.length > 0 ? `${ids.length} camera(s)` : String(config.group_id || "");
  }
  if (nodeType === "video_file") return String(config.uri || config.file_path || "");
  if (nodeType === "usb_camera") return String(config.device || "/dev/video0");
  if (nodeType === "streammux") return `batch=${config.batch_size ?? 1}`;
  if (nodeType === "object_detector" || nodeType === "classifier" || nodeType === "segmentation") {
    const mid = String(config.model_id || "");
    const model = resources?.models.find((m) => m.id === mid);
    return model ? model.name : mid || String(config.config_file_path || "");
  }
  if (nodeType === "tracker") return String(config.tracker_type || "NvDCF");
  if (nodeType === "custom_logic" || nodeType === "custom_probe") {
    return String(config.logic_id || config.probe_id || "");
  }
  if (nodeType === "native_plugin") return String(config.gst_element_name || config.plugin_id || "");
  if (nodeType === "rtsp_output") return String(config.rtsp_url || `port ${config.port ?? 8554}`);
  if (nodeType === "video_recording") return String(config.output_path || "");
  if (nodeType === "mqtt") return String(config.topic || config.host || "");
  if (nodeType === "kafka") return String(config.topic || config.bootstrap_servers || "");
  if (nodeType === "webhook") return String(config.url || "");
  if (nodeType === "rest_endpoint") return String(config.endpoint_url || "");
  return "";
}

export const NodeConfigInspector: React.FC<Props> = ({
  nodeId,
  nodeType,
  config,
  pipelineSettings,
  resources,
  onChange,
  onJsonValidityChange,
}) => {
  const [mode, setMode] = useState<"selector" | "json">("selector");
  const [jsonDraft, setJsonDraft] = useState(() => JSON.stringify(config || {}, null, 2));
  const [jsonError, setJsonError] = useState<string | null>(null);

  useEffect(() => {
    setJsonDraft(JSON.stringify(config || {}, null, 2));
    setJsonError(null);
  }, [nodeId]);

  useEffect(() => {
    if (mode === "selector") {
      setJsonDraft(JSON.stringify(config || {}, null, 2));
      setJsonError(null);
    }
  }, [config, mode]);

  const patchConfig = (patch: Record<string, unknown>) => {
    const next: Record<string, unknown> = { ...(config || {}) };
    for (const [k, v] of Object.entries(patch)) {
      if (v === undefined || v === "") {
        delete next[k];
      } else {
        next[k] = v;
      }
    }
    onChange(next);
  };

  const toggleArrayItem = (key: string, item: string) => {
    const cur = Array.isArray(config?.[key]) ? (config[key] as unknown[]).map(String) : [];
    const next = cur.includes(item) ? cur.filter((x) => x !== item) : [...cur, item];
    patchConfig({ [key]: next.length > 0 ? next : undefined });
  };

  const cameras = resources?.cameras || [];
  const models = resources?.models || [];
  const logicModules = resources?.logicModules || [];
  const nativePlugins = resources?.nativePlugins || [];
  const muxDefaults = {
    width: pipelineSettings?.mux_width ?? 1280,
    height: pipelineSettings?.mux_height ?? 720,
  };
  const configuredCamera = cameras.find((camera) => camera.id === config.camera_id);
  let defaults = NODE_DEFAULTS[nodeType] ?? {};
  let defaultValuesLabel = "Inherited Defaults";
  if (nodeType === "streammux") {
    defaults = {
      ...muxDefaults,
      batch_size: pipelineSettings?.batch_size ?? 1,
      batched_push_timeout_us: pipelineSettings?.batched_push_timeout_us ?? 40000,
      live_source: pipelineSettings?.live_source ?? true,
    };
    defaultValuesLabel = "Pipeline Stream Mux Settings";
  } else if (nodeType === "rtsp_camera") {
    defaults = {
      width: configuredCamera?.width ?? muxDefaults.width,
      height: configuredCamera?.height ?? muxDefaults.height,
      expected_fps: configuredCamera?.expected_fps ?? 30,
      transport_protocol: configuredCamera?.transport_protocol ?? "tcp",
    };
  } else if (nodeType === "live_preview") {
    defaults = { enable_osd: pipelineSettings?.enable_osd ?? true, dual_feed: true, jpeg_quality: 75 };
    defaultValuesLabel = "Runtime Preview Settings";
  }
  const inheritedDefaults = Object.fromEntries(
    Object.entries(defaults).filter(([key]) => config[key] === undefined || defaultValuesLabel !== "Inherited Defaults")
  );

  const renderNumberField = (key: string, label: string, placeholder: string, step = 1) => (
    <div>
      <label htmlFor={`node-${nodeId}-${key}`} className={labelCls}>
        {label}
      </label>
      <input
        id={`node-${nodeId}-${key}`}
        type="number"
        step={step}
        placeholder={placeholder}
        value={config[key] === undefined || config[key] === null ? "" : String(config[key])}
        onChange={(e) => {
          const raw = e.target.value;
          if (raw === "") {
            patchConfig({ [key]: undefined });
            return;
          }
          const num = e.currentTarget.valueAsNumber;
          if (Number.isFinite(num)) patchConfig({ [key]: num });
        }}
        className={inputCls}
      />
    </div>
  );

  const renderTextField = (key: string, label: string, placeholder = "") => (
    <div>
      <label htmlFor={`node-${nodeId}-${key}`} className={labelCls}>
        {label}
      </label>
      <input
        id={`node-${nodeId}-${key}`}
        type="text"
        placeholder={placeholder}
        value={String(config[key] ?? "")}
        onChange={(e) => patchConfig({ [key]: e.target.value })}
        className={inputCls}
      />
    </div>
  );

  const renderCheckboxField = (key: string, label: string, defaultVal = false) => (
    <label className="flex items-center gap-2 text-xs text-[#e6edf3] cursor-pointer">
      <input
        type="checkbox"
        checked={config[key] === undefined ? defaultVal : Boolean(config[key])}
        onChange={(e) => patchConfig({ [key]: e.target.checked })}
      />
      <span>{label}</span>
    </label>
  );

  const renderCameraPills = () => (
    <div>
      <div className={labelCls}>Target Cameras (optional)</div>
      {cameras.length === 0 ? (
        <div className="text-[11px] text-[#93a1b3]">No registered cameras yet (applies to all pipeline cameras).</div>
      ) : (
        <div className="flex flex-wrap gap-1.5">
          {cameras.map((cam) => {
            const selected = Array.isArray(config.camera_ids) && config.camera_ids.map(String).includes(cam.id);
            return (
              <button
                key={cam.id}
                type="button"
                onClick={() => toggleArrayItem("camera_ids", cam.id)}
                className={`rounded border px-2 py-0.5 text-[11px] cursor-pointer ${
                  selected
                    ? "border-[#76b900] bg-[#76b900]/20 text-[#9ee81f]"
                    : "border-[#2d3b4e] bg-[#0b0f14] text-[#cbd5e1]"
                }`}
              >
                {cam.name}
              </button>
            );
          })}
        </div>
      )}
    </div>
  );

  const renderSelectorFields = () => {
    if (nodeType === "rtsp_camera") {
      const selectedCamId = String(config.camera_id ?? "");
      const hasUnknownCam = Boolean(selectedCamId && !cameras.some((c) => c.id === selectedCamId));
      return (
        <div className="space-y-2.5">
          <div>
            <label htmlFor={`node-${nodeId}-camera_id`} className={labelCls}>
              Registered Camera
            </label>
            <select
              id={`node-${nodeId}-camera_id`}
              value={selectedCamId}
              onChange={(e) => patchConfig({ camera_id: e.target.value })}
              className={inputCls}
            >
              <option value="">-- Select camera (or enter custom RTSP URL) --</option>
              {hasUnknownCam && (
                <option value={selectedCamId}>{selectedCamId} (Current)</option>
              )}
              {cameras.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name} ({c.id.slice(0, 8)})
                </option>
              ))}
            </select>
          </div>
          {(!selectedCamId || hasUnknownCam) &&
            renderTextField("rtsp_url", "RTSP URL", "rtsp://host.docker.internal:554/test")}
          <div className="grid grid-cols-2 gap-2">
            {renderNumberField("width", "Width", "1280")}
            {renderNumberField("height", "Height", "720")}
          </div>
          <div className="grid grid-cols-2 gap-2">
            {renderNumberField("expected_fps", "Expected FPS", "30")}
            <div>
              <label htmlFor={`node-${nodeId}-transport`} className={labelCls}>
                Transport
              </label>
              <select
                id={`node-${nodeId}-transport`}
                value={String(config.transport_protocol ?? "tcp")}
                onChange={(e) => patchConfig({ transport_protocol: e.target.value })}
                className={inputCls}
              >
                <option value="tcp">TCP</option>
                <option value="udp">UDP</option>
              </select>
            </div>
          </div>
        </div>
      );
    }

    if (nodeType === "camera_group") {
      return (
        <div className="space-y-2.5">
          {renderCameraPills()}
          {renderTextField("group_id", "Group ID (optional)", "entrance_cameras")}
        </div>
      );
    }

    if (nodeType === "video_file") {
      return (
        <div className="space-y-2.5">
          {renderTextField("uri", "Video File Path / URI", "file:///data/samples/test.mp4")}
          {renderTextField("camera_id", "Logical Camera ID (optional)", "file_cam_1")}
        </div>
      );
    }

    if (nodeType === "usb_camera") {
      return (
        <div className="space-y-2.5">
          <div>
            <label htmlFor={`node-${nodeId}-device`} className={labelCls}>
              V4L2 Device
            </label>
            <select
              id={`node-${nodeId}-device`}
              value={["/dev/video0", "/dev/video1", "/dev/video2"].includes(String(config.device || "")) ? String(config.device) : "__custom"}
              onChange={(e) => {
                if (e.target.value !== "__custom") patchConfig({ device: e.target.value });
              }}
              className={inputCls}
            >
              <option value="/dev/video0">/dev/video0</option>
              <option value="/dev/video1">/dev/video1</option>
              <option value="/dev/video2">/dev/video2</option>
              <option value="__custom">Custom path…</option>
            </select>
          </div>
          {renderTextField("device", "Device Path", "/dev/video0")}
          {renderTextField("camera_id", "Logical Camera ID (optional)", "usb_cam_1")}
        </div>
      );
    }

    if (nodeType === "decoder") {
      return (
        <div className="space-y-2.5">
          {renderNumberField("gpu_id", "GPU ID", "0")}
          {renderNumberField("drop_frame_interval", "Drop Frame Interval", "0")}
        </div>
      );
    }

    if (nodeType === "streammux") {
      return (
        <div className="space-y-2.5">
          {renderNumberField("batch_size", "Batch Size", "1")}
          <div className="grid grid-cols-2 gap-2">
            {renderNumberField("width", "Mux Width", "1280")}
            {renderNumberField("height", "Mux Height", "720")}
          </div>
          {renderNumberField("batched_push_timeout_us", "Push Timeout (µs)", "40000")}
          {renderCheckboxField("live_source", "Live RTSP Source", true)}
        </div>
      );
    }

    if (nodeType === "object_detector" || nodeType === "classifier" || nodeType === "segmentation") {
      const selectedModelId = String(config.model_id ?? "");
      const preferredModels =
        nodeType === "classifier"
          ? models.filter((m) => m.role === "secondary" || m.model_type === "classification")
          : nodeType === "segmentation"
            ? models.filter((m) => m.model_type === "segmentation")
            : models.filter((m) => m.role === "primary" || m.model_type === "detection");
      const orderedModels = preferredModels.length > 0 ? preferredModels : models;
      const currentModel = models.find((m) => m.id === selectedModelId);
      const showCurrentModel = selectedModelId && !orderedModels.some((m) => m.id === selectedModelId);

      return (
        <div className="space-y-2.5">
          <div>
            <label htmlFor={`node-${nodeId}-model_id`} className={labelCls}>
              AI Model
            </label>
            <select
              id={`node-${nodeId}-model_id`}
              value={selectedModelId}
              onChange={(e) => patchConfig({ model_id: e.target.value })}
              className={inputCls}
            >
              <option value="">-- Select registered AI model --</option>
              {showCurrentModel && <option value={selectedModelId}>{currentModel?.name ?? selectedModelId} (Current)</option>}
              {orderedModels.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.name} ({m.role} • {m.model_type})
                </option>
              ))}
            </select>
          </div>
          <div className="grid grid-cols-2 gap-2">
            {renderNumberField("batch_size", "Batch Size", "1")}
            {renderNumberField("interval", "Infer Interval", "0")}
          </div>
          {renderTextField("config_file_path", "Override nvinfer Config (optional)", "/data/configs/...")}
        </div>
      );
    }

    if (nodeType === "tracker") {
      return (
        <div className="space-y-2.5">
          <div>
            <label htmlFor={`node-${nodeId}-tracker_type`} className={labelCls}>
              Tracker Algorithm
            </label>
            <select
              id={`node-${nodeId}-tracker_type`}
              value={String(config.tracker_type ?? "NvDCF")}
              onChange={(e) => patchConfig({ tracker_type: e.target.value })}
              className={inputCls}
            >
              <option value="NvDCF">NvDCF (GPU Visual + Motion)</option>
              <option value="IOU">IOU (Lightweight Box Overlap)</option>
              <option value="DeepSORT">DeepSORT (Re-ID Feature Tracking)</option>
            </select>
          </div>
          <div className="grid grid-cols-2 gap-2">
            {renderNumberField("tracker_width", "Tracker Width", "640")}
            {renderNumberField("tracker_height", "Tracker Height", "384")}
          </div>
          {renderTextField("ll_config_file", "Low-Level Config (optional)")}
        </div>
      );
    }

    if (nodeType === "video_converter") {
      return (
        <div className="space-y-2.5">
          {renderNumberField("gpu_id", "GPU ID", "0")}
          <div>
            <label htmlFor={`node-${nodeId}-nvbuf_memory_type`} className={labelCls}>
              NVMM Memory Type
            </label>
            <select
              id={`node-${nodeId}-nvbuf_memory_type`}
              value={String(config.nvbuf_memory_type ?? "0")}
              onChange={(e) => patchConfig({ nvbuf_memory_type: parseInt(e.target.value, 10) })}
              className={inputCls}
            >
              <option value="0">0 — Default</option>
              <option value="2">2 — CUDA Unified</option>
              <option value="3">3 — CUDA Pinned</option>
            </select>
          </div>
        </div>
      );
    }

    if (nodeType === "analytics") {
      return (
        <div className="space-y-2.5">
          {renderTextField("config_file", "nvdsanalytics Config File", "/data/configs/analytics.txt")}
          {renderCheckboxField("enable", "Enable Analytics", true)}
        </div>
      );
    }

    if (nodeType === "custom_logic" || nodeType === "custom_probe") {
      const isProbe = nodeType === "custom_probe";
      const candidates = logicModules.filter((m) =>
        isProbe ? m.execution_mode === "probe" : m.execution_mode === "metadata"
      );
      const list = candidates.length > 0 ? candidates : logicModules;
      const selectedLogicId = String(config.logic_id ?? config.probe_id ?? "");
      const hasUnknownLogic = Boolean(selectedLogicId && !list.some((m) => m.id === selectedLogicId));
      const selectedMod = logicModules.find((m) => m.id === selectedLogicId);
      const manifestParams = selectedMod?.manifest?.parameters || {};

      return (
        <div className="space-y-2.5">
          <div>
            <label htmlFor={`node-${nodeId}-logic_id`} className={labelCls}>
              {isProbe ? "Mode B Pad Probe Module" : "Mode A Python Logic Module"}
            </label>
            <select
              id={`node-${nodeId}-logic_id`}
              value={selectedLogicId}
              onChange={(e) => {
                const chosen = logicModules.find((m) => m.id === e.target.value);
                patchConfig({
                  logic_id: e.target.value,
                  probe_id: undefined,
                  attach_point: chosen?.attach_point || config.attach_point || "post_tracker",
                  parameters: e.target.value === selectedLogicId ? config.parameters : undefined,
                });
              }}
              className={inputCls}
            >
              <option value="">-- Select analytics module --</option>
              {hasUnknownLogic && <option value={selectedLogicId}>{selectedLogicId} (Current)</option>}
              {list.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.name} {m.execution_mode === "probe" ? (m.approved ? "(Approved)" : "(Pending Approval)") : ""}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label htmlFor={`node-${nodeId}-attach_point`} className={labelCls}>
              Pipeline Attachment Point
            </label>
            <select
              id={`node-${nodeId}-attach_point`}
              value={String(config.attach_point ?? "post_tracker")}
              onChange={(e) => patchConfig({ attach_point: e.target.value })}
              className={inputCls}
            >
              {ATTACHMENT_POINTS.map((ap) => (
                <option key={ap} value={ap}>
                  {ap}
                </option>
              ))}
            </select>
          </div>

          {renderCameraPills()}

          {Object.keys(manifestParams).length > 0 && (
            <div className="rounded border border-[#243040] bg-[#0b0f14] p-2.5 space-y-2">
              <div className="flex items-center justify-between">
                <span className="text-[11px] font-semibold text-[#9ee81f]">Module Parameters</span>
                <Badge tone="blue">{Object.keys(manifestParams).length}</Badge>
              </div>
              <ManifestForm
                parameters={manifestParams}
                value={(config.parameters as Record<string, unknown>) || {}}
                onChange={(nextParams) => patchConfig({ parameters: nextParams })}
                availableCameras={cameras}
              />
            </div>
          )}
        </div>
      );
    }

    if (nodeType === "native_plugin") {
      const selectedEl = String(config.gst_element_name ?? config.plugin_id ?? "");
      const hasUnknownEl = Boolean(selectedEl && !nativePlugins.some((p) => p.gst_element_name === selectedEl));
      return (
        <div className="space-y-2.5">
          <div>
            <label htmlFor={`node-${nodeId}-gst_element_name`} className={labelCls}>
              Registered Native GStreamer Plugin
            </label>
            <select
              id={`node-${nodeId}-gst_element_name`}
              value={selectedEl}
              onChange={(e) => patchConfig({ gst_element_name: e.target.value, plugin_id: undefined })}
              className={inputCls}
            >
              <option value="">-- Select native plugin --</option>
              {hasUnknownEl && <option value={selectedEl}>{selectedEl} (Current)</option>}
              {nativePlugins.map((p) => (
                <option key={p.id} value={p.gst_element_name}>
                  {p.name} ({p.gst_element_name}) {p.approved ? "✓" : "(Pending)"}
                </option>
              ))}
            </select>
          </div>
          {renderTextField("gst_element_name", "GStreamer Element Name", "ds_custom_plugin")}
        </div>
      );
    }

    if (nodeType === "queue") {
      return (
        <div className="space-y-2.5">
          {renderNumberField("max_size_buffers", "Max Queue Buffers", "32")}
          <div>
            <label htmlFor={`node-${nodeId}-leaky`} className={labelCls}>
              Backpressure / Leaky Policy
            </label>
            <select
              id={`node-${nodeId}-leaky`}
              value={String(config.leaky ?? "downstream")}
              onChange={(e) => patchConfig({ leaky: e.target.value })}
              className={inputCls}
            >
              <option value="no">None (Block when full)</option>
              <option value="upstream">Drop Newest (Upstream)</option>
              <option value="downstream">Drop Oldest (Downstream)</option>
            </select>
          </div>
        </div>
      );
    }

    if (nodeType === "tee") {
      return <div className="space-y-2.5">{renderCheckboxField("allow_not_linked", "Allow Unlinked Branches", true)}</div>;
    }

    if (nodeType === "streamdemux") {
      return <div className="space-y-2.5">{renderNumberField("max_streams", "Max Streams", "4")}</div>;
    }

    if (nodeType === "live_preview") {
      return (
        <div className="space-y-2.5">
          {renderCheckboxField("enable_osd", "Enable On-Screen Display (OSD)", true)}
          {renderCheckboxField("dual_feed", "Stream Dual Raw + AI Feeds", true)}
          {renderNumberField("jpeg_quality", "JPEG Quality (1-100)", "75")}
        </div>
      );
    }

    if (nodeType === "rtsp_output") {
      return (
        <div className="space-y-2.5">
          {renderNumberField("port", "RTSP Port", "8554")}
          {renderTextField("rtsp_url", "Output Stream URL / Path", "rtsp://0.0.0.0:8554/out")}
          <div className="grid grid-cols-2 gap-2">
            <div>
              <label htmlFor={`node-${nodeId}-codec`} className={labelCls}>
                Hardware Codec
              </label>
              <select
                id={`node-${nodeId}-codec`}
                value={String(config.codec ?? "H264")}
                onChange={(e) => patchConfig({ codec: e.target.value })}
                className={inputCls}
              >
                <option value="H264">H.264 (NVENC)</option>
                <option value="H265">H.265 / HEVC</option>
              </select>
            </div>
            {renderNumberField("bitrate", "Bitrate (bps)", "4000000")}
          </div>
        </div>
      );
    }

    if (nodeType === "video_recording") {
      return (
        <div className="space-y-2.5">
          {renderTextField("output_path", "MP4 Output File", "/data/recordings/output.mp4")}
          <div className="grid grid-cols-2 gap-2">
            <div>
              <label htmlFor={`node-${nodeId}-rec-codec`} className={labelCls}>
                Codec
              </label>
              <select
                id={`node-${nodeId}-rec-codec`}
                value={String(config.codec ?? "H264")}
                onChange={(e) => patchConfig({ codec: e.target.value })}
                className={inputCls}
              >
                <option value="H264">H.264 (NVENC)</option>
                <option value="H265">H.265 / HEVC</option>
              </select>
            </div>
            {renderNumberField("bitrate", "Bitrate (bps)", "4000000")}
          </div>
        </div>
      );
    }

    if (nodeType === "mqtt") {
      return (
        <div className="space-y-2.5">
          {renderTextField("host", "MQTT Broker Host", "mqtt")}
          {renderNumberField("port", "Port", "1883")}
          {renderTextField("topic", "MQTT Topic", "deepstream/events")}
        </div>
      );
    }

    if (nodeType === "kafka") {
      return (
        <div className="space-y-2.5">
          {renderTextField("bootstrap_servers", "Bootstrap Servers", "kafka:9092")}
          {renderTextField("topic", "Kafka Topic", "deepstream-events")}
        </div>
      );
    }

    if (nodeType === "webhook") {
      return (
        <div className="space-y-2.5">
          {renderTextField("url", "Webhook URL", "https://example.com/webhook")}
          {renderNumberField("timeout_sec", "Timeout (seconds)", "5")}
        </div>
      );
    }

    if (nodeType === "database") {
      return (
        <div className="space-y-2.5">
          {renderCheckboxField("persist_events", "Persist Events to DB", true)}
          {renderCheckboxField("save_snapshots", "Save Event Snapshots", true)}
        </div>
      );
    }

    if (nodeType === "rest_endpoint") {
      return (
        <div className="space-y-2.5">
          {renderTextField("endpoint_url", "REST Endpoint URL", "http://localhost:8000/events")}
          <div>
            <label htmlFor={`node-${nodeId}-method`} className={labelCls}>
              HTTP Method
            </label>
            <select
              id={`node-${nodeId}-method`}
              value={String(config.method ?? "POST")}
              onChange={(e) => patchConfig({ method: e.target.value })}
              className={inputCls}
            >
              <option value="POST">POST</option>
              <option value="PUT">PUT</option>
            </select>
          </div>
        </div>
      );
    }

    return (
      <p className="text-[11px] text-[#93a1b3]">
        No dedicated form schema for <span className="font-mono">{nodeType}</span>. Switch to JSON mode to edit custom keys.
      </p>
    );
  };

  return (
    <div className="space-y-2.5">
      <div className="flex items-center justify-between gap-2">
        <span className="text-xs font-medium text-[#cbd5e1]">Configuration</span>
        <div className="flex rounded border border-[#2d3b4e] bg-[#0b0f14] p-0.5 text-[11px]">
          <button
            type="button"
            onClick={() => {
              setMode("selector");
              onJsonValidityChange?.(true);
            }}
            disabled={Boolean(jsonError)}
            className={`rounded px-2 py-0.5 cursor-pointer ${
              mode === "selector" ? "bg-[#76b900] font-semibold text-[#0b0f14]" : "text-[#cbd5e1] hover:bg-[#19222d]"
            }`}
          >
            Selector
          </button>
          <button
            type="button"
            onClick={() => setMode("json")}
            className={`rounded px-2 py-0.5 cursor-pointer ${
              mode === "json" ? "bg-[#76b900] font-semibold text-[#0b0f14]" : "text-[#cbd5e1] hover:bg-[#19222d]"
            }`}
          >
            JSON
          </button>
        </div>
      </div>

      {mode === "selector" ? (
        <div className="space-y-3">
          {renderSelectorFields()}
          <details className="rounded border border-[#243040] bg-[#0b0f14] px-2.5 py-1.5">
            <summary className="cursor-pointer text-[11px] text-[#93a1b3] hover:text-[#e6edf3]">
              Live Config JSON Preview
            </summary>
            <pre className="mt-1.5 max-h-40 overflow-auto font-mono text-[11px] text-[#9ee81f]">
              {JSON.stringify(config || {}, null, 2)}
            </pre>
          </details>
        </div>
      ) : (
        <div className="space-y-1.5">
          <label htmlFor={`node-${nodeId}-json`} className={labelCls}>
            Config JSON
          </label>
          <textarea
            id={`node-${nodeId}-json`}
            rows={9}
            aria-invalid={Boolean(jsonError)}
            value={jsonDraft}
            onChange={(e) => {
              const raw = e.target.value;
              setJsonDraft(raw);
              try {
                const parsed = JSON.parse(raw);
                if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) {
                  setJsonError("Config JSON must be a JSON object ({ ... }).");
                  onJsonValidityChange?.(false);
                  return;
                }
                setJsonError(null);
                onJsonValidityChange?.(true);
                onChange(parsed as Record<string, unknown>);
              } catch (err) {
                setJsonError(err instanceof Error ? err.message : "Invalid JSON syntax");
                onJsonValidityChange?.(false);
              }
            }}
            className="w-full rounded border border-[#2d3b4e] bg-[#0b0f14] p-2 font-mono text-xs text-[#e6edf3]"
          />
          {jsonError && (
            <>
              <p role="alert" className="text-[11px] text-[#fca5a5]">{jsonError}</p>
              <button
                type="button"
                className="cursor-pointer text-xs text-[#cbd5e1] underline"
                onClick={() => {
                  setJsonDraft(JSON.stringify(config, null, 2));
                  setJsonError(null);
                  onJsonValidityChange?.(true);
                }}
              >
                Discard invalid JSON
              </button>
            </>
          )}
          {Object.keys(inheritedDefaults).length > 0 && (
            <div className="space-y-1">
              <p className={labelCls}>{defaultValuesLabel}</p>
              <pre className="max-h-40 overflow-auto rounded border border-[#243040] bg-[#0b0f14] p-2 font-mono text-[11px] text-[#9ee81f]">
                {JSON.stringify(inheritedDefaults, null, 2)}
              </pre>
            </div>
          )}
        </div>
      )}
    </div>
  );
};
