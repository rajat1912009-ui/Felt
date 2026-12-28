from __future__ import annotations
from .nexus import cleanup_background_shell_if_unused
import importlib
import json
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .integration import IntegrationContext
from .ledger import atomic_write
from .sources import (
    DEFAULT_SOURCES,
    SourceConfig,
    discover_local_features,
    extract_plugin_archive,
    is_plugin_archive,
    resolve_feature_dir,
)


class PluginError(RuntimeError):
    """Plugin discovery, manifest parsing, or lifecycle operation failed."""


@dataclass(frozen=True)
class PluginInfo:
    id: str
    name: str
    version: str
    description: str
    kind: str  # "toml" or "python"
    requires_build: bool
    installed: bool
    enabled: bool
    config_paths: tuple[str, ...]


def _read_plugins_state(state_file: Path) -> dict[str, Any]:
    if not state_file.is_file():
        return {"schema": 1, "plugins": {}}
    try:
        data = json.loads(state_file.read_text("utf-8"))
        if not isinstance(data, dict) or not isinstance(data.get("plugins"), dict):
            raise ValueError("Invalid plugins.json structure.")
        return data
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        raise PluginError(f"Cannot read plugin state {state_file}: {exc}") from exc


def _write_plugins_state(state_file: Path, data: dict[str, Any]) -> None:
    payload = (json.dumps(data, indent=2, sort_keys=True) + "\n").encode("utf-8")
    atomic_write(state_file, payload)


def _load_manifest(feature_dir: Path) -> dict[str, Any] | None:
    manifest_path = feature_dir / "plugin.toml"
    if not manifest_path.is_file():
        return None
    try:
        with manifest_path.open("rb") as fh:
            return tomllib.load(fh)
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise PluginError(f"Invalid plugin.toml in {feature_dir}: {exc}") from exc


def _load_python_module(feature_id: str):
    if not feature_id.replace("_", "").replace("-", "").isalnum():
        raise PluginError(f"Invalid plugin identifier: {feature_id!r}")
    module_name = f"features.{feature_id}.feature"
    try:
        return importlib.import_module(module_name)
    except ModuleNotFoundError as exc:
        if exc.name == module_name:
            raise PluginError(f"Plugin module not found: {module_name}") from exc
        raise


def _apply_toml_install(
    feature_id: str,
    feature_dir: Path,
    manifest: dict[str, Any],
    workspace: Path,
    state_home: Path,
) -> None:
    payload_root = feature_dir / manifest.get("payload_dir", "payload")

    required_upstream = manifest.get("requires_upstream", [])
    missing_upstream = [
        rel for rel in required_upstream if not (workspace / rel).is_file()
    ]
    if missing_upstream:
        raise PluginError(
            f"Workspace is missing required upstream files for {feature_id}:\n  "
            + "\n  ".join(missing_upstream)
        )

    ctx = IntegrationContext(workspace, feature_id, state_home=state_home)

    for entry in manifest.get("files", []):
        if isinstance(entry, str):
            src, dst = payload_root / entry, entry
        else:
            src = payload_root / entry["source"]
            dst = entry["target"]
        ctx.add_file(src, dst)

    for entry in manifest.get("shared_files", []):
        if isinstance(entry, str):
            src, dst = payload_root / entry, entry
        else:
            src = payload_root / entry["source"]
            dst = entry["target"]
        ctx.ensure_shared_file(src, dst)

    for block in manifest.get("blocks", []):
        anchor = block.get("anchors") or block.get("anchor")
        ctx.add_block(
            block["target"],
            key=block["key"],
            anchor=anchor,
            body=block["body"],
            position=block.get("position", "after"),
            comment=block.get("comment", "//"),
            regex=bool(block.get("regex", False)),
        )

    ctx.install()


def list_plugins(
    paths: dict[str, Path],
    *,
    sources: SourceConfig = DEFAULT_SOURCES,
) -> list[PluginInfo]:
    state = _read_plugins_state(paths["plugins_state"])["plugins"]
    available = set(discover_local_features(sources))
    all_ids = sorted(available | set(state.keys()))

    results: list[PluginInfo] = []
    for fid in all_ids:
        rec = state.get(fid, {})
        manifest = None
        kind = "python"
        if fid in available:
            fdir = resolve_feature_dir(fid, sources)
            manifest = _load_manifest(fdir)
            kind = "toml" if manifest is not None else "python"

        meta = manifest.get("plugin", {}) if manifest else {}
        results.append(
            PluginInfo(
                id=fid,
                name=meta.get("name", rec.get("name", fid)),
                version=meta.get("version", rec.get("version", "0.1.0")),
                description=meta.get("description", rec.get("description", "")),
                kind=kind,
                requires_build=bool(
                    meta.get("requires_build", rec.get("requires_build", False))
                ),
                installed=bool(rec.get("installed", False)),
                enabled=bool(rec.get("enabled", False)),
                config_paths=tuple(meta.get("config_paths", rec.get("config_paths", []))),
            )
        )
    return results


def install_plugin(
    feature_id: str,
    paths: dict[str, Path],
    *,
    sources: SourceConfig = DEFAULT_SOURCES,
) -> PluginInfo:
    workspace = paths["workspace"]
    state_home = paths["state"]

    if not workspace.is_dir():
        raise PluginError(
            f"Workspace does not exist: {workspace}. Run `uriel install` first."
        )

    if is_plugin_archive(feature_id) and Path(feature_id).expanduser().is_file():
        feature_id = extract_plugin_archive(feature_id, sources)

    feature_dir = resolve_feature_dir(feature_id, sources)
    manifest = _load_manifest(feature_dir)

    if manifest is not None:
        _apply_toml_install(feature_id, feature_dir, manifest, workspace, state_home)
        meta = manifest.get("plugin", {})
    else:
        module = _load_python_module(feature_id)
        action = getattr(module, "install", None)
        if not callable(action):
            raise PluginError(f"Plugin {feature_id!r} does not implement install().")
        ok = action(workspace, state_home=state_home)
        if ok is False:
            raise PluginError(f"Plugin {feature_id!r} aborted installation (incomplete payload).")
        meta = getattr(module, "PLUGIN_META", {})

    state = _read_plugins_state(paths["plugins_state"])
    state["plugins"][feature_id] = {
        "name": meta.get("name", feature_id),
        "version": meta.get("version", "0.1.0"),
        "description": meta.get("description", ""),
        "requires_build": bool(meta.get("requires_build", False)),
        "config_paths": list(meta.get("config_paths", [])),
        "installed": True,
        "enabled": True,
    }
    _write_plugins_state(paths["plugins_state"], state)

    return [p for p in list_plugins(paths, sources=sources) if p.id == feature_id][0]


def verify_plugin(
    feature_id: str,
    paths: dict[str, Path],
    *,
    sources: SourceConfig = DEFAULT_SOURCES,
) -> None:
    workspace = paths["workspace"]
    state_home = paths["state"]

    try:
        feature_dir = resolve_feature_dir(feature_id, sources)
        manifest = _load_manifest(feature_dir)
    except FileNotFoundError:
        manifest = None

    if manifest is not None:
        IntegrationContext(workspace, feature_id, state_home=state_home).verify()
        return

    try:
        module = _load_python_module(feature_id)
        action = getattr(module, "verify", None)
        if callable(action):
            action(workspace, state_home=state_home)
            return
    except PluginError:
        pass

    IntegrationContext(workspace, feature_id, state_home=state_home).verify()



def remove_plugin(
    feature_id: str,
    paths: dict[str, Path],
    *,
    sources: SourceConfig = DEFAULT_SOURCES,
) -> None:
    workspace = paths["workspace"]
    state_home = paths["state"]

    ctx = IntegrationContext(workspace, feature_id, state_home=state_home)
    if feature_id in ctx.list_installed_features():
        removed_by_module = False
        try:
            feature_dir = resolve_feature_dir(feature_id, sources)
            if _load_manifest(feature_dir) is None:
                module = _load_python_module(feature_id)
                action = getattr(module, "remove", None)
                if callable(action):
                    action(workspace, state_home=state_home)
                    removed_by_module = True
        except FileNotFoundError:
            pass

        if not removed_by_module:
            ctx.remove()

    cleanup_background_shell_if_unused(workspace, state_home=state_home)

    state = _read_plugins_state(paths["plugins_state"])
    state["plugins"].pop(feature_id, None)
    _write_plugins_state(paths["plugins_state"], state)

def disable_plugin(
    feature_id: str,
    paths: dict[str, Path],
    *,
    sources: SourceConfig = DEFAULT_SOURCES,
) -> None:
    state = _read_plugins_state(paths["plugins_state"])
    if feature_id not in state["plugins"]:
        raise PluginError(f"Plugin is not installed: {feature_id}")

    if not state["plugins"][feature_id].get("enabled", False):
        return

    workspace = paths["workspace"]
    state_home = paths["state"]

    ctx = IntegrationContext(workspace, feature_id, state_home=state_home)
    if feature_id in ctx.list_installed_features():
        ctx.remove()

    cleanup_background_shell_if_unused(workspace, state_home=state_home)

    state["plugins"][feature_id]["enabled"] = False
    _write_plugins_state(paths["plugins_state"], state)

def enable_plugin(
    feature_id: str,
    paths: dict[str, Path],
    *,
    sources: SourceConfig = DEFAULT_SOURCES,
) -> PluginInfo:
    state = _read_plugins_state(paths["plugins_state"])
    if feature_id not in state["plugins"]:
        raise PluginError(f"Plugin is not installed: {feature_id}")

    if state["plugins"][feature_id].get("enabled", False):
        return [p for p in list_plugins(paths, sources=sources) if p.id == feature_id][0]

    return install_plugin(feature_id, paths, sources=sources)
