import React, { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { apiRequest } from "../services/api";
import { Badge, Button, Card } from "../components/ui/Primitives";

interface DeploymentItem {
  id: string;
  pipeline_id: string;
  pipeline_version: number;
  status: string;
  is_active?: boolean;
  runtime_mode: string;
  worker_pid: number | null;
  control_port: number | null;
  restart_count: number;
  last_error: string | null;
  metrics: { fps?: number };
  started_at: string;
  stopped_at?: string | null;
}

export const DeploymentsPage: React.FC = () => {
  const qc = useQueryClient();
  const [statusMsg, setStatusMsg] = useState("");
  const [errorMsg, setErrorMsg] = useState("");
  const [busyKey, setBusyKey] = useState<string | null>(null);

  const { data: deployments = [] } = useQuery({
    queryKey: ["deployments"],
    queryFn: () => apiRequest<DeploymentItem[]>("/api/v1/deployments"),
    refetchInterval: 3000,
  });

  const refreshAll = async () => {
    await Promise.all([
      qc.invalidateQueries({ queryKey: ["deployments"] }),
      qc.invalidateQueries({ queryKey: ["active-streams"] }),
      qc.invalidateQueries({ queryKey: ["monitoring-overview"] }),
    ]);
  };

  const action = async (pipelineId: string, op: "stop" | "restart" | "rollback", deploymentId: string) => {
    setBusyKey(`${op}:${deploymentId}`);
    setErrorMsg("");
    setStatusMsg("");
    try {
      await apiRequest(`/api/v1/pipelines/${pipelineId}/${op}`, { method: "POST" });
      setStatusMsg(`Executed ${op} on pipeline '${pipelineId}'.`);
      await refreshAll();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : `Failed to ${op} pipeline '${pipelineId}'.`);
    } finally {
      setBusyKey(null);
    }
  };

  const deleteOne = async (d: DeploymentItem) => {
    setBusyKey(`delete:${d.id}`);
    setErrorMsg("");
    setStatusMsg("");
    try {
      await apiRequest(`/api/v1/deployments/${d.id}`, { method: "DELETE" });
      setStatusMsg(`Deleted deployment for '${d.pipeline_id}' (v${d.pipeline_version}).`);
      await refreshAll();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to delete deployment.");
    } finally {
      setBusyKey(null);
    }
  };

  const cleanupInactive = async () => {
    setBusyKey("cleanup");
    setErrorMsg("");
    setStatusMsg("");
    try {
      const res = await apiRequest<{ deleted_count: number }>("/api/v1/deployments", { method: "DELETE" });
      setStatusMsg(`Cleaned up ${res.deleted_count} inactive deployment(s).`);
      await refreshAll();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to clean up inactive deployments.");
    } finally {
      setBusyKey(null);
    }
  };

  const inactiveCount = deployments.filter((d) => !d.is_active && d.status !== "running").length;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-[#e6edf3]">Pipeline Deployments &amp; Workers</h1>
          <p className="text-xs text-[#93a1b3]">Inspect isolated worker PIDs, restart counts, FPS, control deployment lifecycle, and clean up old runs</p>
        </div>
        <Button
          size="sm"
          variant="secondary"
          disabled={inactiveCount === 0 || busyKey !== null}
          onClick={cleanupInactive}
        >
          {busyKey === "cleanup" ? "Cleaning…" : `Clean Up Inactive (${inactiveCount})`}
        </Button>
      </div>

      {statusMsg && (
        <div className="rounded border border-[#76b900]/40 bg-[#76b900]/10 px-3 py-2 text-xs text-[#d9f99d]">
          {statusMsg}
        </div>
      )}
      {errorMsg && (
        <div role="alert" className="rounded border border-[#ef4444]/40 bg-[#ef4444]/10 px-3 py-2 text-xs text-[#fca5a5]">
          {errorMsg}
        </div>
      )}

      <div className="space-y-3">
        {deployments.length === 0 && (
          <Card>
            <p className="text-sm text-[#93a1b3]">No deployments yet. Deploy a pipeline from the Pipeline Builder.</p>
          </Card>
        )}
        {deployments.map((d) => {
          const isRunning = Boolean(d.is_active) || d.status === "running";
          return (
            <Card key={d.id} className="flex flex-wrap items-center justify-between gap-4">
              <div className="space-y-1">
                <div className="flex items-center gap-2">
                  <span className="text-sm font-semibold text-[#e6edf3]">{d.pipeline_id}</span>
                  <Badge tone={d.status === "running" ? "green" : d.status === "error" ? "red" : "neutral"}>
                    {d.status}
                  </Badge>
                  <Badge tone={d.runtime_mode === "deepstream" ? "green" : "amber"}>{d.runtime_mode}</Badge>
                </div>
                <div className="font-mono text-xs text-[#93a1b3]">
                  v{d.pipeline_version} • PID: {d.worker_pid ?? "-"} • Port: {d.control_port ?? "-"} • Restarts: {d.restart_count}
                  {d.metrics?.fps !== undefined ? ` • ${d.metrics.fps} FPS` : ""}
                </div>
                {d.last_error && <div className="text-xs text-[#fca5a5]">{d.last_error}</div>}
              </div>
              <div className="flex flex-wrap gap-2">
                <Button size="sm" variant="secondary" disabled={busyKey !== null} onClick={() => action(d.pipeline_id, "restart", d.id)}>
                  Restart
                </Button>
                <Button size="sm" variant="secondary" disabled={busyKey !== null} onClick={() => action(d.pipeline_id, "rollback", d.id)}>
                  Rollback
                </Button>
                {isRunning && (
                  <Button size="sm" variant="secondary" disabled={busyKey !== null} onClick={() => action(d.pipeline_id, "stop", d.id)}>
                    Stop
                  </Button>
                )}
                <Button size="sm" variant="danger" disabled={busyKey !== null} onClick={() => deleteOne(d)}>
                  {busyKey === `delete:${d.id}` ? "Deleting…" : isRunning ? "Stop & Delete" : "Delete"}
                </Button>
              </div>
            </Card>
          );
        })}
      </div>
    </div>
  );
};
