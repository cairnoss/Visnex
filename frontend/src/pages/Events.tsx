import React, { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiRequest } from "../services/api";
import { Badge, Button, Card, NativeDialog } from "../components/ui/Primitives";

interface EventItem {
  event_id: string;
  event_type: string;
  camera_id: string;
  pipeline_id: string;
  logic_id: string;
  timestamp: string;
  severity: "info" | "warning" | "critical";
  tracking_id: number | null;
  metadata: Record<string, unknown>;
  snapshot_url: string | null;
  acknowledged: boolean;
}

export const EventsPage: React.FC = () => {
  const qc = useQueryClient();
  const [severityFilter, setSeverityFilter] = useState("");
  const [snapshotEvent, setSnapshotEvent] = useState<EventItem | null>(null);

  const { data: events = [] } = useQuery({
    queryKey: ["events", severityFilter],
    queryFn: () =>
      apiRequest<EventItem[]>(`/api/v1/events${severityFilter ? `?severity=${severityFilter}` : ""}`),
    refetchInterval: 4000,
  });

  const ack = useMutation({
    mutationFn: (id: string) => apiRequest(`/api/v1/events/${id}/acknowledge`, { method: "POST" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["events"] }),
  });

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-[#e6edf3]">Analytics Events</h1>
          <p className="text-xs text-[#93a1b3]">Searchable event history, snapshot verification, and operator acknowledgement</p>
        </div>
        <select
          aria-label="Filter by severity"
          value={severityFilter}
          onChange={(e) => setSeverityFilter(e.target.value)}
          className="rounded border border-[#2d3b4e] bg-[#131a22] px-3 py-1.5 text-sm text-[#e6edf3]"
        >
          <option value="">All Severities</option>
          <option value="info">Info</option>
          <option value="warning">Warning</option>
          <option value="critical">Critical</option>
        </select>
      </div>

      <Card className="p-0 overflow-hidden">
        <div tabIndex={0} role="region" aria-labelledby="events-caption" className="ds-table-wrapper">
          <table className="text-left text-xs">
            <caption id="events-caption" className="visually-hidden">Analytics Event History</caption>
            <thead className="text-[#93a1b3]">
              <tr>
                <th scope="col" className="px-4 py-2.5">Timestamp</th>
                <th scope="col" className="px-4 py-2.5">Event Type</th>
                <th scope="col" className="px-4 py-2.5">Camera</th>
                <th scope="col" className="px-4 py-2.5">Module</th>
                <th scope="col" className="px-4 py-2.5">Severity</th>
                <th scope="col" className="px-4 py-2.5">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#243040]">
              {events.map((ev) => (
                <tr key={ev.event_id} className="hover:bg-[#19222d]/60">
                  <td className="px-4 py-2.5 font-mono tabular-nums text-[#cbd5e1]">
                    {new Date(ev.timestamp).toLocaleString()}
                  </td>
                  <td className="px-4 py-2.5 font-semibold text-[#e6edf3]">{ev.event_type}</td>
                  <td className="px-4 py-2.5 font-mono text-[#93a1b3]">{ev.camera_id}</td>
                  <td className="px-4 py-2.5 text-[#cbd5e1]">{ev.logic_id}</td>
                  <td className="px-4 py-2.5">
                    <Badge tone={ev.severity === "critical" ? "red" : ev.severity === "warning" ? "amber" : "blue"}>
                      {ev.severity}
                    </Badge>
                  </td>
                  <td className="px-4 py-2.5 flex gap-2">
                    {ev.snapshot_url && (
                      <Button size="sm" variant="secondary" onClick={() => setSnapshotEvent(ev)}>
                        Snapshot
                      </Button>
                    )}
                    {!ev.acknowledged ? (
                      <Button size="sm" onClick={() => ack.mutate(ev.event_id)}>
                        Acknowledge
                      </Button>
                    ) : (
                      <Badge tone="green">Acked</Badge>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>

      <NativeDialog
        open={Boolean(snapshotEvent)}
        title={snapshotEvent ? `Event Snapshot: ${snapshotEvent.event_type}` : ""}
        onClose={() => setSnapshotEvent(null)}
      >
        {snapshotEvent?.snapshot_url && (
          <div className="space-y-3">
            <img src={snapshotEvent.snapshot_url} alt="Event snapshot" className="w-full rounded border border-[#243040]" />
            <pre className="rounded bg-[#0b0f14] p-2.5 font-mono text-xs text-[#cbd5e1]">
              {JSON.stringify(snapshotEvent.metadata, null, 2)}
            </pre>
          </div>
        )}
      </NativeDialog>
    </div>
  );
};
