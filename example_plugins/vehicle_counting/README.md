# Vehicle Counting Plugin

Counts tracked vehicles across a virtual line or inside a configured zone and maintains per-class totals.

## Model Requirements
- Requires an object detection model trained on vehicle classes (e.g., COCO `car`, `truck`, `bus`, `motorcycle`) and `nvtracker`.
- Cannot detect vehicle subclasses unless those classes exist in the assigned model's label file.
