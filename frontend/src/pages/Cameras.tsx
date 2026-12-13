import React, { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiRequest } from "../services/api";
import { Badge, Button, Card, NativeDialog } from "../components/ui/Primitives";
import { CameraFeedViewer } from "../components/CameraFeedViewer";
import { ManifestForm, ManifestParamDef } from "../components/ManifestForm";
import { ROIData, RoiCanvasEditor } from "../roi-editor/RoiCanvasEditor";
import { useAuthStore } from "../stores/authStore";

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

interface LogicAssignment {
  logic_id: string;
  enabled: boolean;
  parameters: Record<string, unknown>;
  priority: number;
}

interface CameraDetail {
  rois: ROIData[];
  logic_assignments: LogicAssignment[];
}

export const CamerasPage: React.FC = () => {
  const qc = useQueryClient();
  const role = useAuthStore((state) => state.user?.role);
  const [addOpen, setAddOpen] = useState(false);
  const [editCamera, setEditCamera] = useState<CameraItem | null>(null);
  const [editUrl, setEditUrl] = useState("");
  const [editUrlError, setEditUrlError] = useState("");
  const [roiCamId, setRoiCamId] = useState<string | null>(null);
  const [previewCam, setPreviewCam] = useState<{ id: string; name: string } | null>(null);
  const [logicCamId, setLogicCamId] = useState<string | null>(null);
  const [selectedLogicId, setSelectedLogicId] = useState<string>("");
  const [logicParams, setLogicParams] = useState<Record<string, unknown> | null>(null);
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

  const { data: camDetail, isFetching: isCameraDetailFetching, isError: isCameraDetailError } = useQuery({
    queryKey: ["camera-detail", roiCamId || logicCamId],
    enabled: Boolean(roiCamId || logicCamId),
    queryFn: () =>
      apiRequest<CameraDetail>(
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

  const updateCameraUrl = useMutation({
    mutationFn: ({ id, url }: { id: string; url: string }) =>
      apiRequest<CameraItem>(`/api/v1/cameras/${id}`, {
        method: "PUT",
        body: JSON.stringify({ rtsp_url: url }),
      }),
    onSuccess: (camera) => {
      qc.setQueryData<CameraItem[]>(["cameras"], (current) =>
        current?.map((item) => item.id === camera.id ? camera : item)
      );
      void qc.invalidateQueries({ queryKey: ["cameras"] });
      void qc.invalidateQueries({ queryKey: ["camera-detail", camera.id] });
      setTestResult((result) => result?.camera_id === camera.id ? null : result);
      setEditCamera(null);
      setEditUrl("");
    },
    onError: () => setEditUrlError("Could not save the camera URL. Try again."),
  });

  const deleteCam = useMutation({
    mutationFn: (id: string) => apiRequest(`/api/v1/cameras/${id}`, { method: "DELETE" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["cameras"] }),
  });

  const assignments = camDetail?.logic_assignments ?? [];
  const defaultAssignment = [...assignments].reverse().find(
    (assignment) => logicModules.some((module) => module.id === assignment.logic_id)
  );
  const activeLogic = logicModules.find(
    (module) => module.id === (selectedLogicId || defaultAssignment?.logic_id || logicModules[0]?.id)
  );
  const activeAssignment = assignments.find((assignment) => assignment.logic_id === activeLogic?.id);
  const activeParams = logicParams ?? activeAssignment?.parameters ?? {};
  const saveLogic = useMutation({
    mutationFn: ({ cameraId, assignments }: { cameraId: string; assignments: LogicAssignment[] }) =>
      apiRequest<{ assignments: LogicAssignment[] }>(`/api/v1/logic/assignments/${cameraId}`, {
        method: "PUT",
        body: JSON.stringify({ assignments }),
      }),
    onSuccess: (result, { cameraId }) => {
      qc.setQueryData<CameraDetail>(["camera-detail", cameraId], (current) =>
        current && { ...current, logic_assignments: result.assignments }
      );
      void qc.invalidateQueries({ queryKey: ["camera-detail", cameraId] });
      setLogicCamId(null);
    },
  });
  const roiCamera = cameras.find((c) => c.id === roiCamId) || null;
  const runningCameraPipeline = (camera: CameraItem) => {
    const pipelineId = camera.assigned_pipeline_id;
    if (!pipelineId) return null;
    const hasStream = activeStreams.some((stream) => stream.camera_id === camera.id && stream.pipeline_id === pipelineId);
    const hasDeployment = deployments.some((deployment) =>
      deployment.pipeline_id === pipelineId && (deployment.is_active || deployment.status === "running")
    );
    return hasStream || hasDeployment ? pipelineId : null;
  };
  const previewCamera = cameras.find((camera) => camera.id === previewCam?.id);
  const previewPipelineId = previewCamera ? runningCameraPipeline(previewCamera) : null;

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
          const activePipelineId = runningCameraPipeline(c);
          const usedByPipeline = activeStreams.some(
            (stream) => stream.camera_id === c.id && stream.pipeline_id !== c.assigned_pipeline_id
          );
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
                  {usedByPipeline && <Badge tone="blue">Pipeline Active</Badge>}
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
                {(role === "admin" || role === "operator") && (
                  <Button
                    size="sm"
                    variant="secondary"
                    disabled={updateCameraUrl.isPending}
                    onClick={() => {
                      setEditCamera(c);
                      setEditUrl(c.rtsp_url.replace(/^(rtsps?:\/\/)\*\*\*:\*\*\*@/i, "$1"));
                      setEditUrlError("");
                    }}
                  >
                    Edit URL
                  </Button>
                )}
                <Button size="sm" variant="secondary" onClick={() => setRoiCamId(c.id)}>
                  ROI Editor
                </Button>
                <Button
                  size="sm"
                  variant="secondary"
                  disabled={saveLogic.isPending}
                  onClick={() => {
                    saveLogic.reset();
                    setSelectedLogicId("");
                    setLogicParams(null);
                    setLogicCamId(c.id);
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

      <NativeDialog
        open={Boolean(editCamera)}
        title={editCamera ? `Edit Camera URL · ${editCamera.name}` : "Edit Camera URL"}
        onClose={() => {
          setEditCamera(null);
          setEditUrl("");
        }}
      >
        {editCamera && (
          <form
            className="space-y-3"
            onSubmit={(event) => {
              event.preventDefault();
              const url = editUrl.trim();
              try {
                if (!/^rtsps?:\/\//i.test(url) || !new URL(url).hostname) {
                  setEditUrlError("Enter a valid RTSP or RTSPS URL with a hostname.");
                  return;
                }
              } catch {
                setEditUrlError("Enter a valid RTSP or RTSPS URL with a hostname.");
                return;
              }
              setEditUrlError("");
              updateCameraUrl.mutate({ id: editCamera.id, url });
            }}
          >
            <div>
              <label htmlFor="edit-cam-url" className="mb-1 block text-xs text-[#cbd5e1]">RTSP URL</label>
              <input
                id="edit-cam-url"
                required
                autoFocus
                autoComplete="off"
                spellCheck={false}
                maxLength={512}
                disabled={updateCameraUrl.isPending}
                value={editUrl}
                onChange={(event) => {
                  setEditUrl(event.target.value);
                  setEditUrlError("");
                }}
                className="w-full rounded border border-[#2d3b4e] bg-[#0b0f14] px-3 py-1.5 text-sm font-mono text-[#e6edf3]"
              />
            </div>
            {editCamera.has_credentials && (
              <p className="text-xs text-[#93a1b3]">A URL without credentials uses the camera’s saved credentials.</p>
            )}
            {editUrlError && <p role="alert" className="text-xs text-[#fca5a5]">{editUrlError}</p>}
            <div className="flex justify-end gap-2">
              <Button variant="secondary" disabled={updateCameraUrl.isPending} onClick={() => setEditCamera(null)}>
                Cancel
              </Button>
              <Button type="submit" disabled={updateCameraUrl.isPending}>
                {updateCameraUrl.isPending ? "Saving…" : "Save URL"}
              </Button>
            </div>
          </form>
        )}
      </NativeDialog>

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
          <CameraFeedViewer
            key={`${previewCam.id}:${previewPipelineId ?? "direct"}`}
            cameraId={previewCam.id}
            cameraName={previewCam.name}
            pipelineId={previewPipelineId ?? undefined}
            directOnly={!previewPipelineId}
            onAiChange={() => {
              void qc.invalidateQueries({ queryKey: ["cameras"] });
              void qc.invalidateQueries({ queryKey: ["deployments"] });
              void qc.invalidateQueries({ queryKey: ["active-streams"] });
            }}
            compact
          />
        )}
      </NativeDialog>

      <NativeDialog open={Boolean(logicCamId)} title="Assign Analytics Logic Modules" onClose={() => setLogicCamId(null)}>
        {logicCamId && isCameraDetailError && (
          <p role="alert" className="text-xs text-[#fca5a5]">Could not load the camera’s saved logic assignments.</p>
        )}
        {logicCamId && !camDetail && isCameraDetailFetching && (
          <p role="status" className="text-xs text-[#93a1b3]">Loading saved logic assignments…</p>
        )}
        {logicCamId && camDetail && (
          <div className="space-y-4">
            <div>
              <label htmlFor="sel-logic" className="mb-1 block text-xs text-[#cbd5e1]">Select Module</label>
              <select
                id="sel-logic"
                value={activeLogic?.id ?? ""}
                disabled={saveLogic.isPending}
                onChange={(e) => {
                  setSelectedLogicId(e.target.value);
                  setLogicParams(null);
                }}
                className="w-full rounded border border-[#2d3b4e] bg-[#0b0f14] px-3 py-1.5 text-sm text-[#e6edf3]"
              >
                {logicModules.map((m) => (
                  <option key={m.id} value={m.id}>
                    {m.name} ({m.execution_mode}){assignments.some((assignment) => assignment.logic_id === m.id) && " · Assigned"}
                  </option>
                ))}
              </select>
            </div>
            {activeLogic && (
              <ManifestForm
                parameters={activeLogic.manifest?.parameters || {}}
                value={activeParams}
                onChange={setLogicParams}
                availableRois={(camDetail?.rois || []).map((r) => ({ id: r.id || r.name, name: r.name, roi_type: r.roi_type }))}
                availableCameras={cameras.map((c) => ({ id: c.id, name: c.name }))}
              />
            )}
            {saveLogic.isError && (
              <p role="alert" className="text-xs text-[#fca5a5]">{saveLogic.error.message}</p>
            )}
            <div className="flex justify-end gap-2">
              <Button variant="secondary" onClick={() => setLogicCamId(null)}>Close</Button>
              {activeAssignment && (role === "admin" || role === "operator") && (
                <Button
                  variant="danger"
                  disabled={isCameraDetailFetching || isCameraDetailError || saveLogic.isPending}
                  onClick={() => saveLogic.mutate({
                    cameraId: logicCamId,
                    assignments: assignments.filter((assignment) => assignment.logic_id !== activeAssignment.logic_id),
                  })}
                >
                  Remove Assignment
                </Button>
              )}
              <Button
                disabled={!activeLogic || isCameraDetailFetching || isCameraDetailError || saveLogic.isPending}
                onClick={() => {
                  if (!activeLogic) return;
                  saveLogic.mutate({
                    cameraId: logicCamId,
                    assignments: [
                      ...assignments.filter((assignment) => assignment.logic_id !== activeLogic.id),
                      {
                        logic_id: activeLogic.id,
                        enabled: true,
                        parameters: activeParams,
                        priority: activeAssignment?.priority ?? 100,
                      },
                    ],
                  });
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
