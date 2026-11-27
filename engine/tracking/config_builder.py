"""Generates DeepStream nvtracker YAML configuration files."""

from __future__ import annotations

from pathlib import Path

DEFAULT_NVDCF_CONFIG = """%YAML:1.0
BaseConfig:
  minDetectorConfidence: 0.2
TargetManagement:
  enableBboxUnClipping: 1
  preserveStreamUpdateOrder: 0
  maxTargetsPerStream: 150
  minIouDiff4NewTarget: 0.5
  minTrackerConfidence: 0.2
  probationAge: 3
  maxShadowTrackingAge: 30
  earlyTerminationAge: 1
DataAssociator:
  dataAssociatorType: 0
  associationMatcherType: 1
  checkClassMatch: 1
  minMatchingScore4Overall: 0.0
  minMatchingScore4SizeSimilarity: 0.6
  minMatchingScore4Iou: 0.2
  minMatchingScore4Appearance: 0.45
StateEstimator:
  stateEstimatorType: 1
  processNoiseVar4Loc: 2.0
  processNoiseVar4Size: 1.0
  processNoiseVar4Vel: 0.1
  measurementNoiseVar4Detector: 4.0
  measurementNoiseVar4Tracker: 16.0
VisualTracker:
  visualTrackerType: 1
  useColorNames: 1
  useHog: 1
"""

DEFAULT_IOU_CONFIG = """%YAML:1.0
BaseConfig:
  minDetectorConfidence: 0.2
TargetManagement:
  maxTargetsPerStream: 150
  probationAge: 2
  maxShadowTrackingAge: 10
DataAssociator:
  dataAssociatorType: 0
  associationMatcherType: 0
  checkClassMatch: 1
  minMatchingScore4Iou: 0.3
"""


def write_tracker_config(tracker_type: str, output_path: Path) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    content = DEFAULT_IOU_CONFIG if tracker_type.upper() == "IOU" else DEFAULT_NVDCF_CONFIG
    output_path.write_text(content, encoding="utf-8")
    return output_path
