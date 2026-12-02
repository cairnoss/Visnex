import React, { useEffect, useRef, useState } from "react";
import { Badge, Button } from "../components/ui/Primitives";
import { buildWsUrl } from "../services/api";

export interface ROIData {
  id?: string;
  name: string;
  roi_type:
    | "polygon"
    | "rectangle"
    | "restricted_zone"
    | "entry_exit_line"
    | "counting_line"
    | "parking_zone";
  points: number[][];
  color: string;
  assigned_logic_ids: string[];
}

interface LiveFramePayload {
  raw_frame_b64?: string;
  frame_b64?: string;
  width?: number;
  height?: number;
  fps?: number;
  runtime_mode?: string;
  has_annotated?: boolean;
}

interface Props {
  cameraId?: string;
  cameraName?: string;
  snapshotUrl?: string;
  rois: ROIData[];
  logicModules: Array<{ id: string; name: string }>;
  onSave: (rois: ROIData[]) => Promise<void>;
}

function clamp01(val: number): number {
  return Math.min(1, Math.max(0, Number(val.toFixed(4))));
}

function toNormalizedPoint(
  e: React.MouseEvent<SVGSVGElement>,
  svg: SVGSVGElement | null
): [number, number] | null {
  if (!svg) return null;
  const rect = svg.getBoundingClientRect();
  if (!rect.width || !rect.height) return null;
  return [
    clamp01((e.clientX - rect.left) / rect.width),
    clamp01((e.clientY - rect.top) / rect.height),
  ];
}

export const RoiCanvasEditor: React.FC<Props> = ({
  cameraId,
  cameraName,
  snapshotUrl,
  rois: initialRois,
  logicModules,
  onSave,
}) => {
  const [rois, setRois] = useState<ROIData[]>(initialRois);
  const [tool, setTool] = useState<ROIData["roi_type"]>("restricted_zone");
  const [draftPoints, setDraftPoints] = useState<number[][]>([]);
  const [hoverPoint, setHoverPoint] = useState<[number, number] | null>(null);
  const [roiName, setRoiName] = useState("Zone 1");
  const [roiColor, setRoiColor] = useState("#76B900");
  const [saving, setSaving] = useState(false);

  const [connState, setConnState] = useState<"connecting" | "live" | "reconnecting">("connecting");
  const [liveFrame, setLiveFrame] = useState<LiveFramePayload | null>(null);
  const [frozen, setFrozen] = useState(false);
  const [frozenSrc, setFrozenSrc] = useState<string | null>(null);
  const [feedSource, setFeedSource] = useState<"raw" | "ai">("raw");
  const [aspectRatio, setAspectRatio] = useState<number>(16 / 9);

  const svgRef = useRef<SVGSVGElement>(null);
  const isLine = tool === "entry_exit_line" || tool === "counting_line";

  useEffect(() => {
    setRois(initialRois);
  }, [initialRois]);

  useEffect(() => {
    if (!cameraId) return;
    let closed = false;
    let ws: WebSocket | null = null;
    let retryTimer: number | undefined;

    const connect = () => {
      if (closed) return;
      setConnState((prev) => (prev === "live" ? "reconnecting" : "connecting"));
      ws = new WebSocket(buildWsUrl(`/ws/streams/${cameraId}?feed=both`));
      ws.onmessage = (evt) => {
        try {
          const data = JSON.parse(evt.data) as LiveFramePayload;
          setLiveFrame(data);
          setConnState("live");
          if (data.width && data.height && data.width > 0 && data.height > 0) {
            setAspectRatio(data.width / data.height);
          }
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
  }, [cameraId]);

  const liveSrc =
    feedSource === "ai" && liveFrame?.frame_b64
      ? `data:image/jpeg;base64,${liveFrame.frame_b64}`
      : liveFrame?.raw_frame_b64
        ? `data:image/jpeg;base64,${liveFrame.raw_frame_b64}`
        : liveFrame?.frame_b64
          ? `data:image/jpeg;base64,${liveFrame.frame_b64}`
          : null;

  const backdropSrc = frozen && frozenSrc ? frozenSrc : liveSrc || snapshotUrl || null;

  const handleSvgClick = (e: React.MouseEvent<SVGSVGElement>) => {
    const pt = toNormalizedPoint(e, svgRef.current);
    if (!pt) return;
    const [nx, ny] = pt;

    // Deduplicate rapid double-clicks near the previous vertex
    const prev = draftPoints[draftPoints.length - 1];
    if (prev && Math.hypot(prev[0] - nx, prev[1] - ny) < 0.003) {
      return;
    }

    const next = [...draftPoints, [nx, ny]];

    if (tool === "rectangle" && next.length === 2) {
      const [p1, p2] = next;
      const poly = [
        [p1[0], p1[1]],
        [p2[0], p1[1]],
        [p2[0], p2[1]],
        [p1[0], p2[1]],
      ];
      setRois([...rois, { name: roiName, roi_type: tool, points: poly, color: roiColor, assigned_logic_ids: [] }]);
      setDraftPoints([]);
      setRoiName(`Zone ${rois.length + 2}`);
      return;
    }

    if (isLine && next.length === 2) {
      setRois([...rois, { name: roiName, roi_type: tool, points: next, color: "#F59E0B", assigned_logic_ids: [] }]);
      setDraftPoints([]);
      setRoiName(`Line ${rois.length + 2}`);
      return;
    }

    setDraftPoints(next);
  };

  const finishPolygon = () => {
    if (draftPoints.length < 3) return;
    setRois([
      ...rois,
      { name: roiName, roi_type: tool, points: draftPoints, color: roiColor, assigned_logic_ids: [] },
    ]);
    setDraftPoints([]);
    setRoiName(`Zone ${rois.length + 2}`);
  };

  const toggleLogic = (idx: number, logicId: string) => {
    const updated = [...rois];
    const cur = updated[idx].assigned_logic_ids || [];
    updated[idx] = {
      ...updated[idx],
      assigned_logic_ids: cur.includes(logicId) ? cur.filter((x) => x !== logicId) : [...cur, logicId],
    };
    setRois(updated);
  };

  const toggleFreeze = () => {
    if (frozen) {
      setFrozen(false);
      setFrozenSrc(null);
      return;
    }
    const snap = liveSrc || backdropSrc;
    if (snap) {
      setFrozenSrc(snap);
      setFrozen(true);
    }
  };

  return (
    <div className="grid gap-4 lg:grid-cols-3">
      <div className="lg:col-span-2 space-y-3">
        {cameraId && (
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-[#243040] bg-[#0b0f14] px-3 py-2 text-xs">
            <div className="flex flex-wrap items-center gap-2">
              <Badge tone={connState === "live" ? "green" : "amber"}>
                {connState === "live" ? "LIVE" : connState === "reconnecting" ? "Reconnecting…" : "Connecting…"}
              </Badge>
              {liveFrame && (
                <Badge tone="blue">
                  {liveFrame.runtime_mode === "direct_preview" ? "Direct RTSP" : liveFrame.runtime_mode || "stream"} •{" "}
                  {liveFrame.fps ?? 0} FPS
                </Badge>
              )}
              {frozen && <Badge tone="amber">FROZEN</Badge>}
            </div>
            <div className="flex flex-wrap items-center gap-2">
              {liveFrame?.has_annotated && (
                <Button
                  size="sm"
                  variant="secondary"
                  onClick={() => setFeedSource((prev) => (prev === "raw" ? "ai" : "raw"))}
                >
                  {feedSource === "raw" ? "Show AI Output" : "Show Raw Feed"}
                </Button>
              )}
              <Button size="sm" variant="secondary" disabled={!backdropSrc} onClick={toggleFreeze}>
                {frozen ? "Resume Live" : "Freeze Frame"}
              </Button>
            </div>
          </div>
        )}

        <div className="flex flex-wrap items-center gap-2 rounded-md border border-[#243040] bg-[#0b0f14] p-2.5">
          <select
            aria-label="ROI shape type"
            value={tool}
            onChange={(e) => {
              setTool(e.target.value as ROIData["roi_type"]);
              setDraftPoints([]);
            }}
            className="rounded border border-[#2d3b4e] bg-[#131a22] px-2.5 py-1.5 text-xs text-[#e6edf3]"
          >
            <option value="restricted_zone">Restricted Zone (Polygon)</option>
            <option value="polygon">Polygon Region</option>
            <option value="rectangle">Rectangle (2 clicks)</option>
            <option value="parking_zone">Parking Zone</option>
            <option value="entry_exit_line">Entry/Exit Line (2 clicks)</option>
            <option value="counting_line">Directional Counting Line (2 clicks)</option>
          </select>
          <input
            type="text"
            aria-label="New region name"
            value={roiName}
            onChange={(e) => setRoiName(e.target.value)}
            className="w-36 rounded border border-[#2d3b4e] bg-[#131a22] px-2.5 py-1.5 text-xs text-[#e6edf3]"
          />
          <input
            type="color"
            aria-label="Region color"
            value={roiColor}
            onChange={(e) => setRoiColor(e.target.value)}
            className="h-7 w-9 cursor-pointer rounded border border-[#2d3b4e] bg-transparent"
          />
          {!isLine && tool !== "rectangle" && draftPoints.length >= 3 && (
            <Button size="sm" onClick={finishPolygon}>
              Complete Polygon ({draftPoints.length} pts)
            </Button>
          )}
          {draftPoints.length > 0 && (
            <Button size="sm" variant="secondary" onClick={() => setDraftPoints((prev) => prev.slice(0, -1))}>
              Undo Point
            </Button>
          )}
          {draftPoints.length > 0 && (
            <Button size="sm" variant="ghost" onClick={() => setDraftPoints([])}>
              Clear Draft
            </Button>
          )}
        </div>

        <div
          style={{ aspectRatio }}
          className="relative max-h-[65vh] w-full overflow-hidden rounded-lg border border-[#243040] bg-[#070a0e]"
        >
          {backdropSrc && (
            <img
              src={backdropSrc}
              alt={cameraId ? `Live camera feed for ${cameraName || cameraId}` : "Camera ROI backdrop"}
              draggable={false}
              onLoad={(e) => {
                const img = e.currentTarget;
                if (img.naturalWidth > 0 && img.naturalHeight > 0) {
                  setAspectRatio(img.naturalWidth / img.naturalHeight);
                }
              }}
              className="pointer-events-none h-full w-full select-none object-fill"
            />
          )}
          {cameraId && !backdropSrc && (
            <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center gap-1 px-4 text-center text-xs text-[#93a1b3]">
              <span className="text-[#e6edf3]">
                Connecting to live feed for {cameraName || cameraId}…
              </span>
              <span>You can wait for video to appear or click directly on the canvas to trace ROIs.</span>
            </div>
          )}
          <svg
            ref={svgRef}
            viewBox="0 0 1 1"
            preserveAspectRatio="none"
            onClick={handleSvgClick}
            onDoubleClick={() => {
              if (!isLine && tool !== "rectangle" && draftPoints.length >= 3) {
                finishPolygon();
              }
            }}
            onMouseMove={(e) => {
              const pt = toNormalizedPoint(e, svgRef.current);
              if (pt) setHoverPoint(pt);
            }}
            onMouseLeave={() => setHoverPoint(null)}
            className="absolute inset-0 h-full w-full cursor-crosshair"
          >
            {rois.map((r, i) => {
              const pts = r.points.map((p) => p.join(",")).join(" ");
              const line = r.roi_type === "entry_exit_line" || r.roi_type === "counting_line";
              const labelAnchor = r.points[0];
              if (line && r.points.length >= 2) {
                return (
                  <g key={i}>
                    <line
                      x1={r.points[0][0]}
                      y1={r.points[0][1]}
                      x2={r.points[1][0]}
                      y2={r.points[1][1]}
                      stroke={r.color}
                      strokeWidth={0.008}
                    />
                    {r.points.map((p, pi) => (
                      <circle key={pi} cx={p[0]} cy={p[1]} r={0.009} fill={r.color} stroke="#0b0f14" strokeWidth={0.003} />
                    ))}
                    {labelAnchor && (
                      <text
                        x={Math.min(0.92, labelAnchor[0] + 0.01)}
                        y={Math.max(0.04, labelAnchor[1] - 0.01)}
                        fill="#ffffff"
                        stroke="#0b0f14"
                        strokeWidth={0.006}
                        paintOrder="stroke"
                        fontSize={0.028}
                        fontWeight={600}
                      >
                        {r.name}
                      </text>
                    )}
                  </g>
                );
              }
              const cx =
                r.points.length > 0
                  ? r.points.reduce((acc, p) => acc + p[0], 0) / r.points.length
                  : 0.5;
              const cy =
                r.points.length > 0
                  ? r.points.reduce((acc, p) => acc + p[1], 0) / r.points.length
                  : 0.5;
              return (
                <g key={i}>
                  <polygon
                    points={pts}
                    fill={`${r.color}33`}
                    stroke={r.color}
                    strokeWidth={0.006}
                  />
                  {r.points.map((p, pi) => (
                    <circle key={pi} cx={p[0]} cy={p[1]} r={0.008} fill={r.color} stroke="#0b0f14" strokeWidth={0.0025} />
                  ))}
                  {r.points.length > 0 && (
                    <text
                      x={Math.min(0.92, Math.max(0.02, cx))}
                      y={Math.min(0.96, Math.max(0.04, cy))}
                      textAnchor="middle"
                      fill="#ffffff"
                      stroke="#0b0f14"
                      strokeWidth={0.006}
                      paintOrder="stroke"
                      fontSize={0.028}
                      fontWeight={600}
                    >
                      {r.name}
                    </text>
                  )}
                </g>
              );
            })}

            {tool === "rectangle" && draftPoints.length === 1 && hoverPoint && (
              <rect
                x={Math.min(draftPoints[0][0], hoverPoint[0])}
                y={Math.min(draftPoints[0][1], hoverPoint[1])}
                width={Math.abs(hoverPoint[0] - draftPoints[0][0])}
                height={Math.abs(hoverPoint[1] - draftPoints[0][1])}
                fill="#38BDF822"
                stroke="#38BDF8"
                strokeWidth={0.005}
                strokeDasharray="0.015 0.01"
              />
            )}

            {isLine && draftPoints.length === 1 && hoverPoint && (
              <line
                x1={draftPoints[0][0]}
                y1={draftPoints[0][1]}
                x2={hoverPoint[0]}
                y2={hoverPoint[1]}
                stroke="#F59E0B"
                strokeWidth={0.006}
                strokeDasharray="0.015 0.01"
              />
            )}

            {!isLine && tool !== "rectangle" && draftPoints.length >= 1 && hoverPoint && (
              <>
                <line
                  x1={draftPoints[draftPoints.length - 1][0]}
                  y1={draftPoints[draftPoints.length - 1][1]}
                  x2={hoverPoint[0]}
                  y2={hoverPoint[1]}
                  stroke="#38BDF8"
                  strokeWidth={0.005}
                  strokeDasharray="0.015 0.01"
                />
                {draftPoints.length >= 2 && (
                  <line
                    x1={hoverPoint[0]}
                    y1={hoverPoint[1]}
                    x2={draftPoints[0][0]}
                    y2={draftPoints[0][1]}
                    stroke="#38BDF8"
                    strokeOpacity={0.5}
                    strokeWidth={0.004}
                    strokeDasharray="0.01 0.01"
                  />
                )}
              </>
            )}

            {draftPoints.length > 0 && (
              <g>
                <polyline
                  points={draftPoints.map((p) => p.join(",")).join(" ")}
                  fill="none"
                  stroke="#38BDF8"
                  strokeWidth={0.006}
                  strokeDasharray="0.015 0.01"
                />
                {draftPoints.map((p, idx) => (
                  <circle key={idx} cx={p[0]} cy={p[1]} r={0.009} fill="#38BDF8" stroke="#0b0f14" strokeWidth={0.003} />
                ))}
              </g>
            )}
          </svg>
        </div>
      </div>

      <div className="space-y-3">
        <div className="flex items-center justify-between">
          <h2 className="text-sm font-semibold text-[#e6edf3]">Configured Regions ({rois.length})</h2>
          <Button
            size="sm"
            disabled={saving}
            onClick={async () => {
              setSaving(true);
              try {
                await onSave(rois);
              } finally {
                setSaving(false);
              }
            }}
          >
            {saving ? "Saving…" : "Save ROIs"}
          </Button>
        </div>

        <div className="max-h-96 space-y-2 overflow-y-auto pr-1">
          {rois.length === 0 && (
            <p className="text-xs text-[#93a1b3]">
              Click on the live camera feed to draw normalized [0..1] regions or virtual lines. Double-click or click Complete Polygon to close polygons.
            </p>
          )}
          {rois.map((r, idx) => (
            <div key={idx} className="rounded-md border border-[#243040] bg-[#0b0f14] p-2.5 space-y-2">
              <div className="flex items-center justify-between gap-2">
                <input
                  type="text"
                  value={r.name}
                  onChange={(e) => {
                    const copy = [...rois];
                    copy[idx] = { ...copy[idx], name: e.target.value };
                    setRois(copy);
                  }}
                  className="w-full rounded border border-[#2d3b4e] bg-[#131a22] px-2 py-1 text-xs text-[#e6edf3]"
                />
                <Button
                  size="sm"
                  variant="danger"
                  onClick={() => setRois(rois.filter((_, i) => i !== idx))}
                >
                  Delete
                </Button>
              </div>
              <div className="text-[11px] text-[#93a1b3]">
                {r.roi_type} • {r.points.length} vertices
              </div>
              <div className="flex flex-wrap gap-1.5">
                {logicModules.map((lm) => {
                  const active = r.assigned_logic_ids.includes(lm.id);
                  return (
                    <button
                      key={lm.id}
                      type="button"
                      onClick={() => toggleLogic(idx, lm.id)}
                      className={`rounded px-1.5 py-0.5 text-[10px] border cursor-pointer ${
                        active
                          ? "border-[#76b900] bg-[#76b900]/20 text-[#9ee81f]"
                          : "border-[#2d3b4e] bg-[#131a22] text-[#93a1b3]"
                      }`}
                    >
                      {lm.name}
                    </button>
                  );
                })}
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
};
