

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .config import DEFAULT_CONFIG_PATH, UrielConfig


class PathsError(RuntimeError):
    """A Uriel filesystem path could not be resolved or prepared safely."""


@dataclass(frozen=True, slots=True)
class UrielPaths:
    """
    Canonical filesystem layout for one Uriel installation.

    All paths are absolute. Storage locations come from UrielConfig;
    state_root is derived from the configured targets directory.
    """

    config_file: Path
    config_dir: Path

    upstream: Path
    workspaces: Path
    features: Path
    builds: Path

    state_root: Path
    targets: Path
    upstream_manifest: Path

    shell_config: Path
    default_workspace: str


def resolve_paths(
    config: UrielConfig,
    *,
    config_path: str | Path = DEFAULT_CONFIG_PATH,
) -> UrielPaths:
    """
    Resolve the validated configuration into canonical absolute paths.

    Input:
        config: Validated UrielConfig from core.config.load_config().
        config_path: TOML configuration file location.

    Output:
        Immutable UrielPaths containing all canonical Uriel locations.

    Failures:
        Raises PathsError if a configured path cannot be resolved.

    Side effects:
        None. Does not create directories or modify files.
    """
    try:
        resolved_config = Path(config_path).expanduser().resolve(strict=False)

        upstream = Path(config.paths.upstream).expanduser().resolve(strict=False)
        workspaces = Path(config.paths.workspaces).expanduser().resolve(strict=False)
        features = Path(config.paths.features).expanduser().resolve(strict=False)
        builds = Path(config.paths.builds).expanduser().resolve(strict=False)
        targets = Path(config.paths.targets).expanduser().resolve(strict=False)

        shell_config = (
            Path(config.runtime.shell_config)
            .expanduser()
            .resolve(strict=False)
        )

        state_root = targets.parent

        return UrielPaths(
            config_file=resolved_config,
            config_dir=resolved_config.parent,
            upstream=upstream,
            workspaces=workspaces,
            features=features,
            builds=builds,
            state_root=state_root,
            targets=targets,
            upstream_manifest=state_root / "upstream.json",
            shell_config=shell_config,
            default_workspace=config.workspace.default,
        )

    except (OSError, RuntimeError, ValueError) as exc:
        raise PathsError(f"Could not resolve Uriel paths: {exc}") from exc


def validate_workspace_name(name: str) -> str:
    """
    Validate a workspace identifier before using it in a filesystem path.

    Input:
        name: Workspace identifier.

    Output:
        The validated workspace identifier.

    Failures:
        Raises PathsError for empty names, separators, or traversal names.

    Side effects:
        None.
    """
    if not isinstance(name, str):
        raise PathsError("Workspace name must be a string.")

    name = name.strip()

    if not name or name in {".", ".."}:
        raise PathsError(f"Invalid workspace name: {name!r}")

    if "/" in name or "\\" in name:
        raise PathsError(
            f"Workspace name cannot contain path separators: {name!r}"
        )

    return name

def workspace_paths(
    name: str | None = None,
    *,
    paths: UrielPaths,
) -> dict[str, Path]:
    """
    Return canonical paths for one isolated workspace.

    Build output is stored separately from the mutable source workspace.
    This keeps the build cache intact when the workspace is rebuilt.

    Input:
        name: Workspace identifier, or None for the configured default.
        paths: Resolved UrielPaths instance.

    Output:
        Workspace path mapping including the per-workspace build directory.

    Failures:
        Raises PathsError for invalid names, symlinked targets,
        non-directory targets, or paths escaping configured storage roots.

    Side effects:
        None.
    """
    workspace_name = validate_workspace_name(
        name if name is not None else paths.default_workspace
    )

    candidates = {
        "root": paths.workspaces / workspace_name,
        "state": paths.targets / workspace_name,
        "build_dir": paths.builds / workspace_name,
    }

    resolved: dict[str, Path] = {}

    allowed_roots = {
        "root": paths.workspaces,
        "state": paths.targets,
        "build_dir": paths.builds,
    }

    for label, candidate in candidates.items():
        if candidate.is_symlink():
            raise PathsError(
                f"Workspace {label} path must not be a symlink: {candidate}"
            )

        if candidate.exists() and not candidate.is_dir():
            raise PathsError(
                f"Workspace {label} path is not a directory: {candidate}"
            )

        canonical = candidate.resolve(strict=False)

        try:
            canonical.relative_to(allowed_roots[label])
        except ValueError as exc:
            raise PathsError(
                f"Workspace {label} path escapes its configured root: "
                f"{canonical}"
            ) from exc

        resolved[label] = canonical

    root = resolved["root"]
    state = resolved["state"]

    return {
        "name": Path(workspace_name),
        "root": root,
        "upstream": paths.upstream,
        "upstream_manifest": paths.upstream_manifest,
        "workspace": root / "caelestia",
        "state": state,
        "plugins_state": state / "plugins.json",
        "build_dir": resolved["build_dir"],
    }


def create_storage_directories(paths: UrielPaths) -> None:
    """
    Explicitly create Uriel-managed storage directories.

    Input:
        paths: Resolved UrielPaths instance.

    Output:
        None.

    Failures:
        Raises PathsError if a path exists as a non-directory or cannot
        be created.

    Side effects:
        Creates Uriel's storage directories. Does not create the Caelestia
        runtime configuration directory or modify existing files.
    """
    directories = (
        paths.upstream,
        paths.workspaces,
        paths.features,
        paths.builds,
        paths.state_root,
        paths.targets,
    )

    for directory in directories:
        try:
            if directory.exists() and not directory.is_dir():
                raise PathsError(
                    f"Storage path exists but is not a directory: {directory}"
                )

            directory.mkdir(parents=True, exist_ok=True)

        except OSError as exc:
            raise PathsError(
                f"Could not create storage directory {directory}: {exc}"
            ) from exc
