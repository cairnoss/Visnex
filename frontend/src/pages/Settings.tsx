import React, { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiRequest } from "../services/api";
import { Badge, Button, Card } from "../components/ui/Primitives";

export const SettingsPage: React.FC = () => {
  const qc = useQueryClient();
  const [destName, setDestName] = useState("");
  const [destType, setDestType] = useState<"webhook" | "mqtt" | "kafka">("webhook");
  const [destTarget, setDestTarget] = useState("http://localhost:9000/webhook");

  const { data: overview } = useQuery({
    queryKey: ["settings-overview"],
    queryFn: () => apiRequest<{ runtime_mode: string; data_dir: string; max_upload_mb: number; gpus: Array<{ name: string; memory_total_mb: number }> }>("/api/v1/settings"),
  });

  const { data: destinations = [] } = useQuery({
    queryKey: ["destinations"],
    queryFn: () => apiRequest<Array<{ id: string; name: string; dest_type: string; enabled: boolean; config: Record<string, unknown> }>>("/api/v1/settings/destinations"),
  });

  const addDest = useMutation({
    mutationFn: () => {
      const cfg =
        destType === "webhook"
          ? { url: destTarget }
          : destType === "mqtt"
          ? { host: destTarget, port: 1883, topic: "deepstream/events" }
          : { bootstrap_servers: destTarget, topic: "deepstream-events" };
      return apiRequest("/api/v1/settings/destinations", {
        method: "POST",
        body: JSON.stringify({ name: destName, dest_type: destType, config: cfg, enabled: true }),
      });
    },
    onSuccess: () => {
      setDestName("");
      qc.invalidateQueries({ queryKey: ["destinations"] });
    },
  });

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-xl font-semibold text-[#e6edf3]">Platform Settings &amp; Event Destinations</h1>
        <p className="text-xs text-[#93a1b3]">GPU hardware info, persistent storage paths, and outbound MQTT/Kafka/Webhook integrations</p>
      </div>

      {overview && (
        <Card className="space-y-2 text-xs">
          <div className="flex items-center gap-2">
            <span className="font-semibold text-[#e6edf3]">Runtime Mode:</span>
            <Badge tone={overview.runtime_mode === "deepstream" ? "green" : "amber"}>{overview.runtime_mode}</Badge>
          </div>
          <div className="text-[#93a1b3]">Persistent Data Root: <span className="font-mono text-[#e6edf3]">{overview.data_dir}</span></div>
          <div className="text-[#93a1b3]">Max Upload Size: {overview.max_upload_mb} MB</div>
          <div className="text-[#93a1b3]">
            Detected GPUs: {overview.gpus.length > 0 ? overview.gpus.map((g) => `${g.name} (${Math.round(g.memory_total_mb)} MB)`).join(", ") : "None"}
          </div>
        </Card>
      )}

      <Card className="space-y-3">
        <h2 className="text-sm font-semibold text-[#e6edf3]">Add Event Destination</h2>
        <form
          className="grid gap-3 md:grid-cols-4"
          onSubmit={(e) => {
            e.preventDefault();
            addDest.mutate();
          }}
        >
          <input
            required
            placeholder="Destination Name"
            value={destName}
            onChange={(e) => setDestName(e.target.value)}
            className="rounded border border-[#2d3b4e] bg-[#0b0f14] px-3 py-1.5 text-sm text-[#e6edf3]"
          />
          <select
            aria-label="Destination type"
            value={destType}
            onChange={(e) => setDestType(e.target.value as "webhook" | "mqtt" | "kafka")}
            className="rounded border border-[#2d3b4e] bg-[#0b0f14] px-3 py-1.5 text-sm text-[#e6edf3]"
          >
            <option value="webhook">HTTP Webhook</option>
            <option value="mqtt">MQTT Broker</option>
            <option value="kafka">Kafka Broker</option>
          </select>
          <input
            required
            placeholder="URL or Host"
            value={destTarget}
            onChange={(e) => setDestTarget(e.target.value)}
            className="rounded border border-[#2d3b4e] bg-[#0b0f14] px-3 py-1.5 text-sm font-mono text-[#e6edf3]"
          />
          <Button type="submit">Add Destination</Button>
        </form>

        <div className="space-y-2 pt-2">
          {destinations.map((d) => (
            <div key={d.id} className="flex items-center justify-between rounded border border-[#243040] bg-[#0b0f14] px-3 py-2 text-xs">
              <div>
                <span className="font-semibold text-[#e6edf3]">{d.name}</span>
                <Badge tone="blue">{d.dest_type}</Badge>
                <span className="ml-2 font-mono text-[#93a1b3]">{JSON.stringify(d.config)}</span>
              </div>
              <Button
                size="sm"
                variant="danger"
                onClick={async () => {
                  await apiRequest(`/api/v1/settings/destinations/${d.id}`, { method: "DELETE" });
                  qc.invalidateQueries({ queryKey: ["destinations"] });
                }}
              >
                Remove
              </Button>
            </div>
          ))}
        </div>
      </Card>
    </div>
  );
};
