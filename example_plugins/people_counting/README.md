# People Counting Plugin

Counts active people inside the frame (or an optional configured polygon ROI) and maintains cumulative unique tracking IDs.

## Model Requirements
- Requires an object detection model whose label file includes the configured `person_label` class (default: `person`).
- Requires `nvtracker` (`tracking: true`) for cumulative unique counting across frames.
