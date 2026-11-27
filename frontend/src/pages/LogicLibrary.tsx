import React, { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiRequest } from "../services/api";
import { Badge, Button, Card, NativeDialog } from "../components/ui/Primitives";
import { ManifestForm, ManifestParamDef } from "../components/ManifestForm";

interface LogicModuleItem {
  id: string;
  name: string;
  description: string;
  execution_mode: "metadata" | "probe";
  attach_point: string;
  trust_level: string;
  approved: boolean;
  active_version: string;
  is_builtin: boolean;
  manifest: { parameters?: Record<string, ManifestParamDef> };
}

export const LogicLibraryPage: React.FC = () => {
  const qc = useQueryClient();
  const [manifestFile, setManifestFile] = useState<File | null>(null);
  const [codeFile, setCodeFile] = useState<File | null>(null);
  const [previewMod, setPreviewMod] = useState<LogicModuleItem | null>(null);
  const [previewCfg, setPreviewCfg] = useState<Record<string, unknown>>({});
  const [msg, setMsg] = useState("");

  const { data: modules = [] } = useQuery({
    queryKey: ["logic-modules"],
    queryFn: () => apiRequest<LogicModuleItem[]>("/api/v1/logic"),
  });

  const upload = useMutation({
    mutationFn: async () => {
      if (!manifestFile || !codeFile) throw new Error("Select both manifest.json and Python file.");
      const fd = new FormData();
      fd.append("manifest_file", manifestFile);
      fd.append("code_file", codeFile);
      return apiRequest("/api/v1/logic/upload", { method: "POST", body: fd });
    },
    onSuccess: () => {
      setMsg("Logic module uploaded and manifest validated.");
      qc.invalidateQueries({ queryKey: ["logic-modules"] });
    },
    onError: (e: Error) => setMsg(e.message),
  });

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-xl font-semibold text-[#e6edf3]">Custom Logic &amp; Probe Library</h1>
        <p className="text-xs text-[#93a1b3]">Upload Mode A Python analytics modules or Mode B native DeepStream pad probes without rebuilding Docker</p>
      </div>

      <Card>
        <h2 className="mb-3 text-sm font-semibold text-[#e6edf3]">Upload Logic Module</h2>
        <div className="flex flex-wrap items-end gap-4">
          <div>
            <label className="mb-1 block text-xs text-[#93a1b3]">manifest.json</label>
            <input type="file" accept=".json" onChange={(e) => setManifestFile(e.target.files?.[0] || null)} className="text-xs text-[#cbd5e1]" />
          </div>
          <div>
            <label className="mb-1 block text-xs text-[#93a1b3]">Python Module (.py)</label>
            <input type="file" accept=".py" onChange={(e) => setCodeFile(e.target.files?.[0] || null)} className="text-xs text-[#cbd5e1]" />
          </div>
          <Button onClick={() => upload.mutate()} disabled={upload.isPending}>Upload Module</Button>
        </div>
        {msg && <p className="mt-2 text-xs text-[#7dd3fc]">{msg}</p>}
      </Card>

      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
        {modules.map((m) => (
          <Card key={m.id} className="space-y-2.5">
            <div className="flex items-start justify-between gap-2">
              <div>
                <h2 className="text-sm font-semibold text-[#e6edf3]">{m.name}</h2>
                <div className="font-mono text-[11px] text-[#93a1b3]">{m.id} • v{m.active_version}</div>
              </div>
              <div className="flex gap-1">
                <Badge tone={m.execution_mode === "probe" ? "amber" : "blue"}>
                  {m.execution_mode === "probe" ? "Mode B Probe" : "Mode A Logic"}
                </Badge>
                <Badge tone={m.approved ? "green" : "red"}>{m.approved ? "Approved" : "Pending"}</Badge>
              </div>
            </div>
            <p className="text-xs text-[#93a1b3]">{m.description}</p>
            <div className="text-[11px] font-mono text-[#cbd5e1]">Attach: {m.attach_point}</div>
            <div className="flex gap-2">
              <Button
                size="sm"
                variant="secondary"
                onClick={() => {
                  setPreviewMod(m);
                  setPreviewCfg({});
                }}
              >
                Inspect Form ({Object.keys(m.manifest?.parameters || {}).length})
              </Button>
              {!m.approved && (
                <Button
                  size="sm"
                  onClick={async () => {
                    await apiRequest(`/api/v1/logic/${m.id}/approve`, { method: "POST" });
                    qc.invalidateQueries({ queryKey: ["logic-modules"] });
                  }}
                >
                  Approve
                </Button>
              )}
            </div>
          </Card>
        ))}
      </div>

      <NativeDialog
        open={Boolean(previewMod)}
        title={previewMod ? `Manifest Form: ${previewMod.name}` : ""}
        onClose={() => setPreviewMod(null)}
      >
        {previewMod && (
          <div className="space-y-4">
            <ManifestForm
              parameters={previewMod.manifest?.parameters || {}}
              value={previewCfg}
              onChange={setPreviewCfg}
            />
            <pre className="rounded border border-[#243040] bg-[#0b0f14] p-2.5 font-mono text-xs text-[#9ee81f]">
              {JSON.stringify(previewCfg, null, 2)}
            </pre>
          </div>
        )}
      </NativeDialog>
    </div>
  );
};
