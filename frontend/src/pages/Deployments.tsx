import React from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { apiRequest } from "../services/api";
import { Badge, Button, Card } from "../components/ui/Primitives";

interface DeploymentItem {
  id: string;
  pipeline_id: string;
  pipeline_version: number;
  status: string;
  runtime_mode: string;
  worker_pid: number | null;
  control_port: number | null;
  restart_count: number;
  last_error: string | null;
  metrics: { fps?: number };
  started_at: string;
}

export const DeploymentsPage: React.FC = () => {
  const qc = useQueryClient();
  const { data: deployments = [] } = useQuery({
    queryKey: ["deployments"],
    queryFn: () => apiRequest<DeploymentItem[]>("/api/v1/deployments"),
    refetchInterval: 3000,
  });

  const action = async (pipelineId: string, op: "stop" | "restart" | "rollback") => {
    await apiRequest(`/api/v1/pipelines/${pipelineId}/${op}`, { method: "POST" });
    qc.invalidateQueries({ queryKey: ["deployments"] });
  };

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-xl font-semibold text-[#e6edf3]">Pipeline Deployments &amp; Workers</h1>
        <p className="text-xs text-[#93a1b3]">Inspect isolated worker PIDs, restart counts, FPS, and control deployment lifecycle</p>
      </div>

      <div className="space-y-3">
        {deployments.length === 0 && (
          <Card>
            <p className="text-sm text-[#93a1b3]">No deployments yet. Deploy a pipeline from the Pipeline Builder.</p>
          </Card>
        )}
        {deployments.map((d) => (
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
            <div className="flex gap-2">
              <Button size="sm" variant="secondary" onClick={() => action(d.pipeline_id, "restart")}>Restart</Button>
              <Button size="sm" variant="secondary" onClick={() => action(d.pipeline_id, "rollback")}>Rollback</Button>
              <Button size="sm" variant="danger" onClick={() => action(d.pipeline_id, "stop")}>Stop</Button>
            </div>
          </Card>
        ))}
      </div>
    </div>
  );
};
