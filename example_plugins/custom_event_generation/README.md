# Custom Event Generation Plugin

Generates customizable `AnalyticsEvent` payloads whenever detections match the configured class label, minimum confidence, and count threshold.

## Model Requirements
- `match_class` must match a class label emitted by the pipeline's assigned detection model.
