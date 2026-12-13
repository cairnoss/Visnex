import React, { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiRequest } from "../services/api";
import { Button, Card } from "../components/ui/Primitives";
import { CameraFeedViewer, StreamViewMode } from "../components/CameraFeedViewer";

interface ActiveStream {
  camera_id: string;
  name: string;
  pipeline_id: string;
}

interface WallCamera {
  id: string;
  name: string;
  enabled: boolean;
  assigned_pipeline_id?: string | null;
}

export const LiveMonitoringPage: React.FC = () => {
  const qc = useQueryClient();
  const [gridCols, setGridCols] = useState<1 | 2 | 3>(1);
  const [globalMode, setGlobalMode] = useState<StreamViewMode>("side_by_side");
  const [deployMsg, setDeployMsg] = useState("");

  const { data: cameras = [] } = useQuery({
    queryKey: ["cameras"],
    queryFn: () => apiRequest<WallCamera[]>("/api/v1/cameras"),
    refetchInterval: 5000,
  });

  const { data: activeStreams = [] } = useQuery({
    queryKey: ["active-streams"],
    queryFn: () => apiRequest<ActiveStream[]>("/api/v1/streams/active"),
    refetchInterval: 3000,
  });

  const { data: pipelines = [] } = useQuery({
    queryKey: ["pipelines"],
    queryFn: () => apiRequest<Array<{ id: string; name: string }>>("/api/v1/pipelines"),
  });

  const quickDeploy = useMutation({
    mutationFn: () => apiRequest("/api/v1/pipelines/single_camera_detection/deploy", { method: "POST" }),
    onSuccess: () => {
      setDeployMsg("Deployed default pipeline worker. Live feed and AI detections will appear momentarily.");
      qc.invalidateQueries({ queryKey: ["active-streams"] });
      qc.invalidateQueries({ queryKey: ["deployments"] });
    },
    onError: (err: Error) => setDeployMsg(err.message),
  });

  const camerasById = new Map(cameras.map((camera) => [camera.id, camera]));
  const pipelineOutputs = new Map<string, ActiveStream[]>();
  const cameraOutputs = new Map<string, ActiveStream>();
  for (const stream of activeStreams) {
    if (camerasById.get(stream.camera_id)?.assigned_pipeline_id === stream.pipeline_id) {
      cameraOutputs.set(stream.camera_id, stream);
      continue;
    }
    const outputs = pipelineOutputs.get(stream.pipeline_id) ?? [];
    outputs.push(stream);
    pipelineOutputs.set(stream.pipeline_id, outputs);
  }
  const wallCameras = cameras.filter((camera) => camera.enabled || cameraOutputs.has(camera.id));
  const gridClass = `grid gap-4 ${gridCols === 1 ? "grid-cols-1" : gridCols === 2 ? "lg:grid-cols-2" : "lg:grid-cols-3"}`;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-[#e6edf3]">Live Feed &amp; AI Detection Output</h1>
          <p className="text-xs text-[#93a1b3]">
            Compare raw live camera streams being watched alongside real-time AI bounding boxes, tracking IDs, ROIs, and analytics overlays
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="flex gap-1 rounded-md border border-[#243040] bg-[#131a22] p-1">
            {(
              [
                ["side_by_side", "Side-by-Side"],
                ["split", "Split Compare"],
                ["ai_output", "AI Output"],
                ["raw", "Live Feed"],
              ] as const
            ).map(([modeKey, label]) => (
              <button
                key={modeKey}
                type="button"
                onClick={() => setGlobalMode(modeKey)}
                className={`rounded px-2.5 py-1 text-xs cursor-pointer ${
                  globalMode === modeKey
                    ? "bg-[#76b900] font-semibold text-[#0b0f14]"
                    : "text-[#cbd5e1] hover:bg-[#19222d]"
                }`}
              >
                {label}
              </button>
            ))}
          </div>

          <div className="flex gap-1">
            {([1, 2, 3] as const).map((cols) => (
              <button
                key={cols}
                type="button"
                onClick={() => setGridCols(cols)}
                className={`rounded border px-2.5 py-1 text-xs cursor-pointer ${
                  gridCols === cols
                    ? "border-[#76b900] bg-[#76b900]/20 text-[#9ee81f]"
                    : "border-[#2d3b4e] bg-[#131a22] text-[#cbd5e1]"
                }`}
              >
                {cols}x{cols}
              </button>
            ))}
          </div>
        </div>
      </div>

      {deployMsg && (
        <div className="rounded border border-[#76b900]/40 bg-[#76b900]/10 px-3 py-2 text-xs text-[#d9f99d]">
          {deployMsg}
        </div>
      )}

      {wallCameras.length === 0 && pipelineOutputs.size === 0 ? (
        <Card className="space-y-3">
          <p className="text-sm text-[#93a1b3]">
            No cameras or active pipeline streams detected yet. Add an RTSP camera or quick-deploy the sample pipeline to watch the live feed and AI detection output.
          </p>
          <Button onClick={() => quickDeploy.mutate()} disabled={quickDeploy.isPending}>
            {quickDeploy.isPending ? "Deploying…" : "Quick-Deploy Sample Detection Pipeline"}
          </Button>
        </Card>
      ) : (
        <>
          <section className="space-y-3" aria-labelledby="pipeline-outputs-title">
            <h2 id="pipeline-outputs-title" className="text-base font-semibold">Pipeline Outputs</h2>
            {pipelineOutputs.size === 0 && (
              <p className="text-xs text-[#93a1b3]">Deploy a pipeline to see its output here.</p>
            )}
            {Array.from(pipelineOutputs, ([pipelineId, streams]) => (
              <div key={pipelineId} className="space-y-2">
                <h3 className="text-sm text-[#cbd5e1]">{pipelines.find((pipeline) => pipeline.id === pipelineId)?.name ?? pipelineId}</h3>
                <div className={gridClass}>
                  {streams.map((stream) => (
                    <CameraFeedViewer
                      key={stream.camera_id}
                      cameraId={stream.camera_id}
                      cameraName={stream.name || stream.camera_id}
                      pipelineId={pipelineId}
                      showAiControls={false}
                      viewMode={globalMode}
                      onViewModeChange={setGlobalMode}
                    />
                  ))}
                </div>
              </div>
            ))}
          </section>
          <section className="space-y-3" aria-labelledby="camera-outputs-title">
            <h2 id="camera-outputs-title" className="text-base font-semibold">Camera Feeds &amp; Assigned Logic</h2>
            <div className={gridClass}>
              {wallCameras.map((camera) => {
                const pipelineId = cameraOutputs.get(camera.id)?.pipeline_id;
                return (
                  <CameraFeedViewer
                    key={`${camera.id}:${pipelineId ?? "direct"}`}
                    cameraId={camera.id}
                    cameraName={camera.name}
                    pipelineId={pipelineId}
                    directOnly={!pipelineId}
                    viewMode={globalMode}
                    onViewModeChange={setGlobalMode}
                  />
                );
              })}
            </div>
          </section>
        </>
      )}
    </div>
  );
};
