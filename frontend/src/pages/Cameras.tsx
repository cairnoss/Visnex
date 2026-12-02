import React, { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiRequest } from "../services/api";
import { Badge, Button, Card, NativeDialog } from "../components/ui/Primitives";
import { CameraFeedViewer } from "../components/CameraFeedViewer";
import { ManifestForm, ManifestParamDef } from "../components/ManifestForm";
import { ROIData, RoiCanvasEditor } from "../roi-editor/RoiCanvasEditor";

interface CameraItem {
  id: string;
  name: string;
  rtsp_url: string;
  has_credentials: boolean;
  location: string;
  width: number;
  height: number;
  expected_fps: number;
  assigned_pipeline_id?: string | null;
  status: string;
  current_fps: number;
  enabled: boolean;
}

interface LogicItem {
  id: string;
  name: string;
  execution_mode: string;
  manifest: { parameters?: Record<string, ManifestParamDef> };
}

export const CamerasPage: React.FC = () => {
  const qc = useQueryClient();
  const [addOpen, setAddOpen] = useState(false);
  const [roiCamId, setRoiCamId] = useState<string | null>(null);
  const [previewCam, setPreviewCam] = useState<{ id: string; name: string } | null>(null);
  const [logicCamId, setLogicCamId] = useState<string | null>(null);
  const [selectedLogicId, setSelectedLogicId] = useState<string>("");
  const [logicParams, setLogicParams] = useState<Record<string, unknown>>({});
  const [testResult, setTestResult] = useState<Record<string, unknown> | null>(null);
  const [aiBusyCamId, setAiBusyCamId] = useState<string | null>(null);
  const [actionErr, setActionErr] = useState("");

  const [form, setForm] = useState({
    name: "",
    rtsp_url: "rtsp://127.0.0.1:8554/stream1",
    username: "",
    password: "",
    location: "",
    width: 1280,
    height: 720,
    expected_fps: 30,
  });

  const { data: cameras = [] } = useQuery({
    queryKey: ["cameras"],
    queryFn: () => apiRequest<CameraItem[]>("/api/v1/cameras"),
  });

  const { data: logicModules = [] } = useQuery({
    queryKey: ["logic-modules"],
    queryFn: () => apiRequest<LogicItem[]>("/api/v1/logic"),
  });

  const { data: activeStreams = [] } = useQuery({
    queryKey: ["active-streams"],
    queryFn: () => apiRequest<Array<{ camera_id: string; pipeline_id: string }>>("/api/v1/streams/active"),
    refetchInterval: 3000,
  });

  const { data: deployments = [] } = useQuery({
    queryKey: ["deployments"],
    queryFn: () => apiRequest<Array<{ pipeline_id: string; status: string; is_active?: boolean }>>("/api/v1/deployments"),
    refetchInterval: 3000,
  });

  const { data: camDetail } = useQuery({
    queryKey: ["camera-detail", roiCamId || logicCamId],
    enabled: Boolean(roiCamId || logicCamId),
    queryFn: () =>
      apiRequest<{ rois: ROIData[]; logic_assignments: Array<{ logic_id: string; enabled: boolean; parameters: Record<string, unknown> }> }>(
        `/api/v1/cameras/${roiCamId || logicCamId}`
      ),
  });

  const createCam = useMutation({
    mutationFn: () => apiRequest("/api/v1/cameras", { method: "POST", body: JSON.stringify(form) }),
    onSuccess: () => {
      setAddOpen(false);
      qc.invalidateQueries({ queryKey: ["cameras"] });
    },
  });

  const testCam = useMutation({
    mutationFn: (id: string) => apiRequest<Record<string, unknown>>(`/api/v1/cameras/${id}/test`, { method: "POST" }),
    onSuccess: (res) => {
      setTestResult(res);
      qc.invalidateQueries({ queryKey: ["cameras"] });
    },
  });

  const deleteCam = useMutation({
    mutationFn: (id: string) => apiRequest(`/api/v1/cameras/${id}`, { method: "DELETE" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["cameras"] }),
  });

  const activeLogic = logicModules.find((m) => m.id === (selectedLogicId || logicModules[0]?.id));
  const roiCamera = cameras.find((c) => c.id === roiCamId) || null;

  return (
    <div className="space-y-5">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-semibold text-[#e6edf3]">Cameras &amp; ROI Configuration</h1>
          <p className="text-xs text-[#93a1b3]">Manage RTSP streams, encrypted credentials, normalized ROIs, and per-camera analytics assignments</p>
        </div>
        <Button onClick={() => setAddOpen(true)}>+ Add Camera</Button>
      </div>

      {actionErr && (
        <div role="alert" className="rounded-md border border-[#ef4444]/40 bg-[#ef4444]/10 px-4 py-2.5 text-xs text-[#fca5a5]">
          {actionErr}
        </div>
      )}

      {testResult && (
        <div className="rounded-md border border-[#2d3b4e] bg-[#131a22] px-4 py-2.5 text-xs text-[#e6edf3]">
          Connectivity Test ({String(testResult.redacted_url)}):{" "}
          <Badge tone={testResult.reachable ? "green" : "red"}>
            {testResult.reachable ? `Reachable (${testResult.latency_ms} ms)` : `Unreachable: ${testResult.error}`}
          </Badge>
        </div>
      )}

      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
        {cameras.map((c) => {
          const streamMatch = activeStreams.find((s) => s.camera_id === c.id);
          const activeDepMatch = c.assigned_pipeline_id
            ? deployments.find((d) => d.pipeline_id === c.assigned_pipeline_id && (d.is_active || d.status === "running"))
            : undefined;
          const activePipelineId = streamMatch?.pipeline_id || activeDepMatch?.pipeline_id || null;
          const isAiBusy = aiBusyCamId === c.id;

          return (
            <Card key={c.id} className="space-y-3">
              <div className="flex items-start justify-between gap-2">
                <div>
                  <h2 className="text-sm font-semibold text-[#e6edf3]">{c.name}</h2>
                  <div className="font-mono text-[11px] text-[#93a1b3]">{c.rtsp_url}</div>
                </div>
                <div className="flex items-center gap-1.5">
                  {activePipelineId && <Badge tone="green">AI Active</Badge>}
                  <Badge tone={c.status === "online" ? "green" : "neutral"}>{c.status}</Badge>
                </div>
              </div>
              <div className="text-xs text-[#93a1b3]">
                {c.location || "No location"} • {c.width}x{c.height} @ {c.expected_fps} FPS
                {c.has_credentials && " • Encrypted Credentials"}
              </div>
              <div className="flex flex-wrap gap-2">
                <Button size="sm" onClick={() => setPreviewCam({ id: c.id, name: c.name })}>
                  Live Preview
                </Button>
                {activePipelineId ? (
                  <Button
                    size="sm"
                    variant="danger"
                    disabled={isAiBusy}
                    onClick={async () => {
                      setAiBusyCamId(c.id);
                      setActionErr("");
                      try {
                        await apiRequest(`/api/v1/pipelines/${activePipelineId}/stop`, { method: "POST" });
                        await Promise.all([
                          qc.invalidateQueries({ queryKey: ["active-streams"] }),
                          qc.invalidateQueries({ queryKey: ["deployments"] }),
                          qc.invalidateQueries({ queryKey: ["cameras"] }),
                          qc.invalidateQueries({ queryKey: ["monitoring-overview"] }),
                        ]);
                      } catch (err) {
                        setActionErr(err instanceof Error ? err.message : "Failed to stop AI detection.");
                      } finally {
                        setAiBusyCamId(null);
                      }
                    }}
                  >
                    {isAiBusy ? "Stopping AI…" : "Stop AI Detection"}
                  </Button>
                ) : (
                  <Button
                    size="sm"
                    variant="secondary"
                    disabled={isAiBusy}
                    onClick={async () => {
                      setAiBusyCamId(c.id);
                      setActionErr("");
                      try {
                        await apiRequest(`/api/v1/cameras/${c.id}/quick-deploy`, { method: "POST" });
                        await Promise.all([
                          qc.invalidateQueries({ queryKey: ["active-streams"] }),
                          qc.invalidateQueries({ queryKey: ["deployments"] }),
                          qc.invalidateQueries({ queryKey: ["cameras"] }),
                        ]);
                        setPreviewCam({ id: c.id, name: c.name });
                      } catch (err) {
                        setActionErr(err instanceof Error ? err.message : "Failed to start AI detection.");
                      } finally {
                        setAiBusyCamId(null);
                      }
                    }}
                  >
                    {isAiBusy ? "Starting AI…" : "Run AI"}
                  </Button>
                )}
                <Button size="sm" variant="secondary" onClick={() => testCam.mutate(c.id)}>
                  Test RTSP
                </Button>
                <Button size="sm" variant="secondary" onClick={() => setRoiCamId(c.id)}>
                  ROI Editor
                </Button>
                <Button
                  size="sm"
                  variant="secondary"
                  onClick={() => {
                    setLogicCamId(c.id);
                    if (logicModules[0]) setSelectedLogicId(logicModules[0].id);
                  }}
                >
                  Assign Logic
                </Button>
                <Button size="sm" variant="danger" onClick={() => deleteCam.mutate(c.id)}>
                  Delete
                </Button>
              </div>
            </Card>
          );
        })}
      </div>

      <NativeDialog open={addOpen} title="Add RTSP Camera" onClose={() => setAddOpen(false)}>
        <form
          className="space-y-3"
          onSubmit={(e) => {
            e.preventDefault();
            createCam.mutate();
          }}
        >
          <div>
            <label htmlFor="cam-name" className="mb-1 block text-xs text-[#cbd5e1]">Camera Name</label>
            <input
              id="cam-name"
              required
              autoFocus
              value={form.name}
              onChange={(e) => setForm({ ...form, name: e.target.value })}
              className="w-full rounded border border-[#2d3b4e] bg-[#0b0f14] px-3 py-1.5 text-sm text-[#e6edf3]"
            />
          </div>
          <div>
            <label htmlFor="cam-url" className="mb-1 block text-xs text-[#cbd5e1]">RTSP URL</label>
            <input
              id="cam-url"
              required
              value={form.rtsp_url}
              onChange={(e) => setForm({ ...form, rtsp_url: e.target.value })}
              className="w-full rounded border border-[#2d3b4e] bg-[#0b0f14] px-3 py-1.5 text-sm font-mono text-[#e6edf3]"
            />
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label htmlFor="cam-user" className="mb-1 block text-xs text-[#cbd5e1]">Username (encrypted)</label>
              <input
                id="cam-user"
                value={form.username}
                onChange={(e) => setForm({ ...form, username: e.target.value })}
                className="w-full rounded border border-[#2d3b4e] bg-[#0b0f14] px-3 py-1.5 text-sm text-[#e6edf3]"
              />
            </div>
            <div>
              <label htmlFor="cam-pass" className="mb-1 block text-xs text-[#cbd5e1]">Password (encrypted)</label>
              <input
                id="cam-pass"
                type="password"
                value={form.password}
                onChange={(e) => setForm({ ...form, password: e.target.value })}
                className="w-full rounded border border-[#2d3b4e] bg-[#0b0f14] px-3 py-1.5 text-sm text-[#e6edf3]"
              />
            </div>
          </div>
          <div>
            <label htmlFor="cam-loc" className="mb-1 block text-xs text-[#cbd5e1]">Location</label>
            <input
              id="cam-loc"
              value={form.location}
              onChange={(e) => setForm({ ...form, location: e.target.value })}
              className="w-full rounded border border-[#2d3b4e] bg-[#0b0f14] px-3 py-1.5 text-sm text-[#e6edf3]"
            />
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <Button variant="secondary" onClick={() => setAddOpen(false)}>Cancel</Button>
            <Button type="submit" disabled={createCam.isPending}>Save Camera</Button>
          </div>
        </form>
      </NativeDialog>

      <NativeDialog
        open={Boolean(roiCamId)}
        size="xl"
        title={roiCamera ? `ROI & Virtual Line Editor — ${roiCamera.name}` : "Interactive ROI & Virtual Line Editor"}
        onClose={() => setRoiCamId(null)}
      >
        {roiCamId && camDetail && (
          <RoiCanvasEditor
            key={roiCamId}
            cameraId={roiCamId}
            cameraName={roiCamera?.name}
            rois={camDetail.rois || []}
            logicModules={logicModules.map((m) => ({ id: m.id, name: m.name }))}
            onSave={async (updatedRois) => {
              await apiRequest(`/api/v1/cameras/${roiCamId}/rois`, {
                method: "PUT",
                body: JSON.stringify({ rois: updatedRois }),
              });
              qc.invalidateQueries({ queryKey: ["camera-detail", roiCamId] });
              setRoiCamId(null);
            }}
          />
        )}
      </NativeDialog>

      <NativeDialog
        open={Boolean(previewCam)}
        size="xl"
        title={previewCam ? `Live Feed & AI Output: ${previewCam.name}` : ""}
        onClose={() => setPreviewCam(null)}
      >
        {previewCam && (
          <CameraFeedViewer cameraId={previewCam.id} cameraName={previewCam.name} compact />
        )}
      </NativeDialog>

      <NativeDialog open={Boolean(logicCamId)} title="Assign Analytics Logic Modules" onClose={() => setLogicCamId(null)}>
        {logicCamId && (
          <div className="space-y-4">
            <div>
              <label htmlFor="sel-logic" className="mb-1 block text-xs text-[#cbd5e1]">Select Module</label>
              <select
                id="sel-logic"
                value={selectedLogicId}
                onChange={(e) => {
                  setSelectedLogicId(e.target.value);
                  setLogicParams({});
                }}
                className="w-full rounded border border-[#2d3b4e] bg-[#0b0f14] px-3 py-1.5 text-sm text-[#e6edf3]"
              >
                {logicModules.map((m) => (
                  <option key={m.id} value={m.id}>
                    {m.name} ({m.execution_mode})
                  </option>
                ))}
              </select>
            </div>
            {activeLogic && (
              <ManifestForm
                parameters={activeLogic.manifest?.parameters || {}}
                value={logicParams}
                onChange={setLogicParams}
                availableRois={(camDetail?.rois || []).map((r) => ({ id: r.id || r.name, name: r.name, roi_type: r.roi_type }))}
                availableCameras={cameras.map((c) => ({ id: c.id, name: c.name }))}
              />
            )}
            <div className="flex justify-end gap-2">
              <Button variant="secondary" onClick={() => setLogicCamId(null)}>Close</Button>
              <Button
                onClick={async () => {
                  if (!activeLogic) return;
                  const existing = camDetail?.logic_assignments || [];
                  const filtered = existing.filter((a) => a.logic_id !== activeLogic.id);
                  await apiRequest(`/api/v1/logic/assignments/${logicCamId}`, {
                    method: "PUT",
                    body: JSON.stringify({
                      assignments: [
                        ...filtered,
                        { logic_id: activeLogic.id, enabled: true, parameters: logicParams },
                      ],
                    }),
                  });
                  setLogicCamId(null);
                }}
              >
                Save &amp; Hot-Reload
              </Button>
            </div>
          </div>
        )}
      </NativeDialog>
    </div>
  );
};
