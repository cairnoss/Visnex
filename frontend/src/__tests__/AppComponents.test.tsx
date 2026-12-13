import { useState } from "react";
import { describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { CameraFeedViewer } from "../components/CameraFeedViewer";
import { ManifestForm, ManifestParamDef } from "../components/ManifestForm";
import { RoiCanvasEditor } from "../roi-editor/RoiCanvasEditor";
import { DeploymentsPage } from "../pages/Deployments";
import { NodeConfigInspector } from "../pipeline-builder/NodeConfigInspector";
import { PipelineBuilderPage } from "../pages/PipelineBuilder";
import { CamerasPage } from "../pages/Cameras";
import { LiveMonitoringPage } from "../pages/LiveMonitoring";
import { UserGuidePage } from "../pages/UserGuide";
import App from "../App";

describe("ManifestForm", () => {
  it("renders dynamic controls from plugin manifest parameters and emits updates", () => {
    const params: Record<string, ManifestParamDef> = {
      threshold: { type: "integer", label: "Crowd Threshold", default: 5, min: 1, max: 100 },
      severity: { type: "dropdown", label: "Severity", default: "warning", options: ["info", "warning", "critical"] },
      enabled: { type: "boolean", label: "Enabled", default: true },
    };
    const onChange = vi.fn();
    render(<ManifestForm parameters={params} value={{}} onChange={onChange} />);

    const input = screen.getByLabelText("Crowd Threshold") as HTMLInputElement;
    fireEvent.change(input, { target: { value: "12" } });
    expect(onChange).toHaveBeenCalledWith({ threshold: 12 });
  });
});

describe("RoiCanvasEditor", () => {
  it("renders ROI controls and saves configured regions", async () => {
    const onSave = vi.fn().mockResolvedValue(undefined);
    render(
      <RoiCanvasEditor
        rois={[
          {
            name: "Restricted Zone",
            roi_type: "restricted_zone",
            points: [[0.1, 0.1], [0.5, 0.1], [0.5, 0.5]],
            color: "#76B900",
            assigned_logic_ids: [],
          },
        ]}
        logicModules={[{ id: "intrusion_detection", name: "Intrusion Detection" }]}
        onSave={onSave}
      />
    );
    expect(screen.getByDisplayValue("Restricted Zone")).toBeInTheDocument();
    fireEvent.click(screen.getByText("Save ROIs"));
    expect(onSave).toHaveBeenCalledTimes(1);
  });

  it("streams live camera feed into the ROI canvas and supports freezing the frame", () => {
    let lastSocket: { onmessage?: (evt: { data: string }) => void; close: () => void } | null = null;
    class MockWebSocket {
      onmessage?: (evt: { data: string }) => void;
      onclose?: () => void;
      onerror?: () => void;
      constructor(_url: string) {
        lastSocket = this;
      }
      close() {}
    }
    vi.stubGlobal("WebSocket", MockWebSocket);

    render(
      <RoiCanvasEditor
        cameraId="cam_01"
        cameraName="Gate Cam"
        rois={[]}
        logicModules={[]}
        onSave={vi.fn().mockResolvedValue(undefined)}
      />
    );
    expect(lastSocket).not.toBeNull();

    act(() => {
      lastSocket?.onmessage?.({
        data: JSON.stringify({
          raw_frame_b64: "FRAME1",
          fps: 24.5,
          width: 1280,
          height: 720,
          runtime_mode: "direct_preview",
        }),
      });
    });

    const img = screen.getByAltText("Live camera feed for Gate Cam") as HTMLImageElement;
    expect(img).toHaveAttribute("src", "data:image/jpeg;base64,FRAME1");
    expect(screen.getByText("LIVE")).toBeInTheDocument();

    fireEvent.click(screen.getByText("Freeze Frame"));

    act(() => {
      lastSocket?.onmessage?.({
        data: JSON.stringify({
          raw_frame_b64: "FRAME2",
          fps: 25.0,
          width: 1280,
          height: 720,
          runtime_mode: "direct_preview",
        }),
      });
    });

    expect(img).toHaveAttribute("src", "data:image/jpeg;base64,FRAME1");

    fireEvent.click(screen.getByText("Resume Live"));
    expect(img).toHaveAttribute("src", "data:image/jpeg;base64,FRAME2");

    vi.unstubAllGlobals();
  });
});

describe("UserGuidePage", () => {
  it("renders booklet chapters, navigates sections, searches, and toggles Full Handbook view", () => {
    render(
      <MemoryRouter>
        <UserGuidePage />
      </MemoryRouter>
    );

    expect(screen.getByText("Operator Booklet & User Guide")).toBeInTheDocument();
    expect(screen.getByText("Verify Runtime Mode on the Sidebar or Dashboard")).toBeInTheDocument();

    fireEvent.click(screen.getByText("3. Drawing ROIs & Virtual Lines"));
    expect(screen.getByText("Freeze Frame or Switch Feed Source (Optional)")).toBeInTheDocument();

    const searchInput = screen.getByLabelText("Search user guide") as HTMLInputElement;
    fireEvent.change(searchInput, { target: { value: "TensorRT" } });
    expect(screen.getByText("4. AI Models & TensorRT Engines")).toBeInTheDocument();

    fireEvent.click(screen.getByText("Full Handbook"));
    expect(screen.getByText("Compile TensorRT Engine in Background")).toBeInTheDocument();
  });
});

describe("App authentication screen", () => {
  it("renders DeepStream Studio login screen when unauthenticated", () => {
    render(<App />);
    expect(screen.getByText("DeepStream Studio")).toBeInTheDocument();
    expect(screen.getByLabelText("Username")).toBeInTheDocument();
    expect(screen.getByLabelText("Password")).toBeInTheDocument();
  });
});

describe("CameraFeedViewer", () => {
  it("renders dual live input & AI detection output feeds, switches view modes, and stops active AI detection", async () => {
    let lastSocket: { onmessage?: (evt: { data: string }) => void; close: () => void } | null = null;
    class MockWebSocket {
      onmessage?: (evt: { data: string }) => void;
      onclose?: () => void;
      onerror?: () => void;
      constructor(_url: string) {
        lastSocket = this;
      }
      close() {}
    }
    const fetchMock = vi.fn(async () => new Response(JSON.stringify({ status: "stopped" }), { status: 200 }));
    vi.stubGlobal("WebSocket", MockWebSocket);
    vi.stubGlobal("fetch", fetchMock);

    const { container } = render(<CameraFeedViewer cameraId="cam_01" cameraName="Gate Cam" />);
    expect(lastSocket).not.toBeNull();

    act(() => {
      lastSocket?.onmessage?.({
        data: JSON.stringify({
          camera_id: "cam_01",
          pipeline_id: "pl_1",
          frame_number: 12,
          fps: 15.2,
          width: 640,
          height: 720,
          runtime_mode: "simulation",
          raw_frame_b64: "AAAA",
          frame_b64: "BBBB",
          objects: [{ label: "person", tracking_id: 101, confidence: 0.92, bbox: [0.1, 0.2, 0.1, 0.3] }],
          rois: [],
          lines: [],
        }),
      });
    });

    expect(screen.getByAltText("Raw live feed for Gate Cam")).toBeInTheDocument();
    expect(screen.getByAltText("AI detection output for Gate Cam")).toBeInTheDocument();
    const overlay = container.querySelector('svg[viewBox="0 0 0.8888888888888888 1"]');
    expect(overlay).toHaveAttribute("preserveAspectRatio", "xMidYMid meet");
    expect(overlay?.querySelector("svg[overflow=hidden] rect")).toBeInTheDocument();
    expect(screen.getByText("person: 1")).toBeInTheDocument();
    expect(screen.getByText("Stop AI Detection")).toBeInTheDocument();

    fireEvent.click(screen.getByText("Split Compare"));
    expect(screen.getByLabelText("Compare raw live feed and AI detection output")).toBeInTheDocument();

    fireEvent.click(screen.getByText("Live Feed"));
    expect(screen.queryByAltText("AI detection output for Gate Cam")).not.toBeInTheDocument();

    await act(async () => {
      fireEvent.click(screen.getByText("Stop AI Detection"));
    });
    expect(fetchMock).toHaveBeenCalledWith("/api/v1/pipelines/pl_1/stop", expect.objectContaining({ method: "POST" }));

    vi.unstubAllGlobals();
  });
});

describe("DeploymentsPage", () => {
  it("supports deleting individual deployments and cleaning up inactive deployments", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = init?.method || "GET";
      if (url === "/api/v1/deployments" && method === "GET") {
        return new Response(
          JSON.stringify([
            {
              id: "dep_active",
              pipeline_id: "pl_live",
              pipeline_version: 2,
              status: "running",
              is_active: true,
              runtime_mode: "deepstream",
              worker_pid: 1234,
              control_port: 41001,
              restart_count: 0,
              last_error: null,
              metrics: { fps: 30 },
              started_at: "2026-12-01T12:00:00Z",
            },
            {
              id: "dep_old",
              pipeline_id: "pl_old",
              pipeline_version: 1,
              status: "stopped",
              is_active: false,
              runtime_mode: "deepstream",
              worker_pid: 999,
              control_port: 41000,
              restart_count: 0,
              last_error: null,
              metrics: {},
              started_at: "2026-12-01T11:00:00Z",
            },
          ]),
          { status: 200 }
        );
      }
      if (url === "/api/v1/deployments" && method === "DELETE") {
        return new Response(JSON.stringify({ deleted_count: 1 }), { status: 200 });
      }
      if (url === "/api/v1/deployments/dep_old" && method === "DELETE") {
        return new Response(JSON.stringify({ deleted: true, deployment_id: "dep_old" }), { status: 200 });
      }
      return new Response("{}", { status: 200 });
    });

    vi.stubGlobal("fetch", fetchMock);
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });

    render(
      <QueryClientProvider client={qc}>
        <DeploymentsPage />
      </QueryClientProvider>
    );

    const cleanupBtn = await screen.findByText("Clean Up Inactive (1)");
    fireEvent.click(cleanupBtn);
    await screen.findByText("Cleaned up 1 inactive deployment(s).");

    const delBtn = screen.getByText("Delete");
    fireEvent.click(delBtn);
    await screen.findByText("Deleted deployment for 'pl_old' (v1).");

    expect(fetchMock).toHaveBeenCalledWith("/api/v1/deployments", expect.objectContaining({ method: "DELETE" }));
    expect(fetchMock).toHaveBeenCalledWith("/api/v1/deployments/dep_old", expect.objectContaining({ method: "DELETE" }));

    vi.unstubAllGlobals();
  });
});

describe("CamerasPage", () => {
  it("offers Run AI when the camera only has a visual pipeline stream", async () => {
    const responses: Record<string, unknown> = {
      "/api/v1/cameras": [{ id: "cam", name: "Gate", enabled: true, assigned_pipeline_id: "camera-ai" }],
      "/api/v1/streams/active": [{ camera_id: "cam", pipeline_id: "visual" }],
      "/api/v1/deployments": [{ pipeline_id: "visual", status: "running" }],
    };
    vi.stubGlobal("fetch", vi.fn(async (url: string) => new Response(JSON.stringify(responses[url] ?? []))));
    try {
      render(
        <QueryClientProvider client={new QueryClient()}>
          <CamerasPage />
        </QueryClientProvider>
      );
      expect(await screen.findByText("Pipeline Active")).toBeInTheDocument();
      expect(screen.getByRole("button", { name: "Run AI" })).toBeInTheDocument();
      expect(screen.queryByRole("button", { name: "Stop AI Detection" })).not.toBeInTheDocument();
    } finally {
      vi.unstubAllGlobals();
    }
  });
});

describe("LiveMonitoringPage", () => {
  it("opens separate worker streams for the same camera in pipeline and assigned logic outputs", async () => {
    const connected = vi.fn();
    vi.stubGlobal("WebSocket", class {
      constructor(url: string) {
        connected(new URL(url).searchParams.get("pipeline_id"));
      }
      close() {}
    });
    const responses: Record<string, unknown> = {
      "/api/v1/cameras": [{ id: "cam", name: "Gate", enabled: true, assigned_pipeline_id: "camera-ai" }],
      "/api/v1/streams/active": ["camera-ai", "pipeline-a", "pipeline-b"].map((pipeline_id) =>
        ({ camera_id: "cam", name: "Gate", pipeline_id })
      ),
      "/api/v1/pipelines": [{ id: "pipeline-a", name: "Pipeline A" }, { id: "pipeline-b", name: "Pipeline B" }],
    };
    vi.stubGlobal("fetch", vi.fn(async (url: string) => new Response(JSON.stringify(responses[url]))));
    try {
      render(
        <QueryClientProvider client={new QueryClient()}>
          <LiveMonitoringPage />
        </QueryClientProvider>
      );
      expect(await screen.findByRole("heading", { name: "Pipeline A" })).toBeInTheDocument();
      expect(await screen.findByRole("heading", { name: "Pipeline B" })).toBeInTheDocument();
      expect(screen.getByRole("heading", { name: "Camera Feeds & Assigned Logic" })).toBeInTheDocument();
      expect(connected).toHaveBeenCalledWith("camera-ai");
      expect(connected).toHaveBeenCalledWith("pipeline-a");
      expect(connected).toHaveBeenCalledWith("pipeline-b");
    } finally {
      vi.unstubAllGlobals();
    }
  });
});

describe("PipelineBuilderPage", () => {
  it("creates an editable copy on the first template edit and saves later edits to that copy", async () => {
    const template = {
      id: "base",
      name: "Base",
      is_template: true,
      config: {
        pipeline_id: "base", name: "Base",
        nodes: [
          { id: "north", type: "rtsp_camera", label: "North", config: {} },
          { id: "south", type: "rtsp_camera", label: "South", config: {} },
          { id: "mux", type: "streammux", label: "Mux", config: {} },
        ],
        edges: [
          { id: "north-mux", source: "north", target: "mux" },
          { id: "south-mux", source: "south", target: "mux" },
        ],
      },
    };
    let pipelines = [template];
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url === "/api/v1/pipelines" && init?.method === "POST") {
        const { name, config } = JSON.parse(String(init.body));
        const copy = { id: "copy", name, is_template: false, config: { ...config, name, pipeline_id: "copy" } };
        pipelines = [template, copy];
        return new Response(JSON.stringify(copy));
      }
      if (url === "/api/v1/pipelines/copy" && init?.method === "PUT") {
        return new Response("{}");
      }
      return new Response(JSON.stringify(url === "/api/v1/pipelines" ? pipelines : []));
    });
    vi.stubGlobal("fetch", fetchMock);
    vi.stubGlobal("ResizeObserver", class {
      observe() {}
      unobserve() {}
      disconnect() {}
    });

    try {
      render(
        <QueryClientProvider client={new QueryClient()}>
          <PipelineBuilderPage />
        </QueryClientProvider>
      );
      const name = await screen.findByLabelText("Pipeline name");
      expect(fetchMock.mock.calls.filter(([, init]) => init?.method === "POST")).toHaveLength(0);
      fireEvent.change(name, { target: { value: "Modified" } });
      await screen.findByText("Created pipeline 'Modified' from template 'Base'.");
      expect(screen.getByLabelText("Select pipeline")).toHaveValue("copy");
      const copyRequest = fetchMock.mock.calls.find(([, init]) => init?.method === "POST")?.[1];
      expect(JSON.parse(String(copyRequest?.body)).config.nodes.map((node: { position: unknown }) => node.position))
        .toEqual([{ x: 40, y: 80 }, { x: 40, y: 240 }, { x: 340, y: 160 }]);
      fireEvent.change(name, { target: { value: "Final name" } });
      fireEvent.click(screen.getByRole("button", { name: "Save Pipeline" }));
      await screen.findByText("Saved pipeline 'Final name'.");
      expect(fetchMock.mock.calls.filter(([, init]) => init?.method === "POST")).toHaveLength(1);
      expect(fetchMock.mock.calls.filter(([, init]) => init?.method === "PUT").map(([url]) => url))
        .toEqual(["/api/v1/pipelines/copy"]);
      fireEvent.change(screen.getByLabelText("Select pipeline"), { target: { value: "base" } });
      expect(screen.getByLabelText("Pipeline name")).toHaveValue("Base");
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it("deletes the selected pipeline from the backend and refreshes list", async () => {
    class MockResizeObserver {
      observe() {}
      unobserve() {}
      disconnect() {}
    }
    vi.stubGlobal("ResizeObserver", MockResizeObserver);

    let pipelines = [
      {
        id: "pl_custom",
        name: "Custom Detection",
        is_template: false,
        config: {
          pipeline_id: "pl_custom",
          name: "Custom Detection",
          nodes: [{ id: "n1", type: "rtsp_camera", label: "Cam 1", position: { x: 0, y: 0 }, config: {} }],
          edges: [],
        },
      },
    ];

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = init?.method || "GET";
      if (url === "/api/v1/pipelines" && method === "GET") {
        return new Response(JSON.stringify(pipelines), { status: 200 });
      }
      if (
        url === "/api/v1/cameras" ||
        url === "/api/v1/models" ||
        url === "/api/v1/logic" ||
        url === "/api/v1/native-plugins"
      ) {
        return new Response("[]", { status: 200 });
      }
      if (url === "/api/v1/pipelines/pl_custom" && method === "DELETE") {
        pipelines = [];
        return new Response(JSON.stringify({ deleted: true, pipeline_id: "pl_custom" }), { status: 200 });
      }
      return new Response("{}", { status: 200 });
    });
    vi.stubGlobal("fetch", fetchMock);

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <PipelineBuilderPage />
      </QueryClientProvider>
    );

    const delBtn = await screen.findByText("Delete Pipeline");
    fireEvent.click(delBtn);

    await screen.findByText("Deleted pipeline 'Custom Detection'.");
    expect(fetchMock).toHaveBeenCalledWith("/api/v1/pipelines/pl_custom", expect.objectContaining({ method: "DELETE" }));

    vi.unstubAllGlobals();
  });
});

describe("NodeConfigInspector", () => {
  const resources = {
    cameras: [{ id: "cam_1", name: "Gate Cam" }],
    models: [
      { id: "deepstream_trafficcamnet", name: "TrafficCamNet", role: "primary", model_type: "detection" },
      { id: "classifier", name: "Classifier", role: "secondary", model_type: "classification" },
    ],
    logicModules: [],
    nativePlugins: [],
  };

  it("syncs Selector mode camera/model picks into JSON mode and validates JSON edits", () => {
    const Wrapper = ({ nodeType, initial = {} }: { nodeType: string; initial?: Record<string, unknown> }) => {
      const [cfg, setCfg] = useState<Record<string, unknown>>(initial);
      return (
        <NodeConfigInspector
          nodeId="n_test"
          nodeType={nodeType}
          config={cfg}
          resources={resources}
          onChange={setCfg}
        />
      );
    };

    const { rerender } = render(<Wrapper nodeType="rtsp_camera" />);
    expect(screen.getByLabelText("RTSP URL")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Registered Camera"), { target: { value: "cam_1" } });
    expect(screen.queryByLabelText("RTSP URL")).not.toBeInTheDocument();

    fireEvent.click(screen.getByText("JSON"));
    const textarea = screen.getByLabelText("Config JSON") as HTMLTextAreaElement;
    expect(JSON.parse(textarea.value)).toEqual({ camera_id: "cam_1" });
    expect(screen.getByText("Inherited Defaults")).toBeInTheDocument();
    expect(screen.getByText(/"expected_fps": 30/)).toBeInTheDocument();

    fireEvent.change(textarea, { target: { value: "{ invalid json" } });
    expect(screen.getByRole("alert")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Selector" })).toBeDisabled();

    fireEvent.change(textarea, { target: { value: '{"camera_id":"cam_1","expected_fps":25}' } });
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();

    fireEvent.click(screen.getByText("Selector"));
    expect((screen.getByLabelText("Expected FPS") as HTMLInputElement).value).toBe("25");

    rerender(<Wrapper nodeType="object_detector" />);
    fireEvent.change(screen.getByLabelText("AI Model"), { target: { value: "deepstream_trafficcamnet" } });
    fireEvent.change(screen.getByLabelText("Infer Interval"), { target: { value: "2" } });
    fireEvent.click(screen.getByText("JSON"));
    const detJson = JSON.parse((screen.getByLabelText("Config JSON") as HTMLTextAreaElement).value);
    expect(detJson.model_id).toBe("deepstream_trafficcamnet");
    expect(detJson.interval).toBe(2);

    fireEvent.change(screen.getByLabelText("Config JSON"), { target: { value: '{"model_id":"classifier"}' } });
    fireEvent.click(screen.getByText("Selector"));
    expect(screen.getByLabelText("AI Model")).toHaveValue("classifier");
  });
});
