import React, { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { apiRequest, buildWsUrl } from "../services/api";
import { Badge, Card } from "../components/ui/Primitives";

interface StreamFramePayload {
  camera_id: string;
  frame_number: number;
  fps: number;
  runtime_mode: string;
  frame_b64?: string;
  objects: Array<{ label: string; tracking_id: number | null; confidence: number; bbox: number[] }>;
}

const CameraStreamTile: React.FC<{ camera: { id: string; name: string } }> = ({ camera }) => {
  const [payload, setPayload] = useState<StreamFramePayload | null>(null);

  useEffect(() => {
    const ws = new WebSocket(buildWsUrl(`/ws/streams/${camera.id}`));
    ws.onmessage = (evt) => {
      try {
        setPayload(JSON.parse(evt.data));
      } catch {
        // ignore
      }
    };
    return () => ws.close();
  }, [camera.id]);

  return (
    <Card className="space-y-2 p-3">
      <div className="flex items-center justify-between text-xs">
        <span className="font-semibold text-[#e6edf3]">{camera.name}</span>
        <div className="flex items-center gap-2">
          {payload && (
            <Badge tone={payload.runtime_mode === "deepstream" ? "green" : "amber"}>
              {payload.runtime_mode} • {payload.fps} FPS
            </Badge>
          )}
        </div>
      </div>
      <div className="relative aspect-video w-full overflow-hidden rounded border border-[#243040] bg-[#070a0e]">
        {payload?.frame_b64 ? (
          <img
            src={`data:image/jpeg;base64,${payload.frame_b64}`}
            alt={`Live stream for ${camera.name}`}
            className="h-full w-full object-contain"
          />
        ) : (
          <div className="flex h-full items-center justify-center text-xs text-[#93a1b3]">
            Waiting for active pipeline frames…
          </div>
        )}
      </div>
      <div className="text-[11px] font-mono text-[#93a1b3]">
        Detections: {payload?.objects?.length ?? 0} {payload ? `• Frame #${payload.frame_number}` : ""}
      </div>
    </Card>
  );
};

export const LiveMonitoringPage: React.FC = () => {
  const [gridCols, setGridCols] = useState<1 | 2 | 3>(2);
  const { data: cameras = [] } = useQuery({
    queryKey: ["cameras"],
    queryFn: () => apiRequest<Array<{ id: string; name: string }>>("/api/v1/cameras"),
  });

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-semibold text-[#e6edf3]">Live Multi-Camera Video Wall</h1>
          <p className="text-xs text-[#93a1b3]">Low-latency WebSocket stream preview with detection boxes, tracking IDs, and analytics overlays</p>
        </div>
        <div className="flex gap-1.5">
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

      {cameras.length === 0 ? (
        <Card>
          <p className="text-sm text-[#93a1b3]">Add a camera and deploy a pipeline to view live processed video streams.</p>
        </Card>
      ) : (
        <div
          className={`grid gap-4 ${
            gridCols === 1 ? "grid-cols-1" : gridCols === 2 ? "md:grid-cols-2" : "md:grid-cols-3"
          }`}
        >
          {cameras.map((cam) => (
            <CameraStreamTile key={cam.id} camera={cam} />
          ))}
        </div>
      )}
    </div>
  );
};
