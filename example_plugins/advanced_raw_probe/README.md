# Advanced Raw Pad Probe (Mode B)

Demonstrates a native DeepStream Mode B pad probe attached to the stable `post_tracker` attachment point.

## Security & Trust Requirement
- Because Mode B probes execute directly on GStreamer pads inside the pipeline worker with access to `pyds` buffers, they **must be approved by an administrator** before deployment.
