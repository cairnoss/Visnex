# Intrusion Detection Plugin

Monitors configured restricted polygon zones on a camera and emits `intrusion_detected` events when matching object classes step inside.

## Model Requirements
- Only object classes present in the assigned detection model's label file can be detected.
