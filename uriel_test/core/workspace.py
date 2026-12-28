

from __future__ import annotations

import shutil
import tempfile
import uuid

from pathlib import Path
from typing import Callable

from .config import UrielConfig
from .upstream import verify_existing_source


WorkspacePaths = dict[str, Path]
ReplayCallback = Callable[[WorkspacePaths], None]


class WorkspaceError(RuntimeError):
    """Workspace preparation or migration could not be completed safely."""


def _required_path(paths: WorkspacePaths, key: str) -> Path:
    """
    Retrieve a required path without resolving away symlink information.

    Input:
        paths: Canonical workspace path mapping.
        key: Required path key.

    Output:
        Expanded absolute Path.

    Failure:
        Raises WorkspaceError if the key or path is invalid.

    Side effects:
        None.
    """
    try:
        candidate = paths[key]
        return Path(candidate).expanduser().absolute()
    except (KeyError, OSError, RuntimeError, TypeError, ValueError) as exc:
        raise WorkspaceError(
            f"Invalid or missing workspace path {key!r}: {exc}"
        ) from exc


def _validate_directory_target(path: Path, *, label: str) -> None:
    """
    Validate a directory target without following its final symlink.

    Input:
        path: Directory target.
        label: Human-readable description.

    Failure:
        Raises WorkspaceError if the target is a symlink or a non-directory.

    Side effects:
        None.
    """
    if path.is_symlink():
        raise WorkspaceError(
            f"{label} must not be a symbolic link: {path}"
        )

    if path.exists() and not path.is_dir():
        raise WorkspaceError(
            f"{label} exists but is not a directory: {path}"
        )


def _validate_distinct_paths(
    workspace: Path,
    state: Path,
    upstream: Path,
) -> None:
    """
    Ensure workspace, state, and pristine upstream do not overlap.

    Input:
        workspace: Mutable workspace directory.
        state: Per-workspace Uriel state directory.
        upstream: Pristine upstream checkout.

    Failure:
        Raises WorkspaceError if any paths contain one another.

    Side effects:
        None.
    """
    locations = {
        "workspace": workspace,
        "state": state,
        "upstream": upstream,
    }

    for first_name, first_path in locations.items():
        for second_name, second_path in locations.items():
            if first_name >= second_name:
                continue

            if (
                first_path == second_path
                or first_path in second_path.parents
                or second_path in first_path.parents
            ):
                raise WorkspaceError(
                    f"{first_name} and {second_name} paths must not overlap: "
                    f"{first_path} and {second_path}"
                )


def _create_staging_directory(parent: Path, prefix: str) -> Path:
    """
    Create a unique staging directory beside its eventual destination.

    Input:
        parent: Destination parent directory.
        prefix: Temporary directory name prefix.

    Output:
        Existing empty staging directory.

    Failure:
        Propagates filesystem errors if creation fails.

    Side effects:
        Creates parent directories and a temporary directory.
    """
    parent.mkdir(parents=True, exist_ok=True)

    return Path(
        tempfile.mkdtemp(
            prefix=prefix,
            dir=parent,
        )
    )


def _remove_path(path: Path) -> None:
    """
    Remove a file, directory, or symlink without following symlinks.

    Input:
        path: Filesystem path to remove.

    Failure:
        Propagates filesystem errors.

    Side effects:
        Deletes the supplied path if it exists.
    """
    if path.is_symlink() or path.is_file():
        path.unlink(missing_ok=True)
        return

    if path.is_dir():
        shutil.rmtree(path)


def _copy_plugin_metadata(
    source_file: Path,
    destination_file: Path,
) -> None:
    """
    Preserve plugin metadata without carrying over the old integration ledger.

    Input:
        source_file: Existing workspace plugins.json path.
        destination_file: Staged workspace plugins.json path.

    Failure:
        Raises WorkspaceError if the source is a symlink or non-file.
        Propagates filesystem errors while copying.

    Side effects:
        Copies plugins.json when it exists.
    """
    if source_file.is_symlink():
        raise WorkspaceError(
            f"Plugin metadata must not be a symbolic link: {source_file}"
        )

    if not source_file.exists():
        return

    if not source_file.is_file():
        raise WorkspaceError(
            f"Plugin metadata is not a regular file: {source_file}"
        )

    shutil.copy2(source_file, destination_file)


def _make_staging_paths(
    paths: WorkspacePaths,
    workspace_staging: Path,
    state_staging: Path,
) -> WorkspacePaths:
    """
    Create a path mapping targeting the staged workspace and state.

    Input:
        paths: Original canonical workspace paths.
        workspace_staging: New workspace directory.
        state_staging: New state directory.

    Output:
        Independent mapping with staged workspace, state, and metadata paths.

    Side effects:
        None.
    """
    staging_paths = dict(paths)

    staging_paths["workspace"] = workspace_staging
    staging_paths["state"] = state_staging
    staging_paths["plugins_state"] = state_staging / "plugins.json"

    return staging_paths


def prepare_workspace(
    paths: WorkspacePaths,
    *,
    config: UrielConfig,
) -> bool:
    """
    Create a mutable workspace from verified pristine upstream.

    Input:
        paths: Canonical workspace path mapping.
        config: Loaded and validated Uriel configuration.

    Output:
        True if a new workspace was created.
        False if an existing workspace was preserved untouched.

    Failure:
        Propagates upstream verification failures.
        Raises WorkspaceError for invalid or overlapping paths.
        Propagates filesystem errors with their original context.

    Side effects:
        Copies pristine upstream into a staging directory and renames it
        into place. Never modifies an existing workspace.
    """
    upstream = _required_path(paths, "upstream")
    workspace = _required_path(paths, "workspace")
    root = _required_path(paths, "root")
    state = _required_path(paths, "state")
    manifest_file = _required_path(paths, "upstream_manifest")

    _validate_directory_target(workspace, label="Workspace")
    _validate_directory_target(state, label="Workspace state")

    _validate_distinct_paths(
        workspace,
        state,
        upstream,
    )

    verify_existing_source(
        upstream,
        manifest_file,
        config=config,
    )

    if workspace.is_dir():
        return False

    root.mkdir(parents=True, exist_ok=True)

    staging = _create_staging_directory(
        workspace.parent,
        ".uriel-workspace-",
    )

    try:
        shutil.copytree(
            upstream,
            staging,
            symlinks=True,
            dirs_exist_ok=True,
        )

        staging.rename(workspace)

    except BaseException:
        _remove_path(staging)
        raise

    return True


def rebuild_workspace(
    paths: WorkspacePaths,
    replay_fn: ReplayCallback,
    *,
    config: UrielConfig,
) -> None:
    """
    Rebuild a workspace and replay enabled features against staged paths.

    Input:
        paths: Canonical workspace path mapping.
        replay_fn: Callback receiving a staging paths dictionary. It must
                   install and verify enabled features using only those paths.
        config: Loaded and validated Uriel configuration.

    Failure:
        Propagates upstream verification and feature replay failures.
        Raises WorkspaceError for invalid paths or failed rollback.
        Restores previous workspace and state when the replacement fails.

    Side effects:
        Creates staging workspace and state directories, invokes replay_fn,
        then replaces the live workspace and state directories.
    """
    upstream = _required_path(paths, "upstream")
    workspace = _required_path(paths, "workspace")
    state = _required_path(paths, "state")
    root = _required_path(paths, "root")
    manifest_file = _required_path(paths, "upstream_manifest")
    plugins_state = _required_path(paths, "plugins_state")

    _validate_directory_target(workspace, label="Workspace")
    _validate_directory_target(state, label="Workspace state")

    _validate_distinct_paths(
        workspace,
        state,
        upstream,
    )

    verify_existing_source(
        upstream,
        manifest_file,
        config=config,
    )

    root.mkdir(parents=True, exist_ok=True)
    workspace.parent.mkdir(parents=True, exist_ok=True)
    state.parent.mkdir(parents=True, exist_ok=True)

    workspace_staging = _create_staging_directory(
        workspace.parent,
        ".uriel-workspace-stage-",
    )
    state_staging = _create_staging_directory(
        state.parent,
        ".uriel-state-stage-",
    )

    backup_suffix = uuid.uuid4().hex

    workspace_backup = workspace.with_name(
        f".{workspace.name}.uriel-backup-{backup_suffix}"
    )
    state_backup = state.with_name(
        f".{state.name}.uriel-backup-{backup_suffix}"
    )

    workspace_backed_up = False
    state_backed_up = False
    workspace_installed = False
    state_installed = False
    committed = False

    try:
        shutil.copytree(
            upstream,
            workspace_staging,
            symlinks=True,
            dirs_exist_ok=True,
        )

        staging_paths = _make_staging_paths(
            paths,
            workspace_staging,
            state_staging,
        )

        _copy_plugin_metadata(
            plugins_state,
            staging_paths["plugins_state"],
        )

        replay_fn(staging_paths)

        if (
            workspace_staging.is_symlink()
            or not workspace_staging.is_dir()
        ):
            raise WorkspaceError(
                "Feature replay removed or replaced the staging workspace."
            )

        if state_staging.is_symlink() or not state_staging.is_dir():
            raise WorkspaceError(
                "Feature replay removed or replaced the staging state."
            )

        # Move the previous directories aside before installing either new one.
        if workspace.exists():
            workspace.rename(workspace_backup)
            workspace_backed_up = True

        if state.exists():
            state.rename(state_backup)
            state_backed_up = True

        workspace_staging.rename(workspace)
        workspace_installed = True

        state_staging.rename(state)
        state_installed = True

        committed = True

    except BaseException as original_error:
        rollback_errors: list[str] = []

        if state_installed:
            try:
                _remove_path(state)
            except OSError as exc:
                rollback_errors.append(
                    f"Could not remove replacement state: {exc}"
                )

        if workspace_installed:
            try:
                _remove_path(workspace)
            except OSError as exc:
                rollback_errors.append(
                    f"Could not remove replacement workspace: {exc}"
                )

        if state_backed_up and state_backup.exists():
            try:
                state_backup.rename(state)
            except OSError as exc:
                rollback_errors.append(
                    f"Could not restore previous state from "
                    f"{state_backup}: {exc}"
                )

        if workspace_backed_up and workspace_backup.exists():
            try:
                workspace_backup.rename(workspace)
            except OSError as exc:
                rollback_errors.append(
                    f"Could not restore previous workspace from "
                    f"{workspace_backup}: {exc}"
                )

        if rollback_errors:
            details = "\n".join(
                f"  - {message}" for message in rollback_errors
            )
            raise WorkspaceError(
                "Workspace rebuild failed and rollback was incomplete.\n"
                f"Original failure: {original_error}\n"
                f"Rollback failures:\n{details}"
            ) from original_error

        raise

    finally:
        _remove_path(workspace_staging)
        _remove_path(state_staging)

    if committed:
        cleanup_errors: list[str] = []

        for backup in (workspace_backup, state_backup):
            try:
                _remove_path(backup)
            except OSError as exc:
                cleanup_errors.append(f"{backup}: {exc}")

        if cleanup_errors:
            details = "\n".join(
                f"  - {message}" for message in cleanup_errors
            )
            raise WorkspaceError(
                "Workspace rebuild succeeded, but old backup cleanup failed:\n"
                f"{details}"
            )
