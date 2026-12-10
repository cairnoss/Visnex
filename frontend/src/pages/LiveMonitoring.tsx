import React, { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiRequest } from "../services/api";
import { Button, Card } from "../components/ui/Primitives";
import { CameraFeedViewer, StreamViewMode } from "../components/CameraFeedViewer";

interface ActiveStream {
  camera_id: string;
  name: string;
  pipeline_id: string;
  fps: number;
}

export const LiveMonitoringPage: React.FC = () => {
  const qc = useQueryClient();
  const [gridCols, setGridCols] = useState<1 | 2 | 3>(1);
  const [globalMode, setGlobalMode] = useState<StreamViewMode>("side_by_side");
  const [deployMsg, setDeployMsg] = useState("");

  const { data: cameras = [] } = useQuery({
    queryKey: ["cameras"],
    queryFn: () => apiRequest<Array<{ id: string; name: string }>>("/api/v1/cameras"),
    refetchInterval: 5000,
  });

  const { data: activeStreams = [] } = useQuery({
    queryKey: ["active-streams"],
    queryFn: () => apiRequest<ActiveStream[]>("/api/v1/streams/active"),
    refetchInterval: 3000,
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

  const feedTargets = useMemo(() => {
    const map = new Map<string, { id: string; name: string }>();
    for (const s of activeStreams) {
      map.set(s.camera_id, { id: s.camera_id, name: s.name || s.camera_id });
    }
    for (const c of cameras) {
      if (!map.has(c.id)) {
        map.set(c.id, { id: c.id, name: c.name });
      }
    }
    return Array.from(map.values());
  }, [activeStreams, cameras]);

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

      {feedTargets.length === 0 ? (
        <Card className="space-y-3">
          <p className="text-sm text-[#93a1b3]">
            No cameras or active pipeline streams detected yet. Add an RTSP camera or quick-deploy the sample pipeline to watch the live feed and AI detection output.
          </p>
          <Button onClick={() => quickDeploy.mutate()} disabled={quickDeploy.isPending}>
            {quickDeploy.isPending ? "Deploying…" : "Quick-Deploy Sample Detection Pipeline"}
          </Button>
        </Card>
      ) : (
        <div
          className={`grid gap-4 ${
            gridCols === 1 ? "grid-cols-1" : gridCols === 2 ? "lg:grid-cols-2" : "lg:grid-cols-3"
          }`}
        >
          {feedTargets.map((cam) => (
            <CameraFeedViewer
              key={cam.id}
              cameraId={cam.id}
              cameraName={cam.name}
              viewMode={globalMode}
              onViewModeChange={setGlobalMode}
            />
          ))}
        </div>
      )}
    </div>
  );
};
