import React, { useRef, useState } from "react";
import { Button } from "../components/ui/Primitives";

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

interface Props {
  snapshotUrl?: string;
  rois: ROIData[];
  logicModules: Array<{ id: string; name: string }>;
  onSave: (rois: ROIData[]) => Promise<void>;
}

export const RoiCanvasEditor: React.FC<Props> = ({
  snapshotUrl,
  rois: initialRois,
  logicModules,
  onSave,
}) => {
  const [rois, setRois] = useState<ROIData[]>(initialRois);
  const [tool, setTool] = useState<ROIData["roi_type"]>("restricted_zone");
  const [draftPoints, setDraftPoints] = useState<number[][]>([]);
  const [roiName, setRoiName] = useState("Zone 1");
  const [roiColor, setRoiColor] = useState("#76B900");
  const [saving, setSaving] = useState(false);
  const svgRef = useRef<SVGSVGElement>(null);

  const isLine = tool === "entry_exit_line" || tool === "counting_line";

  const handleSvgClick = (e: React.MouseEvent<SVGSVGElement>) => {
    const svg = svgRef.current;
    if (!svg) return;
    const rect = svg.getBoundingClientRect();
    const nx = Number(((e.clientX - rect.left) / rect.width).toFixed(4));
    const ny = Number(((e.clientY - rect.top) / rect.height).toFixed(4));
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

  return (
    <div className="grid gap-4 lg:grid-cols-3">
      <div className="lg:col-span-2 space-y-3">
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
            <Button size="sm" variant="ghost" onClick={() => setDraftPoints([])}>
              Clear Draft
            </Button>
          )}
        </div>

        <div className="relative aspect-video w-full overflow-hidden rounded-lg border border-[#243040] bg-[#070a0e]">
          {snapshotUrl && (
            <img src={snapshotUrl} alt="Camera ROI backdrop" className="h-full w-full object-fill opacity-85" />
          )}
          <svg
            ref={svgRef}
            viewBox="0 0 1 1"
            preserveAspectRatio="none"
            onClick={handleSvgClick}
            className="absolute inset-0 h-full w-full cursor-crosshair"
          >
            {rois.map((r, i) => {
              const pts = r.points.map((p) => p.join(",")).join(" ");
              const line = r.roi_type === "entry_exit_line" || r.roi_type === "counting_line";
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
                  </g>
                );
              }
              return (
                <polygon
                  key={i}
                  points={pts}
                  fill={`${r.color}33`}
                  stroke={r.color}
                  strokeWidth={0.006}
                />
              );
            })}
            {draftPoints.length > 0 && (
              <polyline
                points={draftPoints.map((p) => p.join(",")).join(" ")}
                fill="none"
                stroke="#38BDF8"
                strokeWidth={0.006}
                strokeDasharray="0.015 0.01"
              />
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
            <p className="text-xs text-[#93a1b3]">Click on the camera canvas to draw normalized [0..1] regions or virtual lines.</p>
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
