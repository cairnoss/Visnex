# Line Crossing Plugin

Tracks per-object centroid motion across frames and computes directional crossings across configured virtual lines.

## Model Requirements
- Requires object detection + `nvtracker` (`tracking: true`) so `tracking_id` persists between consecutive frames.
