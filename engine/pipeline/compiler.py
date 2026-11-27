"""Pipeline compiler with shared-inference deduplication and execution planning."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

from engine.schemas import AttachmentPoint, NodeType, PipelineConfig, PipelineNode


@dataclass
class CompiledSource:
    node_id: str
    source_type: str
    camera_id: str
    uri: str
    name: str = ""
    expected_fps: float = 30.0
    width: int = 1280
    height: int = 720
    reconnect_interval_sec: int = 10
    latency_ms: int = 200
    transport_protocol: str = "tcp"


@dataclass
class CompiledInferenceStage:
    node_id: str
    role: str  # primary | secondary | segmentation
    model_id: str
    unique_id: int
    config_file_path: str = ""
    batch_size: int = 1
    interval: int = 0
    operate_on_gie_id: Optional[int] = None
    labels: list[str] = field(default_factory=list)


@dataclass
class CompiledTrackerStage:
    node_id: str
    tracker_type: str = "NvDCF"
    width: int = 640
    height: int = 384
    ll_lib_file: str = "/opt/nvidia/deepstream/deepstream/lib/libnvds_nvmultiobjecttracker.so"
    ll_config_file: str = ""


@dataclass
class CompiledLogicConsumer:
    logic_id: str
    camera_ids: list[str]
    execution_mode: str = "metadata"  # metadata | probe
    attach_point: str = AttachmentPoint.POST_TRACKER.value
    parameters: dict[str, Any] = field(default_factory=dict)
    trust_level: str = "trusted"


@dataclass
class CompiledOutputSink:
    node_id: str
    sink_type: str
    config: dict[str, Any] = field(default_factory=dict)


@dataclass
class CompiledPipelinePlan:
    pipeline_id: str
    name: str
    gpu_id: int
    batch_size: int
    mux_width: int
    mux_height: int
    batched_push_timeout_us: int
    live_source: bool
    restart_policy: str
    max_restarts: int
    backpressure_policy: str
    max_queue_size: int
    enable_osd: bool
    sources: list[CompiledSource] = field(default_factory=list)
    inference_stages: list[CompiledInferenceStage] = field(default_factory=list)
    tracker: Optional[CompiledTrackerStage] = None
    logic_consumers: list[CompiledLogicConsumer] = field(default_factory=list)
    native_plugins: list[PipelineNode] = field(default_factory=list)
    outputs: list[CompiledOutputSink] = field(default_factory=list)
    deduplicated_inference_count: int = 0


class PipelineCompiler:
    """Compiles a validated PipelineConfig into a deduplicated execution plan."""

    def compile(
        self,
        config: PipelineConfig,
        *,
        camera_registry: Optional[dict[str, dict[str, Any]]] = None,
        model_registry: Optional[dict[str, dict[str, Any]]] = None,
        camera_logic_assignments: Optional[dict[str, list[dict[str, Any]]]] = None,
    ) -> CompiledPipelinePlan:
        camera_registry = camera_registry or {}
        model_registry = model_registry or {}
        camera_logic_assignments = camera_logic_assignments or {}

        sources: list[CompiledSource] = []
        raw_inference: list[PipelineNode] = []
        tracker_node: Optional[PipelineNode] = None
        logic_nodes: list[PipelineNode] = []
        native_plugins: list[PipelineNode] = []
        outputs: list[CompiledOutputSink] = []

        for node in config.nodes:
            if node.type == NodeType.RTSP_CAMERA:
                cam_id = str(node.config.get("camera_id") or node.id)
                cam_meta = camera_registry.get(cam_id, {})
                sources.append(
                    CompiledSource(
                        node_id=node.id,
                        source_type="rtsp",
                        camera_id=cam_id,
                        uri=str(cam_meta.get("resolved_rtsp_url") or node.config.get("rtsp_url") or ""),
                        name=str(cam_meta.get("name") or node.label or cam_id),
                        expected_fps=float(cam_meta.get("expected_fps") or node.config.get("expected_fps") or 30.0),
                        width=int(cam_meta.get("width") or node.config.get("width") or config.settings.mux_width),
                        height=int(cam_meta.get("height") or node.config.get("height") or config.settings.mux_height),
                        reconnect_interval_sec=int(cam_meta.get("reconnect_interval_sec") or 10),
                        latency_ms=int(cam_meta.get("latency_ms") or 200),
                        transport_protocol=str(cam_meta.get("transport_protocol") or "tcp"),
                    )
                )
            elif node.type == NodeType.CAMERA_GROUP:
                for cam_id in node.config.get("camera_ids", []):
                    cam_meta = camera_registry.get(cam_id, {})
                    sources.append(
                        CompiledSource(
                            node_id=f"{node.id}_{cam_id}",
                            source_type="rtsp",
                            camera_id=str(cam_id),
                            uri=str(cam_meta.get("resolved_rtsp_url") or ""),
                            name=str(cam_meta.get("name") or cam_id),
                            expected_fps=float(cam_meta.get("expected_fps") or 30.0),
                            width=int(cam_meta.get("width") or config.settings.mux_width),
                            height=int(cam_meta.get("height") or config.settings.mux_height),
                        )
                    )
            elif node.type == NodeType.VIDEO_FILE:
                sources.append(
                    CompiledSource(
                        node_id=node.id,
                        source_type="file",
                        camera_id=str(node.config.get("camera_id") or node.id),
                        uri=str(node.config.get("uri") or node.config.get("file_path") or ""),
                        name=node.label or node.id,
                    )
                )
            elif node.type == NodeType.USB_CAMERA:
                sources.append(
                    CompiledSource(
                        node_id=node.id,
                        source_type="usb",
                        camera_id=str(node.config.get("camera_id") or node.id),
                        uri=f"v4l2://{node.config.get('device', '/dev/video0')}",
                        name=node.label or node.id,
                    )
                )
            elif node.type in {NodeType.OBJECT_DETECTOR, NodeType.CLASSIFIER, NodeType.SEGMENTATION}:
                raw_inference.append(node)
            elif node.type == NodeType.TRACKER:
                tracker_node = node
            elif node.type in {NodeType.CUSTOM_LOGIC, NodeType.CUSTOM_PROBE}:
                logic_nodes.append(node)
            elif node.type == NodeType.NATIVE_PLUGIN:
                native_plugins.append(node)
            elif node.type in {
                NodeType.LIVE_PREVIEW,
                NodeType.RTSP_OUTPUT,
                NodeType.VIDEO_RECORDING,
                NodeType.MQTT,
                NodeType.KAFKA,
                NodeType.WEBHOOK,
                NodeType.DATABASE,
                NodeType.REST_ENDPOINT,
            }:
                outputs.append(
                    CompiledOutputSink(
                        node_id=node.id,
                        sink_type=node.type.value,
                        config=dict(node.config),
                    )
                )

        batch_size = max(config.settings.batch_size, len(sources) or 1)

        # Deduplicate shared inference stages by (role, model_id, config_file_path)
        dedup_keys: set[tuple[str, str, str]] = set()
        inference_stages: list[CompiledInferenceStage] = []
        deduplicated_count = 0
        primary_gie_id = 1
        next_gie_id = 1

        for inf_node in raw_inference:
            role = (
                "secondary"
                if inf_node.type == NodeType.CLASSIFIER
                else ("segmentation" if inf_node.type == NodeType.SEGMENTATION else "primary")
            )
            model_id = str(inf_node.config.get("model_id") or "")
            model_meta = model_registry.get(model_id, {})
            cfg_path = str(inf_node.config.get("config_file_path") or model_meta.get("config_path") or "")
            key = (role, model_id, cfg_path)
            if key in dedup_keys:
                deduplicated_count += 1
                continue
            dedup_keys.add(key)

            gie_id = next_gie_id
            next_gie_id += 1
            if role == "primary":
                primary_gie_id = gie_id

            inference_stages.append(
                CompiledInferenceStage(
                    node_id=inf_node.id,
                    role=role,
                    model_id=model_id,
                    unique_id=gie_id,
                    config_file_path=cfg_path,
                    batch_size=int(inf_node.config.get("batch_size") or batch_size),
                    interval=int(inf_node.config.get("interval") or 0),
                    operate_on_gie_id=primary_gie_id if role == "secondary" else None,
                    labels=list(model_meta.get("labels") or inf_node.config.get("labels") or []),
                )
            )

        tracker_stage: Optional[CompiledTrackerStage] = None
        if tracker_node is not None:
            tracker_stage = CompiledTrackerStage(
                node_id=tracker_node.id,
                tracker_type=str(tracker_node.config.get("tracker_type") or "NvDCF"),
                width=int(tracker_node.config.get("tracker_width") or 640),
                height=int(tracker_node.config.get("tracker_height") or 384),
                ll_lib_file=str(
                    tracker_node.config.get("ll_lib_file")
                    or "/opt/nvidia/deepstream/deepstream/lib/libnvds_nvmultiobjecttracker.so"
                ),
                ll_config_file=str(tracker_node.config.get("ll_config_file") or ""),
            )

        # Merge graph logic nodes + per-camera DB logic assignments
        all_camera_ids = [s.camera_id for s in sources]
        consumer_map: dict[tuple[str, str], CompiledLogicConsumer] = {}

        for lnode in logic_nodes:
            logic_id = str(lnode.config.get("logic_id") or lnode.config.get("probe_id") or lnode.id)
            mode = "probe" if lnode.type == NodeType.CUSTOM_PROBE else str(lnode.config.get("execution_mode") or "metadata")
            attach = str(lnode.config.get("attach_point") or AttachmentPoint.POST_TRACKER.value)
            target_cams = list(lnode.config.get("camera_ids") or all_camera_ids)
            params = dict(lnode.config.get("parameters") or {})
            trust = str(lnode.config.get("trust_level") or "trusted")
            consumer_map[(logic_id, mode)] = CompiledLogicConsumer(
                logic_id=logic_id,
                camera_ids=target_cams,
                execution_mode=mode,
                attach_point=attach,
                parameters=params,
                trust_level=trust,
            )

        for cam_id in all_camera_ids:
            for assign in camera_logic_assignments.get(cam_id, []):
                if not assign.get("enabled", True):
                    continue
                logic_id = str(assign["logic_id"])
                mode = str(assign.get("execution_mode", "metadata"))
                key = (logic_id, mode)
                if key not in consumer_map:
                    consumer_map[key] = CompiledLogicConsumer(
                        logic_id=logic_id,
                        camera_ids=[cam_id],
                        execution_mode=mode,
                        attach_point=str(assign.get("attach_point", AttachmentPoint.POST_TRACKER.value)),
                        parameters=dict(assign.get("parameters") or {}),
                        trust_level=str(assign.get("trust_level", "trusted")),
                    )
                else:
                    if cam_id not in consumer_map[key].camera_ids:
                        consumer_map[key].camera_ids.append(cam_id)
                    if assign.get("parameters"):
                        consumer_map[key].parameters.update(assign["parameters"])

        return CompiledPipelinePlan(
            pipeline_id=config.pipeline_id,
            name=config.name,
            gpu_id=config.settings.gpu_id,
            batch_size=batch_size,
            mux_width=config.settings.mux_width,
            mux_height=config.settings.mux_height,
            batched_push_timeout_us=config.settings.batched_push_timeout_us,
            live_source=config.settings.live_source,
            restart_policy=config.settings.restart_policy,
            max_restarts=config.settings.max_restarts,
            backpressure_policy=config.settings.backpressure_policy,
            max_queue_size=config.settings.max_queue_size,
            enable_osd=config.settings.enable_osd,
            sources=sources,
            inference_stages=inference_stages,
            tracker=tracker_stage,
            logic_consumers=list(consumer_map.values()),
            native_plugins=native_plugins,
            outputs=outputs,
            deduplicated_inference_count=deduplicated_count,
        )
