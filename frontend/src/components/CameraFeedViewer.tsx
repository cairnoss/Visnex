import React, { useEffect, useMemo, useState } from "react";
import { apiRequest, buildWsUrl } from "../services/api";
import { Badge, Button, Card, NativeDialog } from "./ui/Primitives";

export type StreamViewMode = "side_by_side" | "split" | "ai_output" | "raw";

export interface DetectedObjectPayload {
  class_id?: number;
  label: string;
  tracking_id: number | null;
  confidence: number;
  bbox: number[]; // [norm_left, norm_top, norm_width, norm_height]
}

export interface StreamOverlayPayload {
  kind: string;
  color?: string;
  text?: string;
  points?: number[][];
  rect?: number[] | null;
  position?: number[] | null;
}

export interface StreamFramePayload {
  camera_id: string;
  pipeline_id?: string;
  frame_number: number;
  fps: number;
  width?: number;
  height?: number;
  runtime_mode: string;
  frame_b64?: string;
  raw_frame_b64?: string;
  has_raw?: boolean;
  has_annotated?: boolean;
  objects: DetectedObjectPayload[];
  overlays?: StreamOverlayPayload[];
  rois?: Array<{ name: string; roi_type: string; points: number[][]; color?: string }>;
  lines?: Array<{ name: string; start: number[]; end: number[]; color?: string }>;
}

interface Props {
  cameraId: string;
  cameraName: string;
  pipelineId?: string;
  directOnly?: boolean;
  showAiControls?: boolean;
  onAiChange?: () => void;
  viewMode?: StreamViewMode;
  compact?: boolean;
  onViewModeChange?: (mode: StreamViewMode) => void;
}

export const CameraFeedViewer: React.FC<Props> = ({
  cameraId,
  cameraName,
  pipelineId,
  directOnly = false,
  showAiControls = true,
  onAiChange,
  viewMode: controlledMode,
  compact = false,
  onViewModeChange,
}) => {
  const [localMode, setLocalMode] = useState<StreamViewMode>("side_by_side");
  const viewMode = directOnly ? "raw" : controlledMode ?? localMode;
  const setViewMode = (m: StreamViewMode) => {
    setLocalMode(m);
    onViewModeChange?.(m);
  };

  const [payload, setPayload] = useState<StreamFramePayload | null>(null);
  const [imageAspectRatio, setImageAspectRatio] = useState<number | null>(null);
  const [connState, setConnState] = useState<"connecting" | "live" | "reconnecting">("connecting");
  const [splitPercent, setSplitPercent] = useState(50);
  const [showVectorBoxes, setShowVectorBoxes] = useState(true);
  const [showRois, setShowRois] = useState(true);
  const [showInspector, setShowInspector] = useState(!compact);
  const [fullscreenOpen, setFullscreenOpen] = useState(false);
  const [deployingAi, setDeployingAi] = useState(false);
  const [stoppingAi, setStoppingAi] = useState(false);
  const [deployErr, setDeployErr] = useState("");

  const isAiRunning = Boolean(payload && payload.runtime_mode !== "direct_preview" && payload.pipeline_id);

  const startAiDetection = async () => {
    setDeployingAi(true);
    setDeployErr("");
    try {
      await apiRequest(`/api/v1/cameras/${cameraId}/quick-deploy`, { method: "POST" });
      onAiChange?.();
    } catch (err) {
      setDeployErr(err instanceof Error ? err.message : "Failed to deploy AI pipeline");
    } finally {
      setDeployingAi(false);
    }
  };

  const stopAiDetection = async () => {
    if (!payload?.pipeline_id) return;
    setStoppingAi(true);
    setDeployErr("");
    try {
      await apiRequest(`/api/v1/pipelines/${payload.pipeline_id}/stop`, { method: "POST" });
      setPayload(null);
      onAiChange?.();
    } catch (err) {
      setDeployErr(err instanceof Error ? err.message : "Failed to stop AI pipeline");
    } finally {
      setStoppingAi(false);
    }
  };

  useEffect(() => {
    let closed = false;
    let ws: WebSocket | null = null;
    let retryTimer: number | undefined;

    const connect = () => {
      if (closed) return;
      setConnState((prev) => (prev === "live" ? "reconnecting" : "connecting"));
      const query = new URLSearchParams({ feed: "both" });
      if (pipelineId) query.set("pipeline_id", pipelineId);
      if (directOnly) query.set("direct_only", "true");
      ws = new WebSocket(buildWsUrl(`/ws/streams/${encodeURIComponent(cameraId)}?${query}`));
      ws.onmessage = (evt) => {
        try {
          const data = JSON.parse(evt.data) as StreamFramePayload;
          if (pipelineId && data.pipeline_id !== pipelineId) return;
          if (directOnly && data.runtime_mode !== "direct_preview") return;
          setPayload(data);
          setConnState("live");
        } catch {
          // ignore malformed payload
        }
      };
      ws.onclose = () => {
        if (!closed) {
          setConnState("reconnecting");
          retryTimer = window.setTimeout(connect, 1500);
        }
      };
      ws.onerror = () => {
        ws?.close();
      };
    };

    connect();
    return () => {
      closed = true;
      if (retryTimer) window.clearTimeout(retryTimer);
      ws?.close();
    };
  }, [cameraId, pipelineId, directOnly]);

  const classCounts = useMemo(() => {
    const counts: Record<string, number> = {};
    for (const obj of payload?.objects || []) {
      counts[obj.label] = (counts[obj.label] || 0) + 1;
    }
    return Object.entries(counts);
  }, [payload?.objects]);

  const rawSrc = payload?.raw_frame_b64 ? `data:image/jpeg;base64,${payload.raw_frame_b64}` : null;
  const aiSrc = payload?.frame_b64 ? `data:image/jpeg;base64,${payload.frame_b64}` : rawSrc;
  const frameAspectRatio = imageAspectRatio ??
    (payload?.width && payload.height ? payload.width / payload.height : null);

  const renderAiFrame = () => aiSrc && (
    <img
      src={aiSrc}
      alt={`AI detection output for ${cameraName}`}
      className="h-full w-full object-contain"
      onLoad={({ currentTarget }) => {
        if (currentTarget.naturalWidth && currentTarget.naturalHeight) {
          setImageAspectRatio(currentTarget.naturalWidth / currentTarget.naturalHeight);
        }
      }}
    />
  );

  const downloadFrame = (b64: string | undefined, suffix: string) => {
    if (!b64) return;
    const a = document.createElement("a");
    a.href = `data:image/jpeg;base64,${b64}`;
    a.download = `${cameraId}_${suffix}_frame_${payload?.frame_number ?? 0}.jpg`;
    a.click();
  };

  const renderSvgOverlay = () => {
    if (!payload || !aiSrc || !frameAspectRatio || (!showVectorBoxes && !showRois)) return null;
    return (
      <svg
        viewBox={`0 0 ${frameAspectRatio} 1`}
        preserveAspectRatio="xMidYMid meet"
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 h-full w-full"
      >
        <svg width={frameAspectRatio} height={1} viewBox="0 0 1 1" preserveAspectRatio="none" overflow="hidden">
          {showRois &&
            (payload.rois || []).map((roi, idx) =>
              roi.points?.length >= 3 ? (
                <polygon
                  key={`roi-${idx}`}
                  points={roi.points.map((p) => p.join(",")).join(" ")}
                  fill="none"
                  stroke={roi.color || "#76B900"}
                  strokeWidth={0.004}
                  strokeDasharray="0.012 0.008"
                />
              ) : null
            )}
          {showRois &&
            (payload.lines || []).map((ln, idx) =>
              ln.start?.length === 2 && ln.end?.length === 2 ? (
                <line
                  key={`ln-${idx}`}
                  x1={ln.start[0]}
                  y1={ln.start[1]}
                  x2={ln.end[0]}
                  y2={ln.end[1]}
                  stroke={ln.color || "#F59E0B"}
                  strokeWidth={0.005}
                />
              ) : null
            )}
          {showVectorBoxes &&
            (payload.objects || []).map((obj, idx) => {
              if (!obj.bbox || obj.bbox.length < 4) return null;
              const [x, y, w, h] = obj.bbox;
              const stroke = obj.label === "person" ? "#76B900" : "#38BDF8";
              return (
                <rect
                  key={`obj-${idx}-${obj.tracking_id ?? idx}`}
                  x={x}
                  y={y}
                  width={w}
                  height={h}
                  fill="none"
                  stroke={stroke}
                  strokeWidth={0.004}
                />
              );
            })}
        </svg>
      </svg>
    );
  };

  const renderViewport = () => {
    if (!aiSrc && !rawSrc) {
      return (
        <div className="flex aspect-video w-full flex-col items-center justify-center gap-3 rounded border border-[#243040] bg-[#070a0e] p-4 text-center text-xs text-[#93a1b3]">
          <div>
            Connecting to stream for <span className="font-mono text-[#e6edf3]">{cameraId}</span>…
          </div>
          {showAiControls && !pipelineId && (
            <Button size="sm" onClick={startAiDetection} disabled={deployingAi}>
              {deployingAi ? "Starting AI Pipeline…" : "Start AI Detection Pipeline"}
            </Button>
          )}
          {deployErr && <span className="text-[#fca5a5]">{deployErr}</span>}
        </div>
      );
    }

    if (viewMode === "side_by_side") {
      return (
        <div className="grid gap-2 md:grid-cols-2">
          <div className="space-y-1">
            <div className="flex items-center justify-between text-[11px] text-[#93a1b3]">
              <span className="font-semibold uppercase tracking-wide">Live Input Feed (Watched)</span>
              <span>Raw</span>
            </div>
            <div className="relative aspect-video w-full overflow-hidden rounded border border-[#243040] bg-[#070a0e]">
              {rawSrc ? (
                <img src={rawSrc} alt={`Raw live feed for ${cameraName}`} className="h-full w-full object-contain" />
              ) : (
                <div className="flex h-full items-center justify-center text-xs text-[#93a1b3]">Raw feed unavailable</div>
              )}
            </div>
          </div>
          <div className="space-y-1">
            <div className="flex items-center justify-between text-[11px] text-[#9ee81f]">
              <span className="font-semibold uppercase tracking-wide">AI Detection Output</span>
              <span>{payload?.objects?.length ?? 0} detections</span>
            </div>
            <div className="relative aspect-video w-full overflow-hidden rounded border border-[#76b900]/40 bg-[#070a0e]">
              {renderAiFrame()}
              {renderSvgOverlay()}
            </div>
          </div>
        </div>
      );
    }

    if (viewMode === "split") {
      return (
        <div className="space-y-2">
          <div className="relative aspect-video w-full overflow-hidden rounded border border-[#243040] bg-[#070a0e]">
            {renderAiFrame()}
            {renderSvgOverlay()}
            {rawSrc && (
              <div
                className="absolute inset-0 overflow-hidden"
                style={{ clipPath: `inset(0 ${100 - splitPercent}% 0 0)` }}
              >
                <img src={rawSrc} alt={`Raw live feed for ${cameraName}`} className="h-full w-full object-contain" />
              </div>
            )}
            <div
              className="pointer-events-none absolute inset-y-0 w-0.5 bg-[#76b900]"
              style={{ left: `${splitPercent}%` }}
            />
            <span className="pointer-events-none absolute left-2 top-2 rounded bg-[#0b0f14]/80 px-1.5 py-0.5 text-[10px] font-semibold text-[#cbd5e1]">
              RAW LIVE
            </span>
            <span className="pointer-events-none absolute right-2 top-2 rounded bg-[#0b0f14]/80 px-1.5 py-0.5 text-[10px] font-semibold text-[#9ee81f]">
              AI OUTPUT
            </span>
          </div>
          <div className="flex items-center gap-3 text-xs text-[#93a1b3]">
            <span>Compare Wipe</span>
            <input
              type="range"
              min={0}
              max={100}
              value={splitPercent}
              aria-label="Compare raw live feed and AI detection output"
              onChange={(e) => setSplitPercent(Number(e.target.value))}
              className="w-full"
            />
            <span className="font-mono tabular-nums">{splitPercent}%</span>
          </div>
        </div>
      );
    }

    if (viewMode === "raw") {
      return (
        <div className="relative aspect-video w-full overflow-hidden rounded border border-[#243040] bg-[#070a0e]">
          {rawSrc ? (
            <img src={rawSrc} alt={`Raw live feed for ${cameraName}`} className="h-full w-full object-contain" />
          ) : (
            <div className="flex h-full items-center justify-center text-xs text-[#93a1b3]">Raw feed unavailable</div>
          )}
        </div>
      );
    }

    return (
      <div className="relative aspect-video w-full overflow-hidden rounded border border-[#76b900]/40 bg-[#070a0e]">
        {renderAiFrame()}
        {renderSvgOverlay()}
      </div>
    );
  };

  return (
    <Card className="space-y-3 p-3.5">
      <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
        <div>
          <div className="flex items-center gap-2">
            <span className="text-sm font-semibold text-[#e6edf3]">{cameraName}</span>
            <Badge tone={connState === "live" ? "green" : "amber"}>
              {connState === "live" ? "LIVE" : connState === "reconnecting" ? "Reconnecting…" : "Connecting…"}
            </Badge>
            {payload && (
              <Badge tone={payload.runtime_mode === "deepstream" ? "green" : payload.runtime_mode === "direct_preview" ? "blue" : "amber"}>
                {payload.runtime_mode === "direct_preview" ? "Direct RTSP Live" : payload.runtime_mode} • {payload.fps} FPS
              </Badge>
            )}
            {showAiControls && (isAiRunning ? (
              <Button size="sm" variant="danger" onClick={stopAiDetection} disabled={stoppingAi}>
                {stoppingAi ? "Stopping AI…" : "Stop AI Detection"}
              </Button>
            ) : !pipelineId && (
              <Button size="sm" onClick={startAiDetection} disabled={deployingAi}>
                {deployingAi ? "Starting AI…" : "Start AI Detection"}
              </Button>
            ))}
          </div>
          <div className="font-mono text-[11px] text-[#93a1b3]">
            Camera: {cameraId} {payload?.pipeline_id ? `• Pipeline: ${payload.pipeline_id}` : ""}
            {payload ? ` • Frame #${payload.frame_number}` : ""}
          </div>
          {deployErr && (
            <div role="alert" className="mt-1 text-xs text-[#fca5a5]">
              {deployErr}
            </div>
          )}
        </div>

        {!directOnly && <div className="flex flex-wrap items-center gap-1">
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
              onClick={() => setViewMode(modeKey)}
              className={`rounded border px-2 py-1 text-[11px] cursor-pointer ${
                viewMode === modeKey
                  ? "border-[#76b900] bg-[#76b900]/20 text-[#9ee81f]"
                  : "border-[#2d3b4e] bg-[#0b0f14] text-[#cbd5e1]"
              }`}
            >
              {label}
            </button>
          ))}
        </div>}
      </div>

      {renderViewport()}

      <div className="flex flex-wrap items-center justify-between gap-2 border-t border-[#243040] pt-2 text-xs">
        <div className="flex flex-wrap items-center gap-3">
          <label className="flex items-center gap-1.5 text-[#cbd5e1] cursor-pointer">
            <input type="checkbox" checked={showVectorBoxes} onChange={(e) => setShowVectorBoxes(e.target.checked)} />
            <span>Vector Boxes</span>
          </label>
          <label className="flex items-center gap-1.5 text-[#cbd5e1] cursor-pointer">
            <input type="checkbox" checked={showRois} onChange={(e) => setShowRois(e.target.checked)} />
            <span>ROIs &amp; Lines</span>
          </label>
          <button
            type="button"
            onClick={() => setShowInspector((v) => !v)}
            className="text-[#7dd3fc] hover:underline cursor-pointer"
          >
            {showInspector ? "Hide" : "Show"} Detections ({payload?.objects?.length ?? 0})
          </button>
        </div>
        <div className="flex flex-wrap gap-1.5">
          <Button size="sm" variant="ghost" disabled={!payload?.raw_frame_b64} onClick={() => downloadFrame(payload?.raw_frame_b64, "raw")}>
            Save Raw JPG
          </Button>
          <Button size="sm" variant="ghost" disabled={!payload?.frame_b64} onClick={() => downloadFrame(payload?.frame_b64, "ai")}>
            Save AI JPG
          </Button>
          {!compact && (
            <Button size="sm" variant="secondary" onClick={() => setFullscreenOpen(true)}>
              Expand
            </Button>
          )}
        </div>
      </div>

      {showInspector && (
        <div className="space-y-2 rounded border border-[#243040] bg-[#0b0f14] p-2.5 text-xs">
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="font-semibold text-[#cbd5e1]">Live AI Detections:</span>
            {classCounts.length === 0 ? (
              <span className="text-[#93a1b3]">None</span>
            ) : (
              classCounts.map(([lbl, cnt]) => (
                <Badge key={lbl} tone="blue">
                  {lbl}: {cnt}
                </Badge>
              ))
            )}
          </div>
          {(payload?.objects?.length ?? 0) > 0 && (
            <div className="ds-table-wrapper max-h-36">
              <table className="text-left text-[11px]">
                <thead className="text-[#93a1b3]">
                  <tr>
                    <th scope="col" className="px-2 py-1">Track ID</th>
                    <th scope="col" className="px-2 py-1">Class</th>
                    <th scope="col" className="px-2 py-1">Confidence</th>
                    <th scope="col" className="px-2 py-1">Norm BBox (x, y, w, h)</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#19222d]">
                  {payload!.objects.map((o, idx) => (
                    <tr key={idx}>
                      <td className="px-2 py-1 font-mono text-[#cbd5e1]">{o.tracking_id ?? "-"}</td>
                      <td className="px-2 py-1 font-semibold text-[#9ee81f]">{o.label}</td>
                      <td className="px-2 py-1 font-mono tabular-nums text-[#cbd5e1]">{(o.confidence * 100).toFixed(1)}%</td>
                      <td className="px-2 py-1 font-mono tabular-nums text-[#93a1b3]">
                        {o.bbox.map((v) => v.toFixed(2)).join(", ")}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {!compact && fullscreenOpen && (
        <NativeDialog
          open={fullscreenOpen}
          title={`${cameraName} — Live Feed & AI Detection Output`}
          onClose={() => setFullscreenOpen(false)}
        >
          <CameraFeedViewer cameraId={cameraId} cameraName={cameraName} compact />
        </NativeDialog>
      )}
    </Card>
  );
};
