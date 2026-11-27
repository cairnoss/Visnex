import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { ManifestForm, ManifestParamDef } from "../components/ManifestForm";
import { RoiCanvasEditor } from "../roi-editor/RoiCanvasEditor";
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
});

describe("App authentication screen", () => {
  it("renders DeepStream Studio login screen when unauthenticated", () => {
    render(<App />);
    expect(screen.getByText("DeepStream Studio")).toBeInTheDocument();
    expect(screen.getByLabelText("Username")).toBeInTheDocument();
    expect(screen.getByLabelText("Password")).toBeInTheDocument();
  });
});
