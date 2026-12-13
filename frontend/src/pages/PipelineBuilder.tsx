import React, { useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { apiRequest } from "../services/api";
import { PipelineBuilderResources } from "../pipeline-builder/NodeConfigInspector";
import { PipelineCanvas, PipelineGraphPayload } from "../pipeline-builder/PipelineCanvas";
import { Button, Card } from "../components/ui/Primitives";

interface PipelineRecord {
  id: string;
  name: string;
  config: PipelineGraphPayload;
  is_template: boolean;
}

export const PipelineBuilderPage: React.FC = () => {
  const qc = useQueryClient();
  const [selection, setSelection] = useState<{ id: string; editorKey?: string }>({ id: "" });
  const [banner, setBanner] = useState<string>("");
  const [errorBanner, setErrorBanner] = useState<string>("");
  const [deleting, setDeleting] = useState(false);
  const [copying, setCopying] = useState(false);
  const pendingCopy = useRef<Promise<PipelineRecord> | null>(null);
  const editorRevision = useRef(0);

  const { data: pipelines = [] } = useQuery({
    queryKey: ["pipelines"],
    queryFn: () => apiRequest<PipelineRecord[]>("/api/v1/pipelines"),
  });

  const { data: cameras = [] } = useQuery({
    queryKey: ["cameras"],
    queryFn: () => apiRequest<PipelineBuilderResources["cameras"]>("/api/v1/cameras"),
  });

  const { data: models = [] } = useQuery({
    queryKey: ["ai-models"],
    queryFn: () => apiRequest<PipelineBuilderResources["models"]>("/api/v1/models"),
  });

  const { data: logicModules = [] } = useQuery({
    queryKey: ["logic-modules"],
    queryFn: () => apiRequest<PipelineBuilderResources["logicModules"]>("/api/v1/logic"),
  });

  const { data: nativePlugins = [] } = useQuery({
    queryKey: ["native-plugins"],
    queryFn: () => apiRequest<PipelineBuilderResources["nativePlugins"]>("/api/v1/native-plugins"),
  });

  const resources: PipelineBuilderResources = { cameras, models, logicModules, nativePlugins };
  const active = pipelines.find((p) => p.id === (selection.id || pipelines[0]?.id));
  const selectPipeline = (id: string) => {
    editorRevision.current += 1;
    setSelection({ id, editorKey: `editor-${editorRevision.current}` });
  };

  const copyTemplate = (template: PipelineRecord, cfg: PipelineGraphPayload) => {
    if (pendingCopy.current) return pendingCopy.current;
    const name = cfg.name === template.name ? `${template.name.slice(0, 121)} (Copy)` : cfg.name;
    setCopying(true);
    setErrorBanner("");
    const request = apiRequest<PipelineRecord>("/api/v1/pipelines", {
      method: "POST",
      body: JSON.stringify({ name, description: cfg.description, config: cfg }),
    }).then((result) => {
      const copy = { ...result, is_template: false };
      void qc.cancelQueries({ queryKey: ["pipelines"] });
      qc.setQueryData<PipelineRecord[]>(["pipelines"], (current) => [...(current ?? []), copy]);
      setSelection({ id: copy.id, editorKey: selection.editorKey || template.id });
      setBanner(`Created pipeline '${copy.name}' from template '${template.name}'.`);
      return copy;
    }).finally(() => {
      pendingCopy.current = null;
      setCopying(false);
    });
    pendingCopy.current = request;
    return request;
  };

  const savePipeline = async (pipeline: PipelineRecord, cfg: PipelineGraphPayload) => {
    const target = pipeline.is_template ? await copyTemplate(pipeline, cfg) : pipeline;
    const name = pipeline.is_template && cfg.name === pipeline.name ? target.name : cfg.name;
    await apiRequest(`/api/v1/pipelines/${target.id}`, {
      method: "PUT",
      body: JSON.stringify({ name, description: cfg.description, config: cfg }),
    });
    void qc.invalidateQueries({ queryKey: ["pipelines"] });
    return { id: target.id, name };
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-[#e6edf3]">Visual Pipeline Builder</h1>
          <p className="text-xs text-[#93a1b3]">Drag-and-drop DeepStream DAG builder with live graph validation and one-click worker deployment</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <select
            aria-label="Select pipeline"
            value={active?.id || ""}
            disabled={copying}
            onChange={(e) => selectPipeline(e.target.value)}
            className="rounded border border-[#2d3b4e] bg-[#131a22] px-3 py-1.5 text-sm text-[#e6edf3]"
          >
            {pipelines.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name} {p.is_template ? "(Template)" : ""}
              </option>
            ))}
          </select>
          {active && (
            <>
              <Button
                size="sm"
                variant="secondary"
                disabled={deleting || copying}
                onClick={async () => {
                  setErrorBanner("");
                  try {
                    const dup = await apiRequest<PipelineRecord>(`/api/v1/pipelines/${active.id}/duplicate`, { method: "POST" });
                    await qc.invalidateQueries({ queryKey: ["pipelines"] });
                    selectPipeline(dup.id);
                  } catch (err) {
                    setErrorBanner(err instanceof Error ? err.message : "Failed to duplicate pipeline.");
                  }
                }}
              >
                Duplicate
              </Button>
              <Button
                size="sm"
                variant="danger"
                disabled={deleting || copying}
                onClick={async () => {
                  setDeleting(true);
                  setErrorBanner("");
                  setBanner("");
                  try {
                    await apiRequest(`/api/v1/pipelines/${active.id}`, { method: "DELETE" });
                    selectPipeline("");
                    setBanner(`Deleted pipeline '${active.name}'.`);
                    await Promise.all([
                      qc.invalidateQueries({ queryKey: ["pipelines"] }),
                      qc.invalidateQueries({ queryKey: ["deployments"] }),
                      qc.invalidateQueries({ queryKey: ["active-streams"] }),
                      qc.invalidateQueries({ queryKey: ["cameras"] }),
                    ]);
                  } catch (err) {
                    setErrorBanner(err instanceof Error ? err.message : "Failed to delete pipeline.");
                  } finally {
                    setDeleting(false);
                  }
                }}
              >
                {deleting ? "Deleting…" : "Delete Pipeline"}
              </Button>
            </>
          )}
        </div>
      </div>

      {banner && <div className="rounded border border-[#76b900]/40 bg-[#76b900]/10 px-3 py-2 text-xs text-[#d9f99d]">{banner}</div>}
      {errorBanner && (
        <div role="alert" className="rounded border border-[#ef4444]/40 bg-[#ef4444]/10 px-3 py-2 text-xs text-[#fca5a5]">
          {errorBanner}
        </div>
      )}

      {active ? (
        <PipelineCanvas
          key={selection.editorKey || active.id}
          initialPipeline={active.config}
          resources={resources}
          savingCopy={copying}
          onFirstEdit={active.is_template && !deleting ? async (cfg) => {
            try {
              await copyTemplate(active, cfg);
            } catch (err) {
              setErrorBanner(err instanceof Error ? err.message : "Failed to create a template copy.");
            }
          } : undefined}
          onValidate={(cfg) => apiRequest("/api/v1/pipelines/validate", { method: "POST", body: JSON.stringify(cfg) })}
          onSave={async (cfg) => {
            setErrorBanner("");
            const saved = await savePipeline(active, cfg);
            setBanner(`Saved pipeline '${saved.name}'.`);
          }}
          onDeploy={async (cfg) => {
            setErrorBanner("");
            const saved = await savePipeline(active, cfg);
            const dep = await apiRequest<{ worker_pid: number }>(`/api/v1/pipelines/${saved.id}/deploy`, { method: "POST" });
            setBanner(`Deployed worker PID ${dep.worker_pid} for '${saved.name}'.`);
            qc.invalidateQueries({ queryKey: ["deployments"] });
          }}
        />
      ) : (
        <Card>
          <p className="text-sm text-[#93a1b3]">No pipelines found. Use Cameras -&gt; Run AI to auto-create one or import a pipeline.</p>
        </Card>
      )}
    </div>
  );
};
