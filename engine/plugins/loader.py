"""Dynamic plugin loader (executes ONLY inside pipeline worker processes, never API process)."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

from plugin_sdk.manifest import PluginManifest, validate_config_against_manifest


@dataclass
class LoadedPluginClass:
    manifest: PluginManifest
    plugin_class: type
    entrypoint_path: Path
    checksum_sha256: str


class PluginLoader:
    """Loads validated Python logic and probe modules from persistent storage."""

    @staticmethod
    def load_manifest(manifest_path: Path) -> PluginManifest:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
        return PluginManifest.model_validate(data)

    @staticmethod
    def compute_sha256(path: Path) -> str:
        h = hashlib.sha256()
        with path.open("rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                h.update(chunk)
        return h.hexdigest()

    def load_from_directory(self, plugin_dir: Path) -> LoadedPluginClass:
        manifest_path = plugin_dir / "manifest.json"
        if not manifest_path.exists():
            raise FileNotFoundError(f"Missing manifest.json in {plugin_dir}")

        manifest = self.load_manifest(manifest_path)
        entrypoint_path = (plugin_dir / manifest.entrypoint).resolve()
        if plugin_dir.resolve() not in entrypoint_path.parents:
            raise ValueError("Entrypoint path escapes plugin directory.")
        if not entrypoint_path.exists():
            raise FileNotFoundError(f"Entrypoint '{manifest.entrypoint}' missing in {plugin_dir}")

        checksum = self.compute_sha256(entrypoint_path)
        module_name = f"ds_user_plugin_{manifest.id}_{checksum[:10]}"

        if module_name in sys.modules:
            module = sys.modules[module_name]
        else:
            spec = importlib.util.spec_from_file_location(module_name, str(entrypoint_path))
            if spec is None or spec.loader is None:
                raise ImportError(f"Cannot create module spec for {entrypoint_path}")
            module = importlib.util.module_from_spec(spec)
            sys.modules[module_name] = module
            spec.loader.exec_module(module)

        plugin_cls = getattr(module, manifest.class_name, None)
        if plugin_cls is None:
            raise AttributeError(
                f"Class '{manifest.class_name}' not found in '{manifest.entrypoint}'."
            )

        return LoadedPluginClass(
            manifest=manifest,
            plugin_class=plugin_cls,
            entrypoint_path=entrypoint_path,
            checksum_sha256=checksum,
        )

    @staticmethod
    def instantiate(
        loaded: LoadedPluginClass,
        raw_config: dict[str, Any],
        context: Any,
    ) -> Any:
        validated_cfg = validate_config_against_manifest(loaded.manifest, raw_config)
        return loaded.plugin_class(validated_cfg, context)
