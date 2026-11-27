# DeepStream Studio — Plugin SDK Contract (`api_version: "1.0"`)

## 1. Execution Modes

### Mode A: High-Level Analytics Modules (`execution_mode: "metadata"`)
Plugins subclass `plugin_sdk.Logic` (or define a `Logic` class with the matching signature). They receive normalized, detached Python dataclasses (`FrameMetadata`, `list[ObjectMetadata]`) and never touch GStreamer buffers or `pyds` pointers.

```python
from plugin_sdk import Logic, AnalyticsEvent, OverlayInstruction

class CustomLogic(Logic):
    def on_start(self) -> None:
        pass

    def process(self, frame, objects) -> list[AnalyticsEvent]:
        # Optional: self.context.emit_overlay(OverlayInstruction(...))
        # Optional: frame_rgb = self.context.get_frame_image()
        return []

    def on_config_update(self, config: dict) -> None:
        self.config = config

    def on_stop(self) -> None:
        pass
```

### Mode B: Advanced DeepStream Probes (`execution_mode: "probe"`)
Restricted to **administrator-approved** modules. Plugins subclass `plugin_sdk.RawProbe` and bind to a stable `attach_point` (e.g., `post_tracker`, `pre_osd`).

```python
from plugin_sdk import RawProbe

class CustomProbe(RawProbe):
    def on_attach(self, pad, context) -> None:
        pass

    def probe_callback(self, pad, info, user_data):
        # Access pyds.gst_buffer_get_nvds_batch_meta(hash(info.get_buffer()))
        return "ok"  # mapped to Gst.PadProbeReturn.OK

    def on_detach(self) -> None:
        pass
```

## 2. Manifest Schema (`manifest.json`, `api_version: "1.0"`)

Required fields: `id`, `name`, `version` (semver), `api_version` (`"1.0"`), `description`, `entrypoint`, `class_name`, `execution_mode` (`"metadata"` | `"probe"`), `attach_point`, `requires`, `parameters`.

### Supported Parameter Types (All 13)
1. `string` (`min_length`, `max_length`, `pattern`)
2. `integer` (`min`, `max`, `default`)
3. `float` (`min`, `max`, `step`, `default`)
4. `boolean` (`default`)
5. `dropdown` (`options: [{label, value}] | list[str]`)
6. `multi_select` (`options`)
7. `polygon` (references named ROI ID or array of normalized `[x, y]` points)
8. `line` (references named virtual line ID or `[[x1, y1], [x2, y2]]`)
9. `duration` (seconds, `min`, `max`, `default`)
10. `object_class` (`options` / model class selector)
11. `camera` (camera ID selector)
12. `color` (hex `#RRGGBB`)
13. `schedule` (`{ days: [...], start: "HH:MM", end: "HH:MM" }`)

The React frontend automatically renders typed form controls from `parameters`.
