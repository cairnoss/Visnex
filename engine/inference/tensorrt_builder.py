"""Model file validation and TensorRT engine compilation wrapper."""

from __future__ import annotations

import asyncio
from collections import deque
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional


@dataclass
class ModelValidationResult:
    valid: bool
    framework: str
    file_size_bytes: int
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    details: dict = field(default_factory=dict)


def validate_model_artifact(
    model_path: Path,
    config_path: Optional[Path] = None,
    labels_path: Optional[Path] = None,
) -> ModelValidationResult:
    """Validate ONNX or TensorRT engine artifact without assuming blind compatibility."""
    errors: list[str] = []
    warnings: list[str] = []
    details: dict = {}

    if not model_path.exists():
        return ModelValidationResult(
            valid=False,
            framework="unknown",
            file_size_bytes=0,
            errors=[f"Model file does not exist: {model_path.name}"],
        )

    size = model_path.stat().st_size
    if size == 0:
        return ModelValidationResult(
            valid=False,
            framework="unknown",
            file_size_bytes=0,
            errors=["Uploaded model file is empty (0 bytes)."],
        )

    suffix = model_path.suffix.lower()
    framework = "onnx" if suffix == ".onnx" else ("tensorrt" if suffix in {".engine", ".plan", ".trt"} else "unknown")

    if framework == "unknown":
        errors.append(f"Unsupported model file extension '{suffix}'. Expected .onnx, .engine, .plan, or .trt.")
    elif framework == "onnx":
        # Check optional onnx package if installed, otherwise verify non-empty protobuf header sanity
        try:
            import onnx  # type: ignore

            model = onnx.load(str(model_path), load_external_data=False)
            onnx.checker.check_model(model)
            inputs = [
                {
                    "name": inp.name,
                    "dims": [d.dim_value or str(d.dim_param) for d in inp.type.tensor_type.shape.dim],
                }
                for inp in model.graph.input
            ]
            outputs = [out.name for out in model.graph.output]
            details["inputs"] = inputs
            details["outputs"] = outputs
            details["ir_version"] = model.ir_version
            # DeepStream nvinfer requires explicit static or properly profiled dynamic batch/spatial dims
            if any(any(isinstance(d, str) and d for d in inp["dims"]) for inp in inputs):
                warnings.append(
                    "ONNX model contains dynamic tensor dimensions; specify explicit min/opt/max shapes or static infer-dims before TensorRT engine build."
                )
        except ImportError:
            warnings.append(
                "Python 'onnx' package is not installed; structural protobuf check skipped. "
                "Full TensorRT compatibility will be checked during trtexec build."
            )
        except Exception as exc:
            errors.append(f"Invalid ONNX model: {exc}")
    elif framework == "tensorrt":
        warnings.append(
            "Prebuilt TensorRT engines are tied to the exact GPU architecture (SM) and TensorRT version on which they were compiled."
        )

    if config_path and config_path.exists():
        text = config_path.read_text(encoding="utf-8", errors="ignore")
        if "[property]" not in text:
            errors.append("DeepStream nvinfer config file is missing '[property]' section.")
    elif suffix == ".onnx":
        warnings.append("No nvinfer config uploaded; a DeepStream config can be generated from model metadata.")

    if labels_path and labels_path.exists():
        labels = [line.strip() for line in labels_path.read_text(encoding="utf-8").splitlines() if line.strip()]
        details["label_count"] = len(labels)
        if not labels:
            warnings.append("Uploaded labels file contains 0 labels.")

    return ModelValidationResult(
        valid=len(errors) == 0,
        framework=framework,
        file_size_bytes=size,
        warnings=warnings,
        errors=errors,
        details=details,
    )


def find_trtexec() -> Optional[str]:
    """Locate the NVIDIA trtexec binary if present on the host or inside the DeepStream container."""
    return shutil.which("trtexec") or (
        "/usr/src/tensorrt/bin/trtexec" if Path("/usr/src/tensorrt/bin/trtexec").exists() else None
    )


def build_trtexec_command(
    trtexec_bin: str,
    onnx_path: Path,
    engine_output_path: Path,
    *,
    precision: str = "fp16",
    workspace_mb: int = 1024,
    min_shapes: Optional[str] = None,
    opt_shapes: Optional[str] = None,
    max_shapes: Optional[str] = None,
) -> list[str]:
    """Construct an argv list for NVIDIA trtexec without shell interpolation."""
    cmd = [
        trtexec_bin,
        f"--onnx={onnx_path}",
        f"--saveEngine={engine_output_path}",
        f"--memPoolSize=workspace:{workspace_mb}",
    ]
    prec = precision.lower()
    if prec == "fp16":
        cmd.append("--fp16")
    elif prec == "int8":
        cmd.append("--int8")

    if min_shapes and opt_shapes and max_shapes:
        cmd.extend(
            [
                f"--minShapes={min_shapes}",
                f"--optShapes={opt_shapes}",
                f"--maxShapes={max_shapes}",
            ]
        )
    return cmd


def update_nvinfer_engine_path(config_path: Path, engine_path: Path) -> None:
    """Update or insert model-engine-file inside a DeepStream nvinfer config."""
    if not config_path.exists():
        return
    resolved_engine = str(engine_path.resolve())
    lines = config_path.read_text(encoding="utf-8").splitlines()
    replaced = False
    new_lines: list[str] = []
    for line in lines:
        if line.strip().startswith("model-engine-file="):
            new_lines.append(f"model-engine-file={resolved_engine}")
            replaced = True
        else:
            new_lines.append(line)

    if not replaced:
        inserted = False
        with_insert: list[str] = []
        for line in new_lines:
            with_insert.append(line)
            if not inserted and line.strip().lower() == "[property]":
                with_insert.append(f"model-engine-file={resolved_engine}")
                inserted = True
        if not inserted:
            with_insert.append(f"model-engine-file={resolved_engine}")
        new_lines = with_insert

    config_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")


def build_tensorrt_engine(
    onnx_path: Path,
    engine_output_path: Path,
    *,
    precision: str = "fp16",
    max_batch_size: int = 4,
    workspace_mb: int = 1024,
    min_shapes: Optional[str] = None,
    opt_shapes: Optional[str] = None,
    max_shapes: Optional[str] = None,
) -> dict:
    """Safely invoke NVIDIA trtexec synchronously (list args, never shell=True) when available."""
    del max_batch_size
    trtexec = find_trtexec()
    if trtexec is None:
        return {
            "status": "unavailable",
            "message": "trtexec binary not found on this host. Run inside the DeepStream GPU container to compile TensorRT engines.",
            "engine_path": None,
        }

    engine_output_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = build_trtexec_command(
        trtexec,
        onnx_path,
        engine_output_path,
        precision=precision,
        workspace_mb=workspace_mb,
        min_shapes=min_shapes,
        opt_shapes=opt_shapes,
        max_shapes=max_shapes,
    )

    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600, check=False)
    if proc.returncode != 0:
        return {
            "status": "failed",
            "message": proc.stderr[-2000:] or proc.stdout[-2000:],
            "engine_path": None,
        }
    return {
        "status": "succeeded",
        "message": f"TensorRT engine compiled ({precision}) at {engine_output_path.name}",
        "engine_path": str(engine_output_path),
    }


async def _terminate_subprocess(proc: asyncio.subprocess.Process) -> None:
    """Gracefully terminate a subprocess, escalating to kill if needed."""
    if proc.returncode is not None:
        return
    try:
        proc.terminate()
        await asyncio.wait_for(proc.wait(), timeout=3.0)
    except asyncio.TimeoutError:
        try:
            proc.kill()
            await proc.wait()
        except ProcessLookupError:
            pass
    except ProcessLookupError:
        pass


async def build_tensorrt_engine_async(
    onnx_path: Path,
    engine_output_path: Path,
    *,
    precision: str = "fp16",
    max_batch_size: int = 4,
    workspace_mb: int = 1024,
    min_shapes: Optional[str] = None,
    opt_shapes: Optional[str] = None,
    max_shapes: Optional[str] = None,
    timeout_seconds: int = 600,
    on_log: Optional[Callable[[str], None]] = None,
) -> dict:
    """Asynchronously invoke NVIDIA trtexec without blocking the FastAPI event loop."""
    del max_batch_size
    trtexec = find_trtexec()
    if trtexec is None:
        return {
            "status": "unavailable",
            "message": "trtexec binary not found on this host. Run inside the DeepStream GPU container to compile TensorRT engines.",
            "engine_path": None,
        }

    engine_output_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = engine_output_path.with_name(engine_output_path.name + ".tmp")
    tmp_path.unlink(missing_ok=True)

    cmd = build_trtexec_command(
        trtexec,
        onnx_path,
        tmp_path,
        precision=precision,
        workspace_mb=workspace_mb,
        min_shapes=min_shapes,
        opt_shapes=opt_shapes,
        max_shapes=max_shapes,
    )

    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )

    tail_lines: deque[str] = deque(maxlen=40)
    deadline = time.monotonic() + max(1, timeout_seconds)

    try:
        assert proc.stdout is not None
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("TensorRT engine build timed out.")
            raw_line = await asyncio.wait_for(proc.stdout.readline(), timeout=remaining)
            if not raw_line:
                break
            line = raw_line.decode("utf-8", errors="replace").strip()
            if line:
                tail_lines.append(line)
                if on_log is not None:
                    on_log(line)

        remaining = max(1.0, deadline - time.monotonic())
        returncode = await asyncio.wait_for(proc.wait(), timeout=remaining)
    except asyncio.CancelledError:
        await _terminate_subprocess(proc)
        tmp_path.unlink(missing_ok=True)
        raise
    except (TimeoutError, asyncio.TimeoutError):
        await _terminate_subprocess(proc)
        tmp_path.unlink(missing_ok=True)
        return {
            "status": "failed",
            "message": f"TensorRT engine build timed out after {timeout_seconds}s.",
            "engine_path": None,
        }

    if returncode != 0 or not tmp_path.exists():
        tmp_path.unlink(missing_ok=True)
        tail_text = "\n".join(tail_lines)[-2000:]
        return {
            "status": "failed",
            "message": tail_text or f"trtexec exited with code {returncode}",
            "engine_path": None,
        }

    tmp_path.replace(engine_output_path)
    return {
        "status": "succeeded",
        "message": f"TensorRT engine compiled ({precision}) at {engine_output_path.name}",
        "engine_path": str(engine_output_path),
    }
