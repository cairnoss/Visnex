import React, { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { apiRequest, buildWsUrl } from "../services/api";
import { Badge, Card } from "../components/ui/Primitives";

interface LogEntry {
  timestamp: string;
  level: string;
  source: string;
  camera_id: string | null;
  pipeline_id: string | null;
  message: string;
}

export const LogsPage: React.FC = () => {
  const [levelFilter, setLevelFilter] = useState("");
  const [liveLogs, setLiveLogs] = useState<LogEntry[]>([]);

  const { data: initialLogs = [] } = useQuery({
    queryKey: ["logs", levelFilter],
    queryFn: () => apiRequest<LogEntry[]>(`/api/v1/logs${levelFilter ? `?level=${levelFilter}` : ""}`),
  });

  useEffect(() => {
    const ws = new WebSocket(buildWsUrl("/ws/logs"));
    ws.onmessage = (evt) => {
      try {
        const entry = JSON.parse(evt.data) as LogEntry;
        setLiveLogs((prev) => [...prev.slice(-199), entry]);
      } catch {
        // ignore
      }
    };
    return () => ws.close();
  }, []);

  const combined = [...initialLogs, ...liveLogs].filter(
    (item) => !levelFilter || item.level === levelFilter
  );

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-semibold text-[#e6edf3]">System &amp; Worker Logs</h1>
          <p className="text-xs text-[#93a1b3]">Live redacted structured log stream from backend, orchestrator, and workers</p>
        </div>
        <select
          aria-label="Filter log level"
          value={levelFilter}
          onChange={(e) => setLevelFilter(e.target.value)}
          className="rounded border border-[#2d3b4e] bg-[#131a22] px-3 py-1.5 text-sm text-[#e6edf3]"
        >
          <option value="">All Levels</option>
          <option value="INFO">INFO</option>
          <option value="WARNING">WARNING</option>
          <option value="ERROR">ERROR</option>
        </select>
      </div>

      <Card className="bg-[#070a0e] font-mono text-xs max-h-[600px] overflow-y-auto space-y-1.5">
        {combined.slice(-200).map((l, idx) => (
          <div key={idx} className="flex items-start gap-2 border-b border-[#19222d] pb-1">
            <span className="text-[#93a1b3] shrink-0">{new Date(l.timestamp).toLocaleTimeString()}</span>
            <Badge tone={l.level === "ERROR" ? "red" : l.level === "WARNING" ? "amber" : "blue"}>{l.level}</Badge>
            <span className="text-[#76b900] shrink-0">[{l.source}]</span>
            <span className="text-[#e6edf3] break-all">{l.message}</span>
          </div>
        ))}
      </Card>
    </div>
  );
};
