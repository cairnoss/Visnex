# Loitering Detection Plugin

Tracks continuous dwell time of detected objects inside configured ROIs and emits `loitering_detected` once `max_dwell_seconds` is exceeded.

## Model Requirements
- Requires object detection and `nvtracker` (`tracking: true`).
