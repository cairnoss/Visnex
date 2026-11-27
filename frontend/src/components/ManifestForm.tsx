import React from "react";

export interface ManifestParamDef {
  type:
    | "string"
    | "integer"
    | "float"
    | "number"
    | "boolean"
    | "dropdown"
    | "multi_select"
    | "polygon"
    | "line"
    | "duration"
    | "object_class"
    | "camera"
    | "color"
    | "schedule";
  label?: string;
  description?: string;
  default?: unknown;
  required?: boolean;
  min?: number;
  max?: number;
  step?: number;
  options?: Array<string | { label: string; value: string }>;
}

interface Props {
  parameters: Record<string, ManifestParamDef>;
  value: Record<string, unknown>;
  onChange: (next: Record<string, unknown>) => void;
  availableRois?: Array<{ id: string; name: string; roi_type: string }>;
  availableCameras?: Array<{ id: string; name: string }>;
}

const inputCls =
  "w-full rounded-md border border-[#2d3b4e] bg-[#0b0f14] px-3 py-1.5 text-sm text-[#e6edf3] focus:border-[#76b900] focus:outline-none";

export const ManifestForm: React.FC<Props> = ({
  parameters,
  value,
  onChange,
  availableRois = [],
  availableCameras = [],
}) => {
  const entries = Object.entries(parameters || {});
  if (entries.length === 0) {
    return <p className="text-xs text-[#93a1b3]">This module exposes no configurable parameters.</p>;
  }

  const update = (key: string, val: unknown) => {
    onChange({ ...value, [key]: val });
  };

  return (
    <div className="space-y-3">
      {entries.map(([key, def]) => {
        const cur = value[key] !== undefined ? value[key] : def.default;
        const fieldId = `param-${key}`;
        const label = def.label || key;

        if (def.type === "boolean") {
          return (
            <label key={key} htmlFor={fieldId} className="flex items-center gap-2.5 text-sm text-[#e6edf3] cursor-pointer">
              <input
                id={fieldId}
                type="checkbox"
                checked={Boolean(cur)}
                onChange={(e) => update(key, e.target.checked)}
                className="h-4 w-4 rounded"
              />
              <span>{label}</span>
            </label>
          );
        }

        if (def.type === "integer" || def.type === "float" || def.type === "number" || def.type === "duration") {
          return (
            <div key={key}>
              <label htmlFor={fieldId} className="mb-1 block text-xs font-medium text-[#cbd5e1]">
                {label}
              </label>
              <input
                id={fieldId}
                type="number"
                className={inputCls}
                value={cur === undefined || cur === null ? "" : String(cur)}
                min={def.min}
                max={def.max}
                step={def.step ?? (def.type === "integer" ? 1 : 0.1)}
                onChange={(e) => {
                  const num = def.type === "integer" ? parseInt(e.target.value, 10) : parseFloat(e.target.value);
                  update(key, Number.isNaN(num) ? 0 : num);
                }}
              />
            </div>
          );
        }

        if (def.type === "dropdown") {
          return (
            <div key={key}>
              <label htmlFor={fieldId} className="mb-1 block text-xs font-medium text-[#cbd5e1]">
                {label}
              </label>
              <select
                id={fieldId}
                className={inputCls}
                value={String(cur ?? "")}
                onChange={(e) => update(key, e.target.value)}
              >
                {(def.options || []).map((opt) => {
                  const v = typeof opt === "string" ? opt : opt.value;
                  const l = typeof opt === "string" ? opt : opt.label;
                  return (
                    <option key={v} value={v}>
                      {l}
                    </option>
                  );
                })}
              </select>
            </div>
          );
        }

        if (def.type === "multi_select" || def.type === "object_class") {
          const selected = Array.isArray(cur) ? cur.map(String) : [];
          const opts = (def.options || ["person", "car", "truck", "bus", "motorcycle"]).map((o) =>
            typeof o === "string" ? { label: o, value: o } : o
          );
          return (
            <fieldset key={key} className="rounded-md border border-[#243040] p-2.5">
              <legend className="px-1 text-xs font-medium text-[#cbd5e1]">{label}</legend>
              <div className="flex flex-wrap gap-2">
                {opts.map((opt) => {
                  const checked = selected.includes(opt.value);
                  return (
                    <label key={opt.value} className="flex items-center gap-1.5 text-xs text-[#e6edf3] cursor-pointer">
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={(e) => {
                          const next = e.target.checked
                            ? [...selected, opt.value]
                            : selected.filter((x) => x !== opt.value);
                          update(key, next);
                        }}
                      />
                      <span>{opt.label}</span>
                    </label>
                  );
                })}
              </div>
            </fieldset>
          );
        }

        if (def.type === "polygon" || def.type === "line") {
          const filtered = availableRois.filter((r) =>
            def.type === "line"
              ? r.roi_type === "entry_exit_line" || r.roi_type === "counting_line"
              : r.roi_type !== "entry_exit_line" && r.roi_type !== "counting_line"
          );
          return (
            <div key={key}>
              <label htmlFor={fieldId} className="mb-1 block text-xs font-medium text-[#cbd5e1]">
                {label}
              </label>
              {filtered.length > 0 ? (
                <select
                  id={fieldId}
                  className={inputCls}
                  value={String(cur ?? "")}
                  onChange={(e) => update(key, e.target.value)}
                >
                  <option value="">All / Auto-select</option>
                  {filtered.map((r) => (
                    <option key={r.id} value={r.id}>
                      {r.name} ({r.roi_type})
                    </option>
                  ))}
                </select>
              ) : (
                <input
                  id={fieldId}
                  type="text"
                  className={inputCls}
                  placeholder={`Enter ${def.type} ROI ID`}
                  value={String(cur ?? "")}
                  onChange={(e) => update(key, e.target.value)}
                />
              )}
            </div>
          );
        }

        if (def.type === "camera") {
          return (
            <div key={key}>
              <label htmlFor={fieldId} className="mb-1 block text-xs font-medium text-[#cbd5e1]">
                {label}
              </label>
              <select
                id={fieldId}
                className={inputCls}
                value={String(cur ?? "")}
                onChange={(e) => update(key, e.target.value)}
              >
                <option value="">Select camera…</option>
                {availableCameras.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.name}
                  </option>
                ))}
              </select>
            </div>
          );
        }

        if (def.type === "color") {
          return (
            <div key={key} className="flex items-center gap-3">
              <label htmlFor={fieldId} className="text-xs font-medium text-[#cbd5e1]">
                {label}
              </label>
              <input
                id={fieldId}
                type="color"
                value={String(cur ?? "#76b900")}
                onChange={(e) => update(key, e.target.value)}
                className="h-8 w-12 cursor-pointer rounded border border-[#2d3b4e] bg-transparent"
              />
              <span className="font-mono text-xs text-[#93a1b3]">{String(cur ?? "#76b900")}</span>
            </div>
          );
        }

        if (def.type === "schedule") {
          const sched = (typeof cur === "object" && cur !== null
            ? cur
            : { start: "08:00", end: "18:00" }) as { start?: string; end?: string };
          return (
            <fieldset key={key} className="rounded-md border border-[#243040] p-2.5">
              <legend className="px-1 text-xs font-medium text-[#cbd5e1]">{label}</legend>
              <div className="grid grid-cols-2 gap-2">
                <input
                  type="time"
                  aria-label={`${label} start`}
                  className={inputCls}
                  value={sched.start || "08:00"}
                  onChange={(e) => update(key, { ...sched, start: e.target.value })}
                />
                <input
                  type="time"
                  aria-label={`${label} end`}
                  className={inputCls}
                  value={sched.end || "18:00"}
                  onChange={(e) => update(key, { ...sched, end: e.target.value })}
                />
              </div>
            </fieldset>
          );
        }

        return (
          <div key={key}>
            <label htmlFor={fieldId} className="mb-1 block text-xs font-medium text-[#cbd5e1]">
              {label}
            </label>
            <input
              id={fieldId}
              type="text"
              className={inputCls}
              value={String(cur ?? "")}
              onChange={(e) => update(key, e.target.value)}
            />
          </div>
        );
      })}
    </div>
  );
};
