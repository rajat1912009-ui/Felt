from __future__ import annotations

import importlib
import json
import re
import sys
import tomllib
import fcntl

from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath
from types import ModuleType
from typing import Any

from contextlib import contextmanager
from typing import Any, Iterator 

from .integration import IntegrationContext
from .ledger import atomic_write
from .nexus import cleanup_background_shell_if_unused
from .archives import import_feature_archive, is_feature_archive


_FEATURE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
_DEFAULT_VERSION = "0.1.0"


class PluginError(RuntimeError):
    """Plugin discovery, manifest parsing, or lifecycle operation failed."""


@dataclass(frozen=True, slots=True)
class PluginInfo:
    id: str
    name: str
    version: str
    description: str
    kind: str
    requires_build: bool
    installed: bool
    enabled: bool
    config_paths: tuple[str, ...]


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

def _validate_feature_id(feature_id: str) -> str:
    """
    Validate a feature identifier.

    Input:
        feature_id: Feature directory name.

    Output:
        The validated identifier.

    Failures:
        Raises PluginError for invalid identifiers.

    Side effects:
        None.
    """
    if not isinstance(feature_id, str) or not _FEATURE_ID_RE.fullmatch(feature_id):
        raise PluginError(f"Invalid feature identifier: {feature_id!r}")

    return feature_id


def _validate_relative_path(value: Any, *, label: str) -> str:
    """
    Validate a manifest path as a safe workspace-relative POSIX path.

    Input:
        value: Path supplied by plugin.toml.
        label: Field name used in error messages.

    Output:
        Normalized POSIX-relative path.

    Failures:
        Raises PluginError for absolute paths, traversal, or invalid values.

    Side effects:
        None.
    """
    if not isinstance(value, str) or not value.strip():
        raise PluginError(f"{label} must be a non-empty path string.")

    if "\\" in value:
        raise PluginError(f"{label} must use POSIX path separators: {value!r}")

    posix_path = PurePosixPath(value)
    windows_path = PureWindowsPath(value)

    if (
        posix_path.is_absolute()
        or windows_path.is_absolute()
        or windows_path.drive
        or any(part in {"", ".", ".."} for part in posix_path.parts)
    ):
        raise PluginError(f"{label} is not a safe relative path: {value!r}")

    return posix_path.as_posix()


def _resolve_inside(path: Path, root: Path, *, label: str) -> Path:
    """
    Resolve a path and ensure it remains inside its designated root.

    Input:
        path: Candidate filesystem path.
        root: Allowed parent directory.

    Output:
        Canonical absolute path.

    Failures:
        Raises PluginError when resolution escapes root.

    Side effects:
        None.
    """
    try:
        resolved_root = root.resolve(strict=True)
        resolved_path = path.resolve(strict=True)
        resolved_path.relative_to(resolved_root)
    except (OSError, ValueError, RuntimeError) as exc:
        raise PluginError(
            f"{label} is missing or escapes its allowed directory: {path}"
        ) from exc

    return resolved_path


def _validate_metadata(metadata: Any, *, feature_id: str) -> dict[str, Any]:
    """
    Validate plugin metadata before running feature installation.

    Input:
        metadata: PLUGIN_META dictionary or plugin.toml [plugin] table.
        feature_id: Owning feature identifier.

    Output:
        Normalized metadata dictionary.

    Failures:
        Raises PluginError for malformed metadata or unsupported field types.

    Side effects:
        None.
    """
    if not isinstance(metadata, dict):
        raise PluginError(
            f"Metadata for feature {feature_id!r} must be a dictionary."
        )

    name = metadata.get("name", feature_id)
    version = metadata.get("version", _DEFAULT_VERSION)
    description = metadata.get("description", "")
    requires_build = metadata.get("requires_build", False)
    config_paths = metadata.get("config_paths", [])

    if not isinstance(name, str) or not name.strip():
        raise PluginError(f"Invalid name in metadata for {feature_id!r}.")

    if not isinstance(version, str) or not version.strip():
        raise PluginError(f"Invalid version in metadata for {feature_id!r}.")

    if not isinstance(description, str):
        raise PluginError(
            f"Invalid description in metadata for {feature_id!r}."
        )

    if not isinstance(requires_build, bool):
        raise PluginError(
            f"requires_build must be a boolean for {feature_id!r}."
        )

    if not isinstance(config_paths, list) or not all(
        isinstance(path, str) and path.strip()
        for path in config_paths
    ):
        raise PluginError(
            f"config_paths must be a list of non-empty strings for {feature_id!r}."
        )

    return {
        "name": name.strip(),
        "version": version.strip(),
        "description": description,
        "requires_build": requires_build,
        "config_paths": list(config_paths),
    }


# ---------------------------------------------------------------------------
# Persistent plugin state
# ---------------------------------------------------------------------------

@contextmanager
def _plugins_state_lock(state_file: Path) -> Iterator[None]:
    """
    Serialize read-modify-write operations on one workspace's plugin state.

    Input:
        state_file: Path to the workspace's plugins.json.

    Output:
        A context manager yielding while the metadata lock is held.

    Failures:
        Raises PluginError if the lock directory or file cannot be accessed.

    Side effects:
        Creates the parent directory and plugins.lock file when necessary.
    """
    lock_path = state_file.with_name("plugins.lock")

    try:
        state_file.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise PluginError(
            f"Could not create plugin state directory "
            f"{state_file.parent}: {exc}"
        ) from exc

    if lock_path.is_symlink():
        raise PluginError(
            f"Plugin state lock must not be a symlink: {lock_path}"
        )

    try:
        stream = lock_path.open("a+b")
    except OSError as exc:
        raise PluginError(
            f"Could not open plugin state lock {lock_path}: {exc}"
        ) from exc

    with stream:
        try:
            fcntl.flock(stream.fileno(), fcntl.LOCK_EX)
        except OSError as exc:
            raise PluginError(
                f"Could not acquire plugin state lock {lock_path}: {exc}"
            ) from exc

        try:
            yield
        finally:
            fcntl.flock(stream.fileno(), fcntl.LOCK_UN)

def _read_plugins_state(state_file: Path) -> dict[str, Any]:
    """
    Read and validate the plugin state file.

    Input:
        state_file: Path to plugins.json.

    Output:
        Validated state dictionary. A missing file produces an empty state.

    Failures:
        Raises PluginError for unreadable or malformed state.

    Side effects:
        Reads the state file.
    """
    if not state_file.exists():
        return {"schema": 1, "plugins": {}}

    try:
        state = json.loads(state_file.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise PluginError(
            f"Cannot read plugin state {state_file}: {exc}"
        ) from exc

    if (
        not isinstance(state, dict)
        or state.get("schema") != 1
        or not isinstance(state.get("plugins"), dict)
    ):
        raise PluginError(f"Invalid plugin state structure: {state_file}")

    for feature_id, record in state["plugins"].items():
        _validate_feature_id(feature_id)

        if not isinstance(record, dict):
            raise PluginError(
                f"Invalid state record for feature {feature_id!r}."
            )

    return state


def _write_plugins_state(state_file: Path, state: dict[str, Any]) -> None:
    """
    Atomically write plugin state.

    Input:
        state_file: Destination plugins.json path.
        state: Complete validated state dictionary.

    Output:
        None.

    Failures:
        Propagates filesystem errors from atomic_write().

    Side effects:
        Replaces the state file atomically.
    """
    payload = (
        json.dumps(state, indent=2, sort_keys=True) + "\n"
    ).encode("utf-8")

    atomic_write(state_file, payload)


def _set_plugin_record(
    paths: dict[str, Path],
    feature_id: str,
    metadata: dict[str, Any],
    *,
    installed: bool,
    enabled: bool,
) -> None:
    """
    Update one plugin's persistent state record.

    Input:
        paths: Workspace path dictionary.
        feature_id: Feature identifier.
        metadata: Normalized plugin metadata.
        installed: Whether integration is installed.
        enabled: Whether the plugin is enabled.

    Output:
        None.

    Failures:
        Raises PluginError if the state cannot be read or updated.

    Side effects:
        Serializes and atomically updates plugins.json.
    """
    state_file = paths["plugins_state"]

    with _plugins_state_lock(state_file):
        state = _read_plugins_state(state_file)

        state["plugins"][feature_id] = {
            **metadata,
            "installed": installed,
            "enabled": enabled,
        }

        _write_plugins_state(state_file, state)



def _remove_plugin_record(
    paths: dict[str, Path],
    feature_id: str,
) -> None:
    """
    Remove one plugin's persistent metadata record.

    Input:
        paths: Workspace path dictionary.
        feature_id: Feature identifier.

    Output:
        None.

    Failures:
        Raises PluginError if the state cannot be read or updated.

    Side effects:
        Serializes and atomically updates plugins.json.
    """
    state_file = paths["plugins_state"]

    with _plugins_state_lock(state_file):
        state = _read_plugins_state(state_file)
        state["plugins"].pop(feature_id, None)
        _write_plugins_state(state_file, state)


def _set_plugin_enabled(
    paths: dict[str, Path],
    feature_id: str,
    *,
    enabled: bool,
) -> None:
    """
    Update the enabled flag of an installed plugin.

    Input:
        paths: Workspace path dictionary.
        feature_id: Feature identifier.
        enabled: Desired enabled state.

    Output:
        None.

    Failures:
        Raises PluginError if the feature has no installed metadata record.

    Side effects:
        Serializes and atomically updates plugins.json.
    """
    state_file = paths["plugins_state"]

    with _plugins_state_lock(state_file):
        state = _read_plugins_state(state_file)
        record = state["plugins"].get(feature_id)

        if record is None or not record.get("installed", False):
            raise PluginError(
                f"Cannot update enabled state for uninstalled feature: "
                f"{feature_id}"
            )

        record["enabled"] = enabled
        _write_plugins_state(state_file, state)






# ---------------------------------------------------------------------------
# Feature discovery and loading
# ---------------------------------------------------------------------------

def _feature_directory(feature_id: str, feature_root: Path) -> Path:
    """
    Resolve a feature directory beneath the configured feature root.

    Input:
        feature_id: Feature identifier.
        feature_root: Configured local feature directory.

    Output:
        Existing canonical feature directory.

    Failures:
        Raises PluginError when the feature is missing or escapes feature_root.

    Side effects:
        None.
    """
    feature_id = _validate_feature_id(feature_id)
    root = feature_root.expanduser().resolve(strict=False)
    candidate = root / feature_id

    if candidate.is_symlink():
        raise PluginError(f"Feature directory cannot be a symlink: {candidate}")

    if not candidate.is_dir():
        raise PluginError(f"Feature directory not found: {candidate}")

    return _resolve_inside(candidate, root, label="Feature directory")


def _discover_features(feature_root: Path) -> list[str]:
    """
    Discover valid local feature directories.

    Input:
        feature_root: Configured local feature directory.

    Output:
        Sorted feature identifiers containing plugin.toml or feature.py.

    Failures:
        Raises PluginError if the feature root exists but cannot be read.

    Side effects:
        Reads the feature directory.
    """
    root = feature_root.expanduser().resolve(strict=False)

    if not root.exists():
        return []

    if not root.is_dir():
        raise PluginError(f"Feature root is not a directory: {root}")

    try:
        entries = sorted(root.iterdir())
    except OSError as exc:
        raise PluginError(f"Cannot inspect feature root {root}: {exc}") from exc

    discovered: list[str] = []

    for entry in entries:
        if entry.is_symlink() or not entry.is_dir():
            continue

        if not _FEATURE_ID_RE.fullmatch(entry.name):
            continue

        if (entry / "plugin.toml").is_file() or (entry / "feature.py").is_file():
            discovered.append(entry.name)

    return discovered


def _load_manifest(feature_dir: Path) -> dict[str, Any] | None:
    """
    Load a feature's optional TOML manifest.

    Input:
        feature_dir: Existing feature directory.

    Output:
        Parsed manifest dictionary, or None for Python-only features.

    Failures:
        Raises PluginError for invalid TOML or a non-table root.

    Side effects:
        Reads plugin.toml.
    """
    manifest_path = feature_dir / "plugin.toml"

    if not manifest_path.exists():
        return None

    if manifest_path.is_symlink() or not manifest_path.is_file():
        raise PluginError(f"Manifest must be a regular file: {manifest_path}")

    try:
        with manifest_path.open("rb") as manifest_file:
            manifest = tomllib.load(manifest_file)
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise PluginError(
            f"Cannot parse manifest {manifest_path}: {exc}"
        ) from exc

    if not isinstance(manifest, dict):
        raise PluginError(f"Manifest root must be a table: {manifest_path}")

    return manifest


def _load_python_module(
    feature_id: str,
    feature_root: Path,
) -> ModuleType:
    """
    Import a Python feature from the configured feature directory.

    Input:
        feature_id: Feature identifier.
        feature_root: Configured local feature directory.

    Output:
        Imported features.<feature_id>.feature module.

    Failures:
        Raises PluginError if the module is missing or the package conflicts.
        Internal import errors from the feature are allowed to propagate.

    Side effects:
        Registers feature_root as a search path for the features package.
    """
    feature_id = _validate_feature_id(feature_id)
    feature_dir = _feature_directory(feature_id, feature_root)
    root = feature_root.expanduser().resolve(strict=True)

    if not (feature_dir / "feature.py").is_file():
        raise PluginError(
            f"Python feature module not found: {feature_dir / 'feature.py'}"
        )

    package = sys.modules.get("features")

    if package is None:
        package = ModuleType("features")
        package.__package__ = "features"
        package.__path__ = [str(root)]
        sys.modules["features"] = package
    else:
        package_path = getattr(package, "__path__", None)

        if package_path is None:
            raise PluginError(
                "An incompatible Python module named 'features' is already loaded."
            )

        if str(root) not in package_path:
            package_path.append(str(root))

    importlib.invalidate_caches()

    module_name = f"features.{feature_id}.feature"

    try:
        return importlib.import_module(module_name)
    except ModuleNotFoundError as exc:
        if exc.name == module_name:
            raise PluginError(
                f"Feature module could not be imported: {module_name}"
            ) from exc
        raise


# ---------------------------------------------------------------------------
# TOML feature installation
# ---------------------------------------------------------------------------

def _manifest_file_entries(
    manifest: dict[str, Any],
    *,
    feature_dir: Path,
) -> tuple[list[tuple[Path, str]], list[tuple[Path, str]]]:
    """
    Validate and resolve exclusive and shared payload file entries.

    Input:
        manifest: Parsed plugin.toml dictionary.
        feature_dir: Feature directory containing the payload.

    Output:
        Tuple of (exclusive_files, shared_files), each containing source and
        workspace-relative destination paths.

    Failures:
        Raises PluginError for invalid entries, missing payloads, or traversal.

    Side effects:
        Reads filesystem metadata but does not modify the workspace.
    """
    payload_name = manifest.get("payload_dir", "payload")
    payload_relative = _validate_relative_path(
        payload_name,
        label="payload_dir",
    )

    payload_root = _resolve_inside(
        feature_dir / payload_relative,
        feature_dir,
        label="Payload directory",
    )

    if not payload_root.is_dir():
        raise PluginError(f"Payload directory is missing: {payload_root}")

    def parse_entries(
        entries: Any,
        *,
        label: str,
    ) -> list[tuple[Path, str]]:
        if not isinstance(entries, list):
            raise PluginError(f"Manifest field {label!r} must be a list.")

        parsed: list[tuple[Path, str]] = []

        for index, entry in enumerate(entries):
            entry_label = f"{label}[{index}]"

            if isinstance(entry, str):
                source_value = entry
                target_value = entry
            elif isinstance(entry, dict):
                source_value = entry.get("source")
                target_value = entry.get("target")
            else:
                raise PluginError(
                    f"{entry_label} must be a path string or a table."
                )

            source_relative = _validate_relative_path(
                source_value,
                label=f"{entry_label}.source",
            )
            target_relative = _validate_relative_path(
                target_value,
                label=f"{entry_label}.target",
            )

            source_path = _resolve_inside(
                payload_root / source_relative,
                payload_root,
                label=f"Payload source {entry_label}",
            )

            if source_path.is_symlink() or not source_path.is_file():
                raise PluginError(
                    f"Payload source must be a regular file: {source_path}"
                )

            parsed.append((source_path, target_relative))

        return parsed

    exclusive_files = parse_entries(
        manifest.get("files", []),
        label="files",
    )
    shared_files = parse_entries(
        manifest.get("shared_files", []),
        label="shared_files",
    )

    exclusive_targets = {target for _, target in exclusive_files}
    shared_targets = {target for _, target in shared_files}

    overlap = exclusive_targets & shared_targets

    if overlap:
        raise PluginError(
            "A payload destination cannot be both exclusive and shared: "
            + ", ".join(sorted(overlap))
        )

    return exclusive_files, shared_files


def _validate_required_upstream(
    manifest: dict[str, Any],
    workspace: Path,
) -> None:
    """
    Validate required upstream files declared by a TOML feature.

    Input:
        manifest: Parsed plugin.toml dictionary.
        workspace: Target Caelestia workspace.

    Output:
        None.

    Failures:
        Raises PluginError for malformed requirements or missing files.

    Side effects:
        Reads workspace filesystem metadata.
    """
    required = manifest.get("requires_upstream", [])

    if not isinstance(required, list):
        raise PluginError("requires_upstream must be a list.")

    missing: list[str] = []

    for index, relative_path in enumerate(required):
        safe_path = _validate_relative_path(
            relative_path,
            label=f"requires_upstream[{index}]",
        )

        if not (workspace / safe_path).is_file():
            missing.append(safe_path)

    if missing:
        raise PluginError(
            "Workspace is missing required upstream files:\n  "
            + "\n  ".join(missing)
        )


def _validate_blocks(manifest: dict[str, Any]) -> list[dict[str, Any]]:
    """
    Validate declarative block contributions before staging integration.

    Input:
        manifest: Parsed plugin.toml dictionary.

    Output:
        Normalized block definitions.

    Failures:
        Raises PluginError for missing fields or invalid block values.

    Side effects:
        None.
    """
    blocks = manifest.get("blocks", [])

    if not isinstance(blocks, list):
        raise PluginError("Manifest field 'blocks' must be a list.")

    normalized: list[dict[str, Any]] = []
    seen_keys: set[str] = set()

    for index, block in enumerate(blocks):
        label = f"blocks[{index}]"

        if not isinstance(block, dict):
            raise PluginError(f"{label} must be a table.")

        target = _validate_relative_path(
            block.get("target"),
            label=f"{label}.target",
        )
        key = block.get("key")
        body = block.get("body")
        position = block.get("position", "after")
        comment = block.get("comment", "//")
        regex = block.get("regex", False)

        anchor = block.get("anchors") or block.get("anchor")

        if not isinstance(key, str) or not key.strip():
            raise PluginError(f"{label}.key must be a non-empty string.")

        if key in seen_keys:
            raise PluginError(f"Duplicate block key in manifest: {key!r}")

        seen_keys.add(key)

        if isinstance(anchor, str):
            anchors: str | list[str] = anchor
            valid_anchor = bool(anchor)
        elif isinstance(anchor, list):
            anchors = anchor
            valid_anchor = bool(anchor) and all(
                isinstance(value, str) and value
                for value in anchor
            )
        else:
            anchors = ""
            valid_anchor = False

        if not valid_anchor:
            raise PluginError(
                f"{label} must define a non-empty anchor or anchors list."
            )

        if not isinstance(body, str) or not body:
            raise PluginError(f"{label}.body must be a non-empty string.")

        if position not in {"before", "after"}:
            raise PluginError(
                f"{label}.position must be 'before' or 'after'."
            )

        if (
            not isinstance(comment, str)
            or not comment
            or "\n" in comment
            or "\r" in comment
        ):
            raise PluginError(f"{label}.comment is invalid.")

        if not isinstance(regex, bool):
            raise PluginError(f"{label}.regex must be a boolean.")

        normalized.append(
            {
                "target": target,
                "key": key,
                "anchor": anchors,
                "body": body,
                "position": position,
                "comment": comment,
                "regex": regex,
            }
        )

    return normalized


def _apply_toml_install(
    feature_id: str,
    feature_dir: Path,
    manifest: dict[str, Any],
    workspace: Path,
    state_home: Path,
) -> None:
    """
    Stage and atomically install a declarative TOML feature.

    Input:
        feature_id: Feature identifier.
        feature_dir: Feature directory.
        manifest: Parsed plugin.toml dictionary.
        workspace: Target workspace.
        state_home: Per-workspace integration ledger directory.

    Output:
        None.

    Failures:
        Raises PluginError for invalid manifests or missing payloads.
        IntegrationError propagates if the transaction cannot be committed.

    Side effects:
        Commits the feature's integration contributions to the workspace.
    """
    _validate_required_upstream(manifest, workspace)

    exclusive_files, shared_files = _manifest_file_entries(
        manifest,
        feature_dir=feature_dir,
    )
    blocks = _validate_blocks(manifest)

    context = IntegrationContext(
        workspace,
        feature_id,
        state_home=state_home,
    )

    for source, destination in exclusive_files:
        context.add_file(source, destination)

    for source, destination in shared_files:
        context.ensure_shared_file(source, destination)

    for block in blocks:
        context.add_block(
            block["target"],
            key=block["key"],
            anchor=block["anchor"],
            body=block["body"],
            position=block["position"],
            comment=block["comment"],
            regex=block["regex"],
        )

    context.install()


# ---------------------------------------------------------------------------
# Public lifecycle API
# ---------------------------------------------------------------------------

def list_plugins(
    paths: dict[str, Path],
    *,
    feature_root: Path,
) -> list[PluginInfo]:
    """
    List discovered and previously installed features.

    Input:
        paths: Workspace path dictionary.
        feature_root: Configured local feature directory.

    Output:
        Sorted PluginInfo records.

    Failures:
        Raises PluginError for invalid plugin state or manifests.

    Side effects:
        Reads feature directories and plugins.json.
    """
    state = _read_plugins_state(paths["plugins_state"])["plugins"]
    available = set(_discover_features(feature_root))
    all_ids = sorted(available | set(state))

    results: list[PluginInfo] = []

    for feature_id in all_ids:
        record = state.get(feature_id, {})
        metadata: dict[str, Any] = {}
        kind = "python"

        if feature_id in available:
            feature_dir = _feature_directory(feature_id, feature_root)
            manifest = _load_manifest(feature_dir)

            if manifest is not None:
                kind = "toml"
                metadata = _validate_metadata(
                    manifest.get("plugin", {}),
                    feature_id=feature_id,
                )

        if not metadata:
            metadata = {
                "name": record.get("name", feature_id),
                "version": record.get("version", _DEFAULT_VERSION),
                "description": record.get("description", ""),
                "requires_build": record.get("requires_build", False),
                "config_paths": record.get("config_paths", []),
            }

        normalized = _validate_metadata(
            metadata,
            feature_id=feature_id,
        )

        results.append(
            PluginInfo(
                id=feature_id,
                name=normalized["name"],
                version=normalized["version"],
                description=normalized["description"],
                kind=kind,
                requires_build=normalized["requires_build"],
                installed=bool(record.get("installed", False)),
                enabled=bool(record.get("enabled", False)),
                config_paths=tuple(normalized["config_paths"]),
            )
        )

    return results


def install_plugin(
    feature_id: str,
    paths: dict[str, Path],
    *,
    feature_root: Path,
) -> PluginInfo:
    """
    Install a local Python or TOML feature into one workspace.

    Input:
        feature_id: Feature identifier or supported archive path.
        paths: Workspace path dictionary.
        feature_root: Configured local feature directory.

    Output:
        PluginInfo for the installed feature.

    Failures:
        Raises PluginError for invalid features or failed installation.
        Feature and integration errors propagate with their original context.

    Side effects:
        May extract an archive, modify the workspace transactionally, and
        update plugins.json.
    """
    workspace = paths["workspace"]
    state_home = paths["state"]

    if not workspace.is_dir():
        raise PluginError(
            f"Workspace does not exist: {workspace}. Run `uriel install` first."
        )

    if is_feature_archive(feature_id):
        archive_path = Path(feature_id).expanduser()

        try:
            feature_id = import_feature_archive(
                archive_path,
                feature_root,
            )
        except (OSError, ValueError) as exc:
            raise PluginError(
                f"Could not import feature archive {archive_path}: {exc}"
            ) from exc

    feature_id = _validate_feature_id(feature_id)
    feature_dir = _feature_directory(feature_id, feature_root)
    manifest = _load_manifest(feature_dir)

    if manifest is not None:
        metadata = _validate_metadata(
            manifest.get("plugin", {}),
            feature_id=feature_id,
        )

        _apply_toml_install(
            feature_id,
            feature_dir,
            manifest,
            workspace,
            state_home,
        )
    else:
        module = _load_python_module(feature_id, feature_root)
        metadata = _validate_metadata(
            getattr(module, "PLUGIN_META", {}),
            feature_id=feature_id,
        )

        action = getattr(module, "install", None)

        if not callable(action):
            raise PluginError(
                f"Python feature {feature_id!r} does not implement install()."
            )

        outcome = action(workspace, state_home=state_home)

        if outcome is False:
            raise PluginError(
                f"Feature {feature_id!r} aborted installation."
            )

    _set_plugin_record(
        paths,
        feature_id,
        metadata,
        installed=True,
        enabled=True,
    )

    return next(
        plugin
        for plugin in list_plugins(paths, feature_root=feature_root)
        if plugin.id == feature_id
    )


def verify_plugin(
    feature_id: str,
    paths: dict[str, Path],
    *,
    feature_root: Path,
) -> None:
    """
    Verify one installed feature.

    Input:
        feature_id: Feature identifier.
        paths: Workspace path dictionary.
        feature_root: Configured local feature directory.

    Output:
        None.

    Failures:
        Raises PluginError if the feature is missing or invalid.
        Propagates feature import and integration verification failures.

    Side effects:
        Reads feature files and the integration ledger.
    """
    feature_id = _validate_feature_id(feature_id)
    workspace = paths["workspace"]
    state_home = paths["state"]

    feature_dir = _feature_directory(feature_id, feature_root)
    manifest = _load_manifest(feature_dir)

    if manifest is not None:
        IntegrationContext(
            workspace,
            feature_id,
            state_home=state_home,
        ).verify()
        return

    module = _load_python_module(feature_id, feature_root)
    action = getattr(module, "verify", None)

    if callable(action):
        action(workspace, state_home=state_home)
        return

    IntegrationContext(
        workspace,
        feature_id,
        state_home=state_home,
    ).verify()

def remove_plugin(
    feature_id: str,
    paths: dict[str, Path],
    *,
    feature_root: Path,
) -> None:
    """
    Remove one feature and its recorded integration contributions.

    Input:
        feature_id: Feature identifier.
        paths: Workspace path dictionary.
        feature_root: Configured local feature directory.

    Output:
        None.

    Failures:
        Raises PluginError for invalid identifiers or plugin state.
        Propagates feature and integration errors.

    Side effects:
        Removes feature contributions and updates plugins.json.
    """
    feature_id = _validate_feature_id(feature_id)
    workspace = paths["workspace"]
    state_home = paths["state"]

    context = IntegrationContext(
        workspace,
        feature_id,
        state_home=state_home,
    )

    if feature_id not in context.list_installed_features():
        _remove_plugin_record(paths, feature_id)
        return

    feature_dir = None

    try:
        feature_dir = _feature_directory(feature_id, feature_root)
    except PluginError:
        # An installed feature may have been removed from disk.
        pass

    removed_by_feature = False

    if feature_dir is not None and _load_manifest(feature_dir) is None:
        module = _load_python_module(feature_id, feature_root)
        action = getattr(module, "remove", None)

        if callable(action):
            action(workspace, state_home=state_home)
            removed_by_feature = True

    if not removed_by_feature:
        context.remove()

    cleanup_background_shell_if_unused(
        workspace,
        state_home=state_home,
    )

    _remove_plugin_record(paths, feature_id)

def disable_plugin(
    feature_id: str,
    paths: dict[str, Path],
    *,
    feature_root: Path,
) -> None:
    """
    Disable an installed feature while retaining its metadata record.

    Input:
        feature_id: Feature identifier.
        paths: Workspace path dictionary.
        feature_root: Configured local feature directory.

    Output:
        None.

    Failures:
        Raises PluginError if the feature is not installed.
        Propagates feature and integration errors.

    Side effects:
        Removes integration contributions and marks the feature disabled.
    """
    feature_id = _validate_feature_id(feature_id)
    state = _read_plugins_state(paths["plugins_state"])
    record = state["plugins"].get(feature_id)

    if record is None or not record.get("installed", False):
        raise PluginError(f"Feature is not installed: {feature_id}")

    if not record.get("enabled", False):
        return

    workspace = paths["workspace"]
    state_home = paths["state"]

    context = IntegrationContext(
        workspace,
        feature_id,
        state_home=state_home,
    )

    feature_dir = None

    try:
        feature_dir = _feature_directory(feature_id, feature_root)
    except PluginError:
        pass

    removed_by_feature = False

    if feature_dir is not None and _load_manifest(feature_dir) is None:
        module = _load_python_module(feature_id, feature_root)
        action = getattr(module, "remove", None)

        if callable(action):
            action(workspace, state_home=state_home)
            removed_by_feature = True

    if not removed_by_feature:
        if feature_id in context.list_installed_features():
            context.remove()

    cleanup_background_shell_if_unused(
        workspace,
        state_home=state_home,
    )

    _set_plugin_enabled(
        paths,
        feature_id,
        enabled=False,
    )

def enable_plugin(
    feature_id: str,
    paths: dict[str, Path],
    *,
    feature_root: Path,
) -> PluginInfo:
    """
    Reinstall a disabled feature using its current feature definition.

    Input:
        feature_id: Feature identifier.
        paths: Workspace path dictionary.
        feature_root: Configured local feature directory.

    Output:
        PluginInfo for the enabled feature.

    Failures:
        Raises PluginError if the feature is not installed or installation fails.

    Side effects:
        Installs feature contributions and marks the feature enabled.
    """
    feature_id = _validate_feature_id(feature_id)
    state = _read_plugins_state(paths["plugins_state"])
    record = state["plugins"].get(feature_id)

    if record is None or not record.get("installed", False):
        raise PluginError(f"Feature is not installed: {feature_id}")

    if record.get("enabled", False):
        return next(
            plugin
            for plugin in list_plugins(paths, feature_root=feature_root)
            if plugin.id == feature_id
        )

    return install_plugin(
        feature_id,
        paths,
        feature_root=feature_root,
    )
