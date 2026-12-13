import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  addEdge,
  Background,
  Connection,
  Controls,
  Edge,
  Handle,
  MiniMap,
  Node,
  NodeProps,
  Position,
  ReactFlow,
  useEdgesState,
  useNodesState,
} from "@xyflow/react";
import { Badge, Button } from "../components/ui/Primitives";
import {
  NodeConfigInspector,
  PipelineBuilderResources,
  summarizeNodeConfig,
} from "./NodeConfigInspector";

export const NODE_LIBRARY = [
  { group: "Input", type: "rtsp_camera", label: "RTSP Camera" },
  { group: "Input", type: "video_file", label: "Video File" },
  { group: "Input", type: "usb_camera", label: "USB Camera" },
  { group: "Input", type: "camera_group", label: "Camera Group" },
  { group: "Processing", type: "decoder", label: "NVDEC Decoder" },
  { group: "Processing", type: "streammux", label: "Stream Mux" },
  { group: "Processing", type: "object_detector", label: "Object Detector (PGIE)" },
  { group: "Processing", type: "classifier", label: "Classifier (SGIE)" },
  { group: "Processing", type: "segmentation", label: "Segmentation" },
  { group: "Processing", type: "tracker", label: "NvDCF/IOU Tracker" },
  { group: "Processing", type: "video_converter", label: "Video Converter" },
  { group: "Processing", type: "analytics", label: "NvDsAnalytics" },
  { group: "Processing", type: "custom_logic", label: "Custom Python Logic" },
  { group: "Processing", type: "custom_probe", label: "Custom Pad Probe (Mode B)" },
  { group: "Processing", type: "native_plugin", label: "Native GStreamer Plugin" },
  { group: "Processing", type: "queue", label: "Queue" },
  { group: "Processing", type: "tee", label: "Tee" },
  { group: "Processing", type: "streamdemux", label: "Stream Demux" },
  { group: "Output", type: "live_preview", label: "Live Preview" },
  { group: "Output", type: "rtsp_output", label: "RTSP Output" },
  { group: "Output", type: "video_recording", label: "MP4 Recording" },
  { group: "Output", type: "mqtt", label: "MQTT Sink" },
  { group: "Output", type: "kafka", label: "Kafka Sink" },
  { group: "Output", type: "webhook", label: "HTTP Webhook" },
  { group: "Output", type: "database", label: "Event Database" },
  { group: "Output", type: "rest_endpoint", label: "REST Endpoint" },
];

const DeepStreamNodeCard: React.FC<NodeProps> = ({ data, selected }) => {
  const nodeType = String(data.nodeType || "");
  const isInput = ["rtsp_camera", "video_file", "usb_camera", "camera_group"].includes(nodeType);
  const isOutput = [
    "live_preview",
    "rtsp_output",
    "video_recording",
    "mqtt",
    "kafka",
    "webhook",
    "database",
    "rest_endpoint",
  ].includes(nodeType);

  return (
    <div
      className={`min-w-[175px] rounded-md border bg-[#131a22] px-3 py-2 text-xs shadow-md ${
        selected ? "border-[#76b900] ring-1 ring-[#76b900]" : "border-[#2d3b4e]"
      }`}
    >
      {!isInput && <Handle type="target" position={Position.Left} className="!bg-[#76b900] !w-2.5 !h-2.5" />}
      <div className="flex items-center justify-between gap-2">
        <span className="font-semibold text-[#e6edf3]">{String(data.label || nodeType)}</span>
        <Badge tone={isInput ? "blue" : isOutput ? "amber" : "green"}>{nodeType}</Badge>
      </div>
      {data.subtitle ? <div className="mt-1 font-mono text-[10px] text-[#93a1b3]">{String(data.subtitle)}</div> : null}
      {!isOutput && <Handle type="source" position={Position.Right} className="!bg-[#38bdf8] !w-2.5 !h-2.5" />}
    </div>
  );
};

const nodeTypes = { dsNode: DeepStreamNodeCard };

export interface PipelineGraphPayload {
  schema_version: "1.0";
  pipeline_id: string;
  name: string;
  description?: string;
  settings: Record<string, unknown>;
  nodes: Array<{ id: string; type: string; label: string; position?: { x: number; y: number }; config: Record<string, unknown> }>;
  edges: Array<{ id: string; source: string; target: string; source_port?: string; target_port?: string }>;
}

function initialNodePositions({ nodes, edges }: PipelineGraphPayload) {
  const stored = nodes.flatMap(({ position }) => position ? [position] : []);
  const distinctPositions = new Set(stored.map(({ x, y }) => `${x},${y}`));
  if (stored.length === nodes.length && (nodes.length < 2 || distinctPositions.size > 1)) {
    return nodes.map(({ position }) => position ?? { x: 100, y: 100 });
  }

  const remaining = new Set(nodes.map(({ id }) => id));
  const columns: string[][] = [];
  while (remaining.size > 0) {
    const blocked = new Set(edges.filter(({ source }) => remaining.has(source)).map(({ target }) => target));
    const ready = [...remaining].filter((id) => !blocked.has(id));
    const column = ready.length > 0 ? ready : [...remaining];
    columns.push(column);
    for (const id of column) remaining.delete(id);
  }

  const maxRows = Math.max(1, ...columns.map((column) => column.length));
  const positions = new Map(columns.flatMap((column, col) =>
    column.map((id, row) => [id, {
      x: 40 + col * 300,
      y: 80 + (row + (maxRows - column.length) / 2) * 160,
    }] as const)
  ));
  return nodes.map(({ id }) => positions.get(id) ?? { x: 100, y: 100 });
}

interface Props {
  initialPipeline: PipelineGraphPayload;
  resources?: PipelineBuilderResources;
  savingCopy?: boolean;
  onFirstEdit?: (cfg: PipelineGraphPayload) => Promise<void>;
  onValidate: (cfg: PipelineGraphPayload) => Promise<{ valid: boolean; errors: string[]; warnings: string[] }>;
  onSave: (cfg: PipelineGraphPayload) => Promise<void>;
  onDeploy: (cfg: PipelineGraphPayload) => Promise<void>;
}

export const PipelineCanvas: React.FC<Props> = ({
  initialPipeline, resources, savingCopy, onFirstEdit, onValidate, onSave, onDeploy,
}) => {
  const [editedName, setEditedName] = useState<string | null>(null);
  const [positions] = useState(() => initialNodePositions(initialPipeline));
  const [nodes, setNodes, onNodesChange] = useNodesState<Node>(
    initialPipeline.nodes.map((n, index) => ({
      id: n.id,
      type: "dsNode",
      position: positions[index],
      data: {
        label: n.label || n.type,
        nodeType: n.type,
        config: n.config || {},
        subtitle: summarizeNodeConfig(n.type, n.config || {}, resources),
      },
    }))
  );
  const [edges, setEdges, onEdgesChange] = useEdgesState<Edge>(
    initialPipeline.edges.map(({ id, source, target, source_port, target_port }) => ({
      id, source, target, animated: true, data: { source_port, target_port },
    }))
  );
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null);
  const [validation, setValidation] = useState<{ valid: boolean; errors: string[]; warnings: string[] } | null>(null);
  const [invalidNodeId, setInvalidNodeId] = useState<string | null>(null);
  const [actionPending, setActionPending] = useState(false);
  const [actionError, setActionError] = useState("");

  const onConnect = useCallback(
    (params: Connection) => setEdges((eds) => addEdge({ ...params, animated: true }, eds)),
    [setEdges]
  );

  const toPayload = (): PipelineGraphPayload => ({
    schema_version: "1.0",
    pipeline_id: initialPipeline.pipeline_id,
    name: editedName ?? initialPipeline.name,
    description: initialPipeline.description || "",
    settings: initialPipeline.settings || { gpu_id: 0, batch_size: 1, restart_policy: "on-failure" },
    nodes: nodes.map((n) => ({
      id: n.id,
      type: String(n.data.nodeType),
      label: String(n.data.label || n.data.nodeType),
      position: n.position,
      config: (n.data.config as Record<string, unknown>) || {},
    })),
    edges: edges.map((e) => ({
      id: e.id,
      source: e.source,
      target: e.target,
      source_port: e.data?.source_port as string | undefined,
      target_port: e.data?.target_port as string | undefined,
    })),
  });

  const [initialGraph] = useState(() => JSON.stringify(toPayload()));
  const triedCopy = useRef(false);
  const selectedNode = nodes.find((n) => n.id === selectedNodeId);
  const invalidJson = Boolean(selectedNode && invalidNodeId === selectedNode.id);
  const actionDisabled = actionPending || savingCopy || invalidJson;

  useEffect(() => {
    if (!onFirstEdit || triedCopy.current || invalidJson || nodes.some((node) => node.dragging)) return;
    const payload = toPayload();
    if (JSON.stringify(payload) === initialGraph) return;
    triedCopy.current = true;
    void onFirstEdit(payload);
  });

  const runAction = async (action: () => Promise<void>) => {
    setActionPending(true);
    setActionError("");
    try {
      await action();
    } catch (error) {
      setActionError(error instanceof Error ? error.message : "Pipeline action failed.");
    } finally {
      setActionPending(false);
    }
  };

  const addNode = (type: string, label: string) => {
    setNodes((nds) => {
      let index = nds.length + 1;
      while (nds.some((node) => node.id === `${type}_${index}`)) index++;
      return [
        ...nds,
        {
          id: `${type}_${index}`,
          type: "dsNode",
          position: { x: 140 + (nds.length % 4) * 180, y: 100 + Math.floor(nds.length / 4) * 90 },
          data: { label, nodeType: type, config: {} },
        },
      ];
    });
  };

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-[#243040] bg-[#131a22] p-3">
        <input
          type="text"
          aria-label="Pipeline name"
          value={editedName ?? initialPipeline.name}
          onChange={(e) => setEditedName(e.target.value)}
          className="rounded border border-[#2d3b4e] bg-[#0b0f14] px-3 py-1.5 text-sm font-semibold text-[#e6edf3]"
        />
        <div className="flex flex-wrap gap-2">
          <Button
            size="sm"
            variant="secondary"
            disabled={actionDisabled}
            onClick={() => runAction(async () => setValidation(await onValidate(toPayload())))}
          >
            Validate Graph
          </Button>
          <Button size="sm" variant="secondary" disabled={actionDisabled} onClick={() => runAction(() => onSave(toPayload()))}>
            Save Pipeline
          </Button>
          <Button size="sm" disabled={actionDisabled} onClick={() => runAction(() => onDeploy(toPayload()))}>
            Deploy Worker
          </Button>
        </div>
      </div>
      {savingCopy && <p role="status" className="text-xs text-[#93a1b3]">Creating a pipeline copy…</p>}
      {actionError && <p role="alert" className="text-xs text-[#fca5a5]">{actionError}</p>}

      {validation && (
        <div
          className={`rounded-md border p-3 text-xs ${
            validation.valid
              ? "border-[#76b900]/50 bg-[#76b900]/10 text-[#d9f99d]"
              : "border-[#ef4444]/50 bg-[#ef4444]/10 text-[#fecaca]"
          }`}
        >
          {validation.valid ? "Pipeline graph is valid and ready for deployment." : validation.errors.join(" | ")}
          {validation.warnings.length > 0 && <div className="mt-1 text-[#fcd34d]">Warnings: {validation.warnings.join(" | ")}</div>}
        </div>
      )}

      <div className="grid gap-3 lg:grid-cols-12">
        <aside className="lg:col-span-2 rounded-lg border border-[#243040] bg-[#131a22] p-2.5 max-h-[540px] overflow-y-auto space-y-2">
          <div className="text-xs font-semibold uppercase tracking-wider text-[#93a1b3]">Node Palette</div>
          {["Input", "Processing", "Output"].map((grp) => (
            <div key={grp} className="space-y-1">
              <div className="text-[10px] font-semibold uppercase text-[#76b900]">{grp}</div>
              {NODE_LIBRARY.filter((x) => x.group === grp).map((item) => (
                <button
                  key={item.type}
                  type="button"
                  onClick={() => addNode(item.type, item.label)}
                  className="w-full rounded border border-[#243040] bg-[#0b0f14] px-2 py-1 text-left text-xs text-[#e6edf3] hover:border-[#76b900] cursor-pointer"
                >
                  + {item.label}
                </button>
              ))}
            </div>
          ))}
        </aside>

        <div className="lg:col-span-7 h-[540px] rounded-lg border border-[#243040] overflow-hidden">
          <ReactFlow
            nodes={nodes}
            edges={edges}
            nodeTypes={nodeTypes}
            onNodesChange={onNodesChange}
            onEdgesChange={onEdgesChange}
            onConnect={onConnect}
            onNodeClick={(_e, n) => {
              if (!invalidJson) setSelectedNodeId(n.id);
            }}
            fitView
            minZoom={0.15}
          >
            <Background />
            <Controls />
            <MiniMap nodeColor="#76b900" maskColor="rgba(11, 15, 20, 0.7)" />
          </ReactFlow>
        </div>

        <aside className="lg:col-span-3 rounded-lg border border-[#243040] bg-[#131a22] p-3 space-y-3 max-h-[540px] overflow-y-auto">
          <div className="text-xs font-semibold uppercase tracking-wider text-[#93a1b3]">Node Inspector</div>
          {!selectedNode ? (
            <p className="text-xs text-[#93a1b3]">Select a node on the canvas to configure its properties.</p>
          ) : (
            <div className="space-y-2.5">
              <div className="flex items-center justify-between gap-2">
                <div className="font-mono text-xs text-[#76b900]">ID: {selectedNode.id}</div>
                <Badge tone="blue">{String(selectedNode.data.nodeType || "")}</Badge>
              </div>
              <div>
                <label className="mb-1 block text-xs text-[#cbd5e1]">Label</label>
                <input
                  type="text"
                  value={String(selectedNode.data.label || "")}
                  onChange={(e) => {
                    const val = e.target.value;
                    setNodes((nds) =>
                      nds.map((n) => (n.id === selectedNode.id ? { ...n, data: { ...n.data, label: val } } : n))
                    );
                  }}
                  className="w-full rounded border border-[#2d3b4e] bg-[#0b0f14] px-2.5 py-1 text-xs text-[#e6edf3]"
                />
              </div>
              <NodeConfigInspector
                key={selectedNode.id}
                nodeId={selectedNode.id}
                nodeType={String(selectedNode.data.nodeType || "")}
                config={(selectedNode.data.config as Record<string, unknown>) || {}}
                resources={resources}
                pipelineSettings={initialPipeline.settings}
                onJsonValidityChange={(valid) => setInvalidNodeId(valid ? null : selectedNode.id)}
                onChange={(nextCfg) => {
                  const nType = String(selectedNode.data.nodeType || "");
                  setNodes((nds) =>
                    nds.map((n) =>
                      n.id === selectedNode.id
                        ? {
                            ...n,
                            data: {
                              ...n.data,
                              config: nextCfg,
                              subtitle: summarizeNodeConfig(nType, nextCfg, resources),
                            },
                          }
                        : n
                    )
                  );
                }}
              />
              <Button
                size="sm"
                variant="danger"
                onClick={() => {
                  setNodes((nds) => nds.filter((n) => n.id !== selectedNode.id));
                  setEdges((eds) => eds.filter((e) => e.source !== selectedNode.id && e.target !== selectedNode.id));
                  setSelectedNodeId(null);
                  setInvalidNodeId(null);
                }}
              >
                Remove Node
              </Button>
            </div>
          )}
        </aside>
      </div>
    </div>
  );
};
