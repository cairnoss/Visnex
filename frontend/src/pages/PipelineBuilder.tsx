import React, { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { apiRequest } from "../services/api";
import { PipelineCanvas, PipelineGraphPayload } from "../pipeline-builder/PipelineCanvas";
import { Button } from "../components/ui/Primitives";

interface PipelineRecord {
  id: string;
  name: string;
  config: PipelineGraphPayload;
  is_template: boolean;
}

export const PipelineBuilderPage: React.FC = () => {
  const qc = useQueryClient();
  const [selectedId, setSelectedId] = useState<string>("");
  const [banner, setBanner] = useState<string>("");

  const { data: pipelines = [] } = useQuery({
    queryKey: ["pipelines"],
    queryFn: () => apiRequest<PipelineRecord[]>("/api/v1/pipelines"),
  });

  const active = pipelines.find((p) => p.id === (selectedId || pipelines[0]?.id));

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-[#e6edf3]">Visual Pipeline Builder</h1>
          <p className="text-xs text-[#93a1b3]">Drag-and-drop DeepStream DAG builder with live graph validation and one-click worker deployment</p>
        </div>
        <div className="flex items-center gap-2">
          <select
            aria-label="Select pipeline"
            value={active?.id || ""}
            onChange={(e) => setSelectedId(e.target.value)}
            className="rounded border border-[#2d3b4e] bg-[#131a22] px-3 py-1.5 text-sm text-[#e6edf3]"
          >
            {pipelines.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name} {p.is_template ? "(Template)" : ""}
              </option>
            ))}
          </select>
          {active && (
            <Button
              size="sm"
              variant="secondary"
              onClick={async () => {
                const dup = await apiRequest<PipelineRecord>(`/api/v1/pipelines/${active.id}/duplicate`, { method: "POST" });
                await qc.invalidateQueries({ queryKey: ["pipelines"] });
                setSelectedId(dup.id);
              }}
            >
              Duplicate
            </Button>
          )}
        </div>
      </div>

      {banner && <div className="rounded border border-[#76b900]/40 bg-[#76b900]/10 px-3 py-2 text-xs text-[#d9f99d]">{banner}</div>}

      {active && (
        <PipelineCanvas
          key={active.id}
          initialPipeline={active.config}
          onValidate={(cfg) => apiRequest("/api/v1/pipelines/validate", { method: "POST", body: JSON.stringify(cfg) })}
          onSave={async (cfg) => {
            await apiRequest(`/api/v1/pipelines/${active.id}`, {
              method: "PUT",
              body: JSON.stringify({ name: cfg.name, config: cfg }),
            });
            setBanner(`Saved pipeline '${cfg.name}'.`);
            qc.invalidateQueries({ queryKey: ["pipelines"] });
          }}
          onDeploy={async (cfg) => {
            await apiRequest(`/api/v1/pipelines/${active.id}`, {
              method: "PUT",
              body: JSON.stringify({ name: cfg.name, config: cfg }),
            });
            const dep = await apiRequest<{ worker_pid: number }>(`/api/v1/pipelines/${active.id}/deploy`, { method: "POST" });
            setBanner(`Deployed worker PID ${dep.worker_pid} for '${cfg.name}'.`);
            qc.invalidateQueries({ queryKey: ["deployments"] });
          }}
        />
      )}
    </div>
  );
};
