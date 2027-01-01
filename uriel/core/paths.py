

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .config import DEFAULT_CONFIG_PATH, UrielConfig


# ---------------------------------------------------------------------------
# Canonical storage roots
# ---------------------------------------------------------------------------

PROJECT_ROOT = Path(__file__).resolve().parents[2]
STORAGE_ROOT = PROJECT_ROOT / "tests"
FEATURE_ROOT = PROJECT_ROOT / "features"


# ---------------------------------------------------------------------------
# Errors and models
# ---------------------------------------------------------------------------

class PathsError(RuntimeError):
    """A Uriel filesystem path could not be resolved or prepared safely."""


@dataclass(frozen=True, slots=True)
class UrielPaths:
    """
    Canonical filesystem layout for one Uriel installation.

    Uriel-managed runtime storage is contained beneath STORAGE_ROOT.
    Feature definitions remain in the repository's features directory.
    The Caelestia runtime configuration remains externally managed.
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


# ---------------------------------------------------------------------------
# Path resolution
# ---------------------------------------------------------------------------

def resolve_paths(
    config: UrielConfig,
    *,
    config_path: str | Path = DEFAULT_CONFIG_PATH,
) -> UrielPaths:
    """
    Resolve Uriel storage beneath tests/ and features beneath the project root.

    Input:
        config: Validated UrielConfig.
        config_path: TOML configuration file location.

    Output:
        Immutable UrielPaths containing absolute canonical paths.

    Failures:
        Raises PathsError if project storage or feature roots are unsafe.

    Side effects:
        None. Does not create directories or modify files.
    """
    try:
        project_root = PROJECT_ROOT.resolve(strict=True)

        storage_candidate = project_root / "tests"

        if storage_candidate.is_symlink():
            raise PathsError(
                f"Uriel storage root must not be a symlink: {storage_candidate}"
            )

        storage_root = storage_candidate.resolve(strict=False)

        try:
            storage_root.relative_to(project_root)
        except ValueError as exc:
            raise PathsError(
                f"Uriel storage root escapes the project: {storage_root}"
            ) from exc

        if storage_root.exists() and not storage_root.is_dir():
            raise PathsError(
                f"Uriel storage root is not a directory: {storage_root}"
            )

        feature_candidate = project_root / "features"

        if feature_candidate.is_symlink():
            raise PathsError(
                f"Feature root must not be a symlink: {feature_candidate}"
            )

        feature_root = feature_candidate.resolve(strict=False)

        try:
            feature_root.relative_to(project_root)
        except ValueError as exc:
            raise PathsError(
                f"Feature root escapes the project: {feature_root}"
            ) from exc

        if feature_root.exists() and not feature_root.is_dir():
            raise PathsError(
                f"Feature root is not a directory: {feature_root}"
            )

        resolved_config = (
            Path(config_path)
            .expanduser()
            .resolve(strict=False)
        )

        state_root = storage_root / "state"
        targets = state_root / "targets"

        return UrielPaths(
            config_file=resolved_config,
            config_dir=resolved_config.parent,
            upstream=storage_root / "upstream" / "caelestia",
            workspaces=storage_root / "workspaces",
            features=feature_root,
            builds=storage_root / "builds",
            state_root=state_root,
            targets=targets,
            upstream_manifest=state_root / "upstream.json",
            shell_config=(
                Path(config.runtime.shell_config)
                .expanduser()
                .resolve(strict=False)
            ),
            default_workspace=config.workspace.default,
        )

    except PathsError:
        raise

    except (OSError, RuntimeError, ValueError) as exc:
        raise PathsError(
            f"Could not resolve Uriel paths: {exc}"
        ) from exc


# ---------------------------------------------------------------------------
# Workspace validation
# ---------------------------------------------------------------------------

def validate_workspace_name(name: str) -> str:
    """
    Validate a workspace identifier before using it in filesystem paths.

    Input:
        name: Workspace identifier.

    Output:
        Validated workspace identifier.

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

    Build output is stored separately from mutable workspace source.

    Input:
        name: Workspace identifier, or None for the configured default.
        paths: Resolved UrielPaths instance.

    Output:
        Mapping containing name, root, upstream, upstream_manifest,
        workspace, state, plugins_state, and build_dir.

    Failures:
        Raises PathsError for invalid names, symlinks, non-directories,
        or paths escaping their designated storage roots.

    Side effects:
        None. Does not create directories.
    """
    workspace_name = validate_workspace_name(
        name if name is not None else paths.default_workspace
    )

    candidates = {
        "root": paths.workspaces / workspace_name,
        "state": paths.targets / workspace_name,
        "build_dir": paths.builds / workspace_name,
    }

    allowed_roots = {
        "root": paths.workspaces,
        "state": paths.targets,
        "build_dir": paths.builds,
    }

    resolved: dict[str, Path] = {}

    for label, candidate in candidates.items():
        if candidate.is_symlink():
            raise PathsError(
                f"Workspace {label} path must not be a symlink: {candidate}"
            )

        if candidate.exists() and not candidate.is_dir():
            raise PathsError(
                f"Workspace {label} path is not a directory: {candidate}"
            )

        try:
            canonical = candidate.resolve(strict=False)
            canonical.relative_to(allowed_roots[label])
        except (OSError, RuntimeError, ValueError) as exc:
            raise PathsError(
                f"Workspace {label} path escapes its configured root: "
                f"{candidate}"
            ) from exc

        resolved[label] = canonical

    root = resolved["root"]
    state = resolved["state"]
    workspace = root / "caelestia"

    if workspace.is_symlink():
        raise PathsError(
            f"Workspace source path must not be a symlink: {workspace}"
        )

    if workspace.exists() and not workspace.is_dir():
        raise PathsError(
            f"Workspace source path is not a directory: {workspace}"
        )

    try:
        workspace = workspace.resolve(strict=False)
        workspace.relative_to(root)
    except (OSError, RuntimeError, ValueError) as exc:
        raise PathsError(
            f"Workspace source path escapes its workspace root: {workspace}"
        ) from exc

    return {
        "name": Path(workspace_name),
        "root": root,
        "upstream": paths.upstream,
        "upstream_manifest": paths.upstream_manifest,
        "workspace": workspace,
        "state": state,
        "plugins_state": state / "plugins.json",
        "build_dir": resolved["build_dir"],
    }


# ---------------------------------------------------------------------------
# Storage preparation
# ---------------------------------------------------------------------------

def create_storage_directories(paths: UrielPaths) -> None:
    """
    Create Uriel-managed runtime storage directories beneath tests/.

    Input:
        paths: Resolved UrielPaths instance.

    Output:
        None.

    Failures:
        Raises PathsError if a storage path is a symlink, non-directory,
        or cannot be created.

    Side effects:
        Creates runtime storage directories.
        Does not create feature directories, upstream checkout,
        or modify runtime configuration.
    """
    directories = (
        STORAGE_ROOT,
        paths.upstream.parent,
        paths.workspaces,
        paths.builds,
        paths.state_root,
        paths.targets,
    )

    for directory in directories:
        if directory.is_symlink():
            raise PathsError(
                f"Storage directory must not be a symlink: {directory}"
            )

        try:
            if directory.exists() and not directory.is_dir():
                raise PathsError(
                    f"Storage path exists but is not a directory: {directory}"
                )

            directory.mkdir(
                parents=True,
                exist_ok=True,
            )

        except OSError as exc:
            raise PathsError(
                f"Could not create storage directory {directory}: {exc}"
            ) from exc
