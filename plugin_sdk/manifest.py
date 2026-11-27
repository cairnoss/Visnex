"""Versioned Plugin Manifest schema (v1.0) and parameter validation."""

from __future__ import annotations

import re
from enum import Enum
from typing import Any, Literal, Optional, Union
from pydantic import BaseModel, Field, field_validator


class ParameterType(str, Enum):
    STRING = "string"
    INTEGER = "integer"
    FLOAT = "float"
    NUMBER = "number"  # alias for float
    BOOLEAN = "boolean"
    DROPDOWN = "dropdown"
    MULTI_SELECT = "multi_select"
    POLYGON = "polygon"
    LINE = "line"
    DURATION = "duration"
    OBJECT_CLASS = "object_class"
    CAMERA = "camera"
    COLOR = "color"
    SCHEDULE = "schedule"


_SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+(?:-[a-zA-Z0-9.-]+)?$")
_PLUGIN_ID_RE = re.compile(r"^[a-z0-9_][a-z0-9_\-]{1,62}$")


class ParameterOption(BaseModel):
    label: str
    value: Any


class ParameterDefinition(BaseModel):
    type: ParameterType
    label: Optional[str] = None
    description: str = ""
    default: Any = None
    required: bool = False
    min: Optional[float] = None
    max: Optional[float] = None
    step: Optional[float] = None
    options: Optional[list[Union[str, ParameterOption]]] = None
    min_length: Optional[int] = None
    max_length: Optional[int] = None
    pattern: Optional[str] = None


class PluginRequirements(BaseModel):
    object_detection: bool = True
    tracking: bool = False
    classification: bool = False
    segmentation: bool = False
    required_classes: list[str] = Field(default_factory=list)


class PluginManifest(BaseModel):
    id: str
    name: str = Field(..., min_length=1, max_length=128)
    version: str
    api_version: Literal["1.0"] = "1.0"
    description: str = ""
    entrypoint: str
    class_name: str = "Logic"
    execution_mode: Literal["metadata", "probe"] = "metadata"
    attach_point: str = "post_tracker"
    trust_level: Literal["trusted", "sandboxed"] = "trusted"
    requires: PluginRequirements = Field(default_factory=PluginRequirements)
    dependencies: list[str] = Field(default_factory=list)
    parameters: dict[str, ParameterDefinition] = Field(default_factory=dict)

    @field_validator("id")
    @classmethod
    def _validate_id(cls, v: str) -> str:
        if not _PLUGIN_ID_RE.match(v):
            raise ValueError("Manifest 'id' must be 2-63 lowercase alphanumeric, '_', or '-' characters.")
        return v

    @field_validator("version")
    @classmethod
    def _validate_semver(cls, v: str) -> str:
        if not _SEMVER_RE.match(v):
            raise ValueError(f"Manifest 'version' must follow semantic versioning (e.g. 1.0.0), got '{v}'.")
        return v

    @field_validator("entrypoint")
    @classmethod
    def _validate_entrypoint(cls, v: str) -> str:
        if not v.endswith(".py") or "/" in v or "\\" in v or ".." in v:
            raise ValueError("Manifest 'entrypoint' must be a single .py filename without path traversal.")
        return v


def validate_config_against_manifest(
    manifest: PluginManifest, raw_config: dict[str, Any]
) -> dict[str, Any]:
    """Validate and fill defaults for a plugin parameter config against its manifest."""
    resolved: dict[str, Any] = {}
    for key, param in manifest.parameters.items():
        if key not in raw_config or raw_config[key] is None:
            if param.required and param.default is None:
                raise ValueError(f"Missing required plugin parameter '{key}'.")
            resolved[key] = param.default
            continue

        val = raw_config[key]
        ptype = param.type

        if ptype == ParameterType.INTEGER:
            if isinstance(val, bool) or not isinstance(val, int):
                val = int(val)
            if param.min is not None and val < param.min:
                raise ValueError(f"Parameter '{key}' must be >= {param.min}.")
            if param.max is not None and val > param.max:
                raise ValueError(f"Parameter '{key}' must be <= {param.max}.")
        elif ptype in {ParameterType.FLOAT, ParameterType.NUMBER, ParameterType.DURATION}:
            if isinstance(val, bool):
                raise ValueError(f"Parameter '{key}' must be numeric.")
            val = float(val)
            if param.min is not None and val < param.min:
                raise ValueError(f"Parameter '{key}' must be >= {param.min}.")
            if param.max is not None and val > param.max:
                raise ValueError(f"Parameter '{key}' must be <= {param.max}.")
        elif ptype == ParameterType.BOOLEAN:
            if isinstance(val, str):
                val = val.lower() in {"true", "1", "yes"}
            else:
                val = bool(val)
        elif ptype == ParameterType.STRING:
            val = str(val)
            if param.min_length is not None and len(val) < param.min_length:
                raise ValueError(f"Parameter '{key}' length must be >= {param.min_length}.")
            if param.max_length is not None and len(val) > param.max_length:
                raise ValueError(f"Parameter '{key}' length must be <= {param.max_length}.")
            if param.pattern and not re.match(param.pattern, val):
                raise ValueError(f"Parameter '{key}' does not match required pattern.")
        elif ptype == ParameterType.COLOR:
            val = str(val)
            if not re.match(r"^#[0-9a-fA-F]{6}$", val):
                raise ValueError(f"Parameter '{key}' must be a #RRGGBB hex color.")
        elif ptype in {ParameterType.MULTI_SELECT, ParameterType.OBJECT_CLASS}:
            if isinstance(val, str):
                val = [v.strip() for v in val.split(",") if v.strip()]
            elif not isinstance(val, list):
                raise ValueError(f"Parameter '{key}' must be a list.")
        elif ptype == ParameterType.DROPDOWN and param.options:
            allowed = {o.value if isinstance(o, ParameterOption) else o for o in param.options}
            if val not in allowed:
                raise ValueError(f"Parameter '{key}' value '{val}' not in allowed options {sorted(map(str, allowed))}.")

        resolved[key] = val
    return resolved
