"""Graph, compatibility, and security validator for DeepStream Studio pipelines."""

from __future__ import annotations

import re
from collections import defaultdict, deque
from dataclasses import dataclass, field
from typing import Optional

from engine.schemas import (
    INPUT_NODE_TYPES,
    OUTPUT_NODE_TYPES,
    AttachmentPoint,
    NodeType,
    PipelineConfig,
    PipelineNode,
)

# Disallow shell injection metacharacters or path traversal in node config strings
_SHELL_META_RE = re.compile(r"[;&|`$><\n\r]")
_ELEMENT_NAME_RE = re.compile(r"^[a-zA-Z0-9_\-]+$")

# Logical port signal types for pad compatibility checks
_PORT_SIGNAL_MAP: dict[NodeType, tuple[set[str], set[str]]] = {
    NodeType.RTSP_CAMERA: (set(), {"video", "default_out"}),
    NodeType.VIDEO_FILE: (set(), {"video", "default_out"}),
    NodeType.USB_CAMERA: (set(), {"video", "default_out"}),
    NodeType.CAMERA_GROUP: (set(), {"video", "default_out"}),
    NodeType.DECODER: ({"video", "default_in"}, {"video", "nvmm", "default_out"}),
    NodeType.STREAMMUX: ({"video", "nvmm", "default_in"}, {"nvmm_batch", "video", "default_out"}),
    NodeType.OBJECT_DETECTOR: ({"nvmm_batch", "video", "default_in"}, {"nvmm_batch", "metadata", "default_out"}),
    NodeType.CLASSIFIER: ({"nvmm_batch", "metadata", "default_in"}, {"nvmm_batch", "metadata", "default_out"}),
    NodeType.SEGMENTATION: ({"nvmm_batch", "video", "default_in"}, {"nvmm_batch", "metadata", "default_out"}),
    NodeType.TRACKER: ({"nvmm_batch", "metadata", "default_in"}, {"nvmm_batch", "metadata", "default_out"}),
    NodeType.VIDEO_CONVERTER: ({"video", "nvmm", "nvmm_batch", "default_in"}, {"video", "nvmm", "nvmm_batch", "default_out"}),
    NodeType.ANALYTICS: ({"nvmm_batch", "metadata", "default_in"}, {"nvmm_batch", "metadata", "default_out"}),
    NodeType.CUSTOM_LOGIC: ({"nvmm_batch", "metadata", "default_in"}, {"nvmm_batch", "metadata", "event", "default_out"}),
    NodeType.CUSTOM_PROBE: ({"nvmm_batch", "video", "metadata", "default_in"}, {"nvmm_batch", "video", "metadata", "default_out"}),
    NodeType.NATIVE_PLUGIN: ({"video", "nvmm", "nvmm_batch", "metadata", "default_in"}, {"video", "nvmm", "nvmm_batch", "metadata", "default_out"}),
    NodeType.QUEUE: ({"video", "nvmm", "nvmm_batch", "metadata", "default_in"}, {"video", "nvmm", "nvmm_batch", "metadata", "default_out"}),
    NodeType.TEE: ({"video", "nvmm", "nvmm_batch", "metadata", "default_in"}, {"video", "nvmm", "nvmm_batch", "metadata", "default_out"}),
    NodeType.STREAMDEMUX: ({"nvmm_batch", "default_in"}, {"video", "nvmm", "default_out"}),
    NodeType.LIVE_PREVIEW: ({"nvmm_batch", "video", "nvmm", "metadata", "default_in"}, set()),
    NodeType.RTSP_OUTPUT: ({"nvmm_batch", "video", "nvmm", "default_in"}, set()),
    NodeType.VIDEO_RECORDING: ({"nvmm_batch", "video", "nvmm", "default_in"}, set()),
    NodeType.MQTT: ({"metadata", "event", "nvmm_batch", "default_in"}, set()),
    NodeType.KAFKA: ({"metadata", "event", "nvmm_batch", "default_in"}, set()),
    NodeType.WEBHOOK: ({"metadata", "event", "nvmm_batch", "default_in"}, set()),
    NodeType.DATABASE: ({"metadata", "event", "nvmm_batch", "default_in"}, set()),
    NodeType.REST_ENDPOINT: ({"metadata", "event", "nvmm_batch", "default_in"}, set()),
}


@dataclass
class ValidationResult:
    valid: bool
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"valid": self.valid, "errors": self.errors, "warnings": self.warnings}


def _check_safe_string(value: str, field_name: str, errors: list[str]) -> None:
    if _SHELL_META_RE.search(value):
        errors.append(f"Unsafe shell metacharacters detected in '{field_name}'.")
    if ".." in value.replace("\\", "/").split("/"):
        errors.append(f"Path traversal ('..') is not allowed in '{field_name}'.")


class PipelineValidator:
    """Validates pipeline DAG structure, pad compatibility, required properties, and approval gates."""

    def validate(
        self,
        config: PipelineConfig,
        *,
        approved_probe_ids: Optional[set[str]] = None,
        approved_native_plugins: Optional[set[str]] = None,
        require_approvals: bool = False,
    ) -> ValidationResult:
        errors: list[str] = []
        warnings: list[str] = []

        if not config.nodes:
            errors.append("Pipeline must contain at least one node.")
            return ValidationResult(valid=False, errors=errors, warnings=warnings)

        node_map: dict[str, PipelineNode] = {}
        for node in config.nodes:
            if node.id in node_map:
                errors.append(f"Duplicate node id '{node.id}'.")
            if not _ELEMENT_NAME_RE.match(node.id):
                errors.append(f"Invalid node id '{node.id}'; only alphanumeric, '-' and '_' allowed.")
            node_map[node.id] = node

        has_input = any(n.type in INPUT_NODE_TYPES for n in config.nodes)
        has_output = any(n.type in OUTPUT_NODE_TYPES for n in config.nodes)
        if not has_input:
            errors.append("Pipeline must contain at least one input source node.")
        if not has_output:
            errors.append("Pipeline must contain at least one output sink node.")

        # Validate per-node required properties and safety
        input_count = 0
        for node in config.nodes:
            self._validate_node(
                node,
                errors,
                warnings,
                approved_probe_ids=approved_probe_ids,
                approved_native_plugins=approved_native_plugins,
                require_approvals=require_approvals,
            )
            if node.type in INPUT_NODE_TYPES:
                if node.type == NodeType.CAMERA_GROUP:
                    cams = node.config.get("camera_ids") or []
                    input_count += max(1, len(cams))
                else:
                    input_count += 1

        if input_count > config.settings.batch_size:
            warnings.append(
                f"Pipeline has {input_count} input source(s) but settings.batch_size is {config.settings.batch_size}; "
                "compiler will raise batch_size to match source count."
            )

        # Validate edges & port compatibility
        adj: dict[str, list[str]] = defaultdict(list)
        in_degree: dict[str, int] = {nid: 0 for nid in node_map}
        out_degree: dict[str, int] = {nid: 0 for nid in node_map}

        for edge in config.edges:
            if edge.source not in node_map:
                errors.append(f"Edge '{edge.id}' references missing source node '{edge.source}'.")
                continue
            if edge.target not in node_map:
                errors.append(f"Edge '{edge.id}' references missing target node '{edge.target}'.")
                continue
            if edge.source == edge.target:
                errors.append(f"Edge '{edge.id}' cannot self-loop on node '{edge.source}'.")
                continue

            src_node = node_map[edge.source]
            dst_node = node_map[edge.target]

            if src_node.type in OUTPUT_NODE_TYPES:
                errors.append(f"Output node '{src_node.id}' ({src_node.type.value}) cannot have outgoing edges.")
            if dst_node.type in INPUT_NODE_TYPES:
                errors.append(f"Input node '{dst_node.id}' ({dst_node.type.value}) cannot have incoming edges.")

            # Port type compatibility
            src_ins, src_outs = _PORT_SIGNAL_MAP.get(src_node.type, (set(), {"default_out"}))
            dst_ins, dst_outs = _PORT_SIGNAL_MAP.get(dst_node.type, ({"default_in"}, set()))
            if src_outs and dst_ins:
                # Normalize generic port names
                src_sig = edge.source_port if edge.source_port in src_outs else "default_out"
                dst_sig = edge.target_port if edge.target_port in dst_ins else "default_in"
                if src_sig not in src_outs:
                    errors.append(f"Incompatible source port '{edge.source_port}' on node '{src_node.id}'.")
                if dst_sig not in dst_ins:
                    errors.append(f"Incompatible target port '{edge.target_port}' on node '{dst_node.id}'.")

            adj[edge.source].append(edge.target)
            in_degree[edge.target] += 1
            out_degree[edge.source] += 1

        # Cycle check (Kahn's topological sort)
        q = deque([nid for nid, deg in in_degree.items() if deg == 0])
        visited = 0
        indeg_copy = dict(in_degree)
        while q:
            curr = q.popleft()
            visited += 1
            for nxt in adj[curr]:
                indeg_copy[nxt] -= 1
                if indeg_copy[nxt] == 0:
                    q.append(nxt)

        if visited != len(node_map):
            errors.append("Pipeline graph contains a cycle; pipelines must be a directed acyclic graph (DAG).")

        # Disconnected node checks
        for nid, node in node_map.items():
            if node.type not in INPUT_NODE_TYPES and in_degree[nid] == 0:
                errors.append(f"Node '{nid}' ({node.type.value}) has no incoming connection.")
            if node.type not in OUTPUT_NODE_TYPES and out_degree[nid] == 0:
                warnings.append(f"Node '{nid}' ({node.type.value}) has no outgoing connection.")

        # Secondary classifier ordering check
        for edge in config.edges:
            if edge.source in node_map and edge.target in node_map:
                if node_map[edge.target].type == NodeType.CLASSIFIER:
                    # Warn if classifier isn't preceded somewhere by object_detector
                    if not any(n.type == NodeType.OBJECT_DETECTOR for n in config.nodes):
                        errors.append(
                            f"Secondary classifier '{edge.target}' requires an upstream object_detector node."
                        )
                        break

        return ValidationResult(valid=len(errors) == 0, errors=errors, warnings=warnings)

    def _validate_node(
        self,
        node: PipelineNode,
        errors: list[str],
        warnings: list[str],
        *,
        approved_probe_ids: Optional[set[str]],
        approved_native_plugins: Optional[set[str]],
        require_approvals: bool,
    ) -> None:
        cfg = node.config

        for k, v in cfg.items():
            if isinstance(v, str):
                _check_safe_string(v, f"{node.id}.{k}", errors)

        if node.type == NodeType.RTSP_CAMERA:
            if not cfg.get("camera_id") and not cfg.get("rtsp_url"):
                errors.append(f"Node '{node.id}' (rtsp_camera) requires 'camera_id' or 'rtsp_url'.")
        elif node.type == NodeType.VIDEO_FILE:
            if not cfg.get("uri") and not cfg.get("file_path"):
                errors.append(f"Node '{node.id}' (video_file) requires 'uri' or 'file_path'.")
        elif node.type == NodeType.USB_CAMERA:
            if not cfg.get("device"):
                errors.append(f"Node '{node.id}' (usb_camera) requires 'device' (e.g., '/dev/video0').")
        elif node.type == NodeType.CAMERA_GROUP:
            if not cfg.get("group_id") and not cfg.get("camera_ids"):
                errors.append(f"Node '{node.id}' (camera_group) requires 'group_id' or 'camera_ids'.")
        elif node.type in {NodeType.OBJECT_DETECTOR, NodeType.CLASSIFIER, NodeType.SEGMENTATION}:
            if not cfg.get("model_id") and not cfg.get("config_file_path"):
                errors.append(f"Inference node '{node.id}' requires 'model_id' or 'config_file_path'.")
        elif node.type == NodeType.CUSTOM_LOGIC:
            if not cfg.get("logic_id"):
                errors.append(f"Custom logic node '{node.id}' requires 'logic_id'.")
        elif node.type == NodeType.CUSTOM_PROBE:
            probe_id = cfg.get("logic_id") or cfg.get("probe_id")
            if not probe_id:
                errors.append(f"Custom probe node '{node.id}' requires 'logic_id' or 'probe_id'.")
            attach_point = cfg.get("attach_point", AttachmentPoint.POST_TRACKER.value)
            valid_points = {p.value for p in AttachmentPoint}
            if attach_point not in valid_points:
                errors.append(
                    f"Custom probe node '{node.id}' has invalid attach_point '{attach_point}'. "
                    f"Valid values: {sorted(valid_points)}"
                )
            if require_approvals and approved_probe_ids is not None and probe_id not in approved_probe_ids:
                errors.append(f"Mode B probe '{probe_id}' is not administrator-approved.")
        elif node.type == NodeType.NATIVE_PLUGIN:
            element_name = cfg.get("gst_element_name") or cfg.get("plugin_id")
            if not element_name:
                errors.append(f"Native plugin node '{node.id}' requires 'gst_element_name' or 'plugin_id'.")
            if (
                require_approvals
                and approved_native_plugins is not None
                and element_name not in approved_native_plugins
            ):
                errors.append(f"Native GStreamer plugin '{element_name}' is not administrator-approved.")
        elif node.type == NodeType.RTSP_OUTPUT:
            if not cfg.get("rtsp_url") and not cfg.get("port"):
                warnings.append(f"RTSP output '{node.id}' has no explicit rtsp_url/port; default RTSP server port 8554 will be used.")
        elif node.type == NodeType.WEBHOOK:
            url = cfg.get("url", "")
            if url and not (url.startswith("http://") or url.startswith("https://")):
                errors.append(f"Webhook node '{node.id}' URL must start with http:// or https://.")
