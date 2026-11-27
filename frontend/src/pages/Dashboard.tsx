import React from "react";
import { useQuery } from "@tanstack/react-query";
import { apiRequest } from "../services/api";
import { Badge, Card } from "../components/ui/Primitives";

interface MonitoringOverview {
  runtime_mode: string;
  uptime_seconds: number;
  cpu_percent: number;
  ram_percent: number;
  ram_used_mb: number;
  ram_total_mb: number;
  gpu_available: boolean;
  gpus: Array<{
    index: number;
    name: string;
    utilization_percent: number;
    memory_used_mb: number;
    memory_total_mb: number;
    memory_percent: number;
    temperature_c: number | null;
  }>;
  aggregate_fps: number;
  active_pipelines: number;
  cameras: { total: number; online: number; offline: number };
  total_events: number;
  workers: Array<{
    pipeline_id: string;
    pid: number;
    status: string;
    fps: number;
    restart_count: number;
  }>;
}

export const DashboardPage: React.FC = () => {
  const { data: overview, isLoading } = useQuery({
    queryKey: ["monitoring-overview"],
    queryFn: () => apiRequest<MonitoringOverview>("/api/v1/monitoring/overview"),
    refetchInterval: 3000,
  });

  const { data: events = [] } = useQuery({
    queryKey: ["recent-events"],
    queryFn: () => apiRequest<Array<Record<string, unknown>>>("/api/v1/events?limit=8"),
    refetchInterval: 4000,
  });

  const gpu = overview?.gpus?.[0];

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-[#e6edf3]">Operations Dashboard</h1>
          <p className="text-xs text-[#93a1b3]">Real-time telemetry from NVML, host metrics, and isolated pipeline workers</p>
        </div>
        {overview && (
          <Badge tone={overview.runtime_mode === "deepstream" ? "green" : "amber"}>
            {overview.runtime_mode === "deepstream" ? "DeepStream GPU Runtime" : "Simulation Runtime"}
          </Badge>
        )}
      </div>

      {isLoading && <p className="text-sm text-[#93a1b3]">Loading telemetry…</p>}

      {overview && (
        <>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <Card>
              <div className="text-xs text-[#93a1b3]">Cameras</div>
              <div className="mt-1 text-2xl font-bold tabular-nums text-[#e6edf3]">{overview.cameras.total}</div>
              <div className="mt-1 text-xs text-[#93a1b3]">
                <span className="text-[#9ee81f]">{overview.cameras.online} online</span> • {overview.cameras.offline} offline
              </div>
            </Card>
            <Card>
              <div className="text-xs text-[#93a1b3]">Active Pipelines &amp; FPS</div>
              <div className="mt-1 text-2xl font-bold tabular-nums text-[#e6edf3]">
                {overview.active_pipelines} <span className="text-sm font-normal text-[#76b900]">({overview.aggregate_fps} FPS)</span>
              </div>
              <div className="mt-1 text-xs text-[#93a1b3]">Uptime: {Math.round(overview.uptime_seconds)}s</div>
            </Card>
            <Card>
              <div className="text-xs text-[#93a1b3]">GPU Utilization &amp; VRAM</div>
              {gpu ? (
                <>
                  <div className="mt-1 text-2xl font-bold tabular-nums text-[#9ee81f]">{gpu.utilization_percent}%</div>
                  <div className="mt-1 truncate text-xs text-[#93a1b3]">
                    {gpu.name} • {Math.round(gpu.memory_used_mb)} / {Math.round(gpu.memory_total_mb)} MB
                  </div>
                </>
              ) : (
                <div className="mt-2 text-xs text-[#fcd34d]">NVML GPU unavailable</div>
              )}
            </Card>
            <Card>
              <div className="text-xs text-[#93a1b3]">CPU &amp; RAM</div>
              <div className="mt-1 text-2xl font-bold tabular-nums text-[#e6edf3]">
                {overview.cpu_percent}% <span className="text-sm font-normal text-[#93a1b3]">CPU</span>
              </div>
              <div className="mt-1 text-xs tabular-nums text-[#93a1b3]">
                RAM: {overview.ram_percent}% ({Math.round(overview.ram_used_mb)} / {Math.round(overview.ram_total_mb)} MB)
              </div>
            </Card>
          </div>

          <div className="grid gap-4 lg:grid-cols-2">
            <Card>
              <h2 className="mb-3 text-sm font-semibold text-[#e6edf3]">Pipeline Worker Health</h2>
              {overview.workers.length === 0 ? (
                <p className="text-xs text-[#93a1b3]">No active pipeline workers deployed.</p>
              ) : (
                <div className="space-y-2">
                  {overview.workers.map((w) => (
                    <div
                      key={w.pipeline_id}
                      className="flex items-center justify-between rounded border border-[#243040] bg-[#0b0f14] px-3 py-2 text-xs"
                    >
                      <div>
                        <div className="font-semibold text-[#e6edf3]">{w.pipeline_id}</div>
                        <div className="font-mono text-[#93a1b3]">PID {w.pid} • restarts: {w.restart_count}</div>
                      </div>
                      <div className="flex items-center gap-2">
                        <span className="font-mono tabular-nums text-[#9ee81f]">{w.fps} FPS</span>
                        <Badge tone={w.status === "running" ? "green" : "red"}>{w.status}</Badge>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </Card>

            <Card>
              <h2 className="mb-3 text-sm font-semibold text-[#e6edf3]">Recent Events ({overview.total_events} total)</h2>
              {events.length === 0 ? (
                <p className="text-xs text-[#93a1b3]">No analytics events recorded yet.</p>
              ) : (
                <div className="space-y-2">
                  {events.map((ev) => (
                    <div
                      key={String(ev.event_id)}
                      className="flex items-center justify-between rounded border border-[#243040] bg-[#0b0f14] px-3 py-2 text-xs"
                    >
                      <div>
                        <span className="font-semibold text-[#e6edf3]">{String(ev.event_type)}</span>
                        <span className="ml-2 text-[#93a1b3]">{String(ev.camera_id)}</span>
                      </div>
                      <Badge tone={ev.severity === "critical" ? "red" : ev.severity === "warning" ? "amber" : "blue"}>
                        {String(ev.severity)}
                      </Badge>
                    </div>
                  ))}
                </div>
              )}
            </Card>
          </div>
        </>
      )}
    </div>
  );
};
