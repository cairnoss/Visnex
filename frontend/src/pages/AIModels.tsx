import React, { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiRequest } from "../services/api";
import { Badge, Button, Card } from "../components/ui/Primitives";

interface ModelItem {
  id: string;
  name: string;
  model_type: string;
  role: string;
  framework: string;
  active_version: string;
  labels: string[];
  build_job?: {
    status: string;
    version: string;
    started_at: string;
    elapsed_seconds: number;
    last_log?: string;
  } | null;
  versions: Array<{
    version: string;
    precision: string;
    validation_status: string;
    engine_build_status: string;
    engine_path?: string | null;
    metadata?: {
      engine_build_message?: string;
    };
  }>;
}

function engineBadgeTone(status?: string): "green" | "amber" | "red" | "neutral" {
  if (status === "ready" || status === "succeeded") return "green";
  if (status === "building" || status === "queued") return "amber";
  if (status === "failed" || status === "unavailable" || status === "cancelled") return "red";
  return "neutral";
}

function fileBaseName(path?: string | null): string {
  if (!path) return "";
  const parts = path.split(/[\\/]/);
  return parts[parts.length - 1] || path;
}

export const AIModelsPage: React.FC = () => {
  const qc = useQueryClient();
  const [name, setName] = useState("");
  const [modelType, setModelType] = useState("detection");
  const [role, setRole] = useState("primary");
  const [precision, setPrecision] = useState("fp16");
  const [modelFile, setModelFile] = useState<File | null>(null);
  const [labelsFile, setLabelsFile] = useState<File | null>(null);
  const [statusMsg, setStatusMsg] = useState("");

  const { data: models = [] } = useQuery({
    queryKey: ["ai-models"],
    queryFn: () => apiRequest<ModelItem[]>("/api/v1/models"),
    refetchInterval: (query) => {
      const list = query.state.data || [];
      const active = list.some(
        (m) =>
          Boolean(m.build_job) ||
          m.versions.some((v) => v.engine_build_status === "building" || v.engine_build_status === "queued")
      );
      return active ? 2500 : false;
    },
  });

  const upload = useMutation({
    mutationFn: async () => {
      if (!modelFile) throw new Error("Select an ONNX or TensorRT engine file.");
      const fd = new FormData();
      fd.append("name", name);
      fd.append("model_type", modelType);
      fd.append("role", role);
      fd.append("precision", precision);
      fd.append("model_file", modelFile);
      if (labelsFile) fd.append("labels_file", labelsFile);
      return apiRequest("/api/v1/models/upload", { method: "POST", body: fd });
    },
    onSuccess: () => {
      setStatusMsg("Model uploaded and DeepStream nvinfer config generated.");
      setName("");
      qc.invalidateQueries({ queryKey: ["ai-models"] });
    },
    onError: (e: Error) => setStatusMsg(e.message),
  });

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-xl font-semibold text-[#e6edf3]">AI Model Registry</h1>
        <p className="text-xs text-[#93a1b3]">Upload ONNX/TensorRT models, label files, generate nvinfer configs, and compile TensorRT engines</p>
      </div>

      <Card>
        <h2 className="mb-3 text-sm font-semibold text-[#e6edf3]">Upload New Model</h2>
        <form
          className="grid gap-3 md:grid-cols-5"
          onSubmit={(e) => {
            e.preventDefault();
            upload.mutate();
          }}
        >
          <input
            required
            placeholder="Model name (e.g. yolov8n)"
            value={name}
            onChange={(e) => setName(e.target.value)}
            className="rounded border border-[#2d3b4e] bg-[#0b0f14] px-3 py-1.5 text-sm text-[#e6edf3]"
          />
          <select
            aria-label="Model type"
            value={modelType}
            onChange={(e) => setModelType(e.target.value)}
            className="rounded border border-[#2d3b4e] bg-[#0b0f14] px-3 py-1.5 text-sm text-[#e6edf3]"
          >
            <option value="detection">Object Detection</option>
            <option value="classification">Classification (SGIE)</option>
            <option value="segmentation">Segmentation</option>
          </select>
          <select
            aria-label="Inference role"
            value={role}
            onChange={(e) => setRole(e.target.value)}
            className="rounded border border-[#2d3b4e] bg-[#0b0f14] px-3 py-1.5 text-sm text-[#e6edf3]"
          >
            <option value="primary">Primary (PGIE)</option>
            <option value="secondary">Secondary (SGIE)</option>
          </select>
          <select
            aria-label="Precision"
            value={precision}
            onChange={(e) => setPrecision(e.target.value)}
            className="rounded border border-[#2d3b4e] bg-[#0b0f14] px-3 py-1.5 text-sm text-[#e6edf3]"
          >
            <option value="fp16">FP16</option>
            <option value="fp32">FP32</option>
            <option value="int8">INT8</option>
          </select>
          <Button type="submit" disabled={upload.isPending}>Upload Model</Button>
          <div className="md:col-span-2">
            <label className="mb-1 block text-xs text-[#93a1b3]">ONNX / TensorRT Engine File</label>
            <input type="file" accept=".onnx,.engine,.plan,.trt" onChange={(e) => setModelFile(e.target.files?.[0] || null)} className="text-xs text-[#cbd5e1]" />
          </div>
          <div className="md:col-span-2">
            <label className="mb-1 block text-xs text-[#93a1b3]">Labels File (.txt)</label>
            <input type="file" accept=".txt" onChange={(e) => setLabelsFile(e.target.files?.[0] || null)} className="text-xs text-[#cbd5e1]" />
          </div>
        </form>
        {statusMsg && <p className="mt-2 text-xs text-[#7dd3fc]">{statusMsg}</p>}
      </Card>

      <div className="grid gap-4 md:grid-cols-2">
        {models.map((m) => {
          const v = m.versions[0];
          const buildStatus = m.build_job?.status || v?.engine_build_status || "not_built";
          const isBuilding = Boolean(m.build_job) || buildStatus === "building" || buildStatus === "queued";
          const hasBuiltEngine = v?.engine_build_status === "succeeded" || v?.engine_build_status === "ready";
          const liveNote = m.build_job?.last_log || v?.metadata?.engine_build_message;
          const engineName = fileBaseName(v?.engine_path);

          return (
            <Card key={m.id} className="space-y-2.5">
              <div className="flex items-center justify-between gap-2">
                <div>
                  <h2 className="text-sm font-semibold text-[#e6edf3]">{m.name}</h2>
                  <div className="text-xs text-[#93a1b3]">{m.model_type} • {m.role} • {m.framework} v{m.active_version}</div>
                </div>
                <div className="flex items-center gap-1.5">
                  <Badge tone={v?.validation_status === "valid" ? "green" : "amber"}>{v?.validation_status || "pending"}</Badge>
                  <Badge tone={engineBadgeTone(buildStatus)}>TRT: {buildStatus}</Badge>
                </div>
              </div>
              <div className="text-xs text-[#93a1b3]">
                Labels ({m.labels.length}): {m.labels.slice(0, 8).join(", ") || "None"}
              </div>
              {engineName && (
                <div className="truncate text-xs text-[#cbd5e1]" title={v?.engine_path || ""}>
                  Engine: <span className="font-mono text-[#9ee81f]">{engineName}</span>
                </div>
              )}
              {liveNote && (
                <div className="truncate rounded border border-[#243040] bg-[#0b0f14] px-2.5 py-1.5 text-xs text-[#93a1b3]" title={liveNote}>
                  {liveNote}
                </div>
              )}
              <div className="flex flex-wrap gap-2">
                <Button
                  size="sm"
                  variant="secondary"
                  disabled={isBuilding}
                  onClick={async () => {
                    try {
                      const res = await apiRequest<{ status: string; message: string }>(`/api/v1/models/${m.id}/build-engine`, { method: "POST" });
                      setStatusMsg(res.message);
                      qc.invalidateQueries({ queryKey: ["ai-models"] });
                    } catch (err) {
                      setStatusMsg(err instanceof Error ? err.message : "Failed to start TensorRT engine build.");
                    }
                  }}
                >
                  {isBuilding
                    ? `Building Engine (${Math.round(m.build_job?.elapsed_seconds ?? 0)}s)...`
                    : hasBuiltEngine
                      ? "Rebuild TensorRT Engine"
                      : "Build TensorRT Engine"}
                </Button>
                {isBuilding && (
                  <Button
                    size="sm"
                    variant="danger"
                    onClick={async () => {
                      try {
                        const res = await apiRequest<{ message: string }>(`/api/v1/models/${m.id}/build-engine/cancel`, { method: "POST" });
                        setStatusMsg(res.message);
                        qc.invalidateQueries({ queryKey: ["ai-models"] });
                      } catch (err) {
                        setStatusMsg(err instanceof Error ? err.message : "Failed to cancel build.");
                      }
                    }}
                  >
                    Cancel Build
                  </Button>
                )}
                <Button
                  size="sm"
                  variant="secondary"
                  onClick={async () => {
                    try {
                      await apiRequest(`/api/v1/models/${m.id}/validate`, { method: "POST" });
                      qc.invalidateQueries({ queryKey: ["ai-models"] });
                    } catch (err) {
                      setStatusMsg(err instanceof Error ? err.message : "Validation failed.");
                    }
                  }}
                >
                  Re-validate
                </Button>
              </div>
            </Card>
          );
        })}
      </div>
    </div>
  );
};
