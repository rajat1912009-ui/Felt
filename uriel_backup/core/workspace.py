from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path
from typing import Callable

from .upstream import verify_existing_source


class WorkspaceError(RuntimeError):
    """Workspace preparation or migration could not be completed safely."""


def arena_paths(
    arena: Path,
    *,
    upstream_dir: Path | None = None,
) -> dict[str, Path]:
    """Return all resolved paths belonging to one isolated installation arena."""
    root = arena.expanduser().resolve()
    upstream = (
        upstream_dir.expanduser().resolve()
        if upstream_dir is not None
        else root / "upstream"
    )
    state = root / "state"

    return {
        "root": root,
        "upstream": upstream,
        "workspace": root / "workspace",
        "state": state,
        "upstream_manifest": state / "upstream.json",
        "plugins_state": state / "plugins.json",
    }


def prepare_workspace(paths: dict[str, Path]) -> bool:
    """
    Create the mutable workspace from verified pristine upstream.

    Returns True if a new workspace was created, False if an existing
    workspace was preserved untouched.
    """
    upstream = paths["upstream"]
    workspace = paths["workspace"]
    manifest_file = paths["upstream_manifest"]

    # Always verify pristine upstream before copying.
    verify_existing_source(upstream, manifest_file)

    if workspace.exists():
        if not workspace.is_dir():
            raise WorkspaceError(
                f"Workspace path exists but is not a directory: {workspace}"
            )
        return False

    staging = Path(
        tempfile.mkdtemp(prefix=".uriel-workspace-", dir=paths["root"])
    )
    # copytree requires destination not to exist (or dirs_exist_ok=True)
    shutil.rmtree(staging)

    try:
        shutil.copytree(upstream, staging, symlinks=True)
        staging.rename(workspace)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise

    return True


def rebuild_workspace(
    paths: dict[str, Path],
    replay_fn: Callable[[Path], None],
) -> None:
    """
    Safe upstream migration:
      1. Verify pristine upstream.
      2. Copy upstream into a fresh staging workspace.
      3. Run `replay_fn(staging_workspace)` to reinstall & verify enabled plugins.
      4. Atomically swap the new workspace into place, keeping the previous
         workspace safe until the swap completes.
    """
    upstream = paths["upstream"]
    workspace = paths["workspace"]
    manifest_file = paths["upstream_manifest"]

    verify_existing_source(upstream, manifest_file)

    staging = paths["root"] / f".uriel-workspace-rebuild-{os.getpid()}"
    backup = paths["root"] / f".uriel-workspace-prev-{os.getpid()}"

    if staging.exists():
        shutil.rmtree(staging)

    try:
        shutil.copytree(upstream, staging, symlinks=True)
        replay_fn(staging)

        if workspace.exists():
            workspace.rename(backup)
        try:
            staging.rename(workspace)
        except BaseException:
            if backup.exists() and not workspace.exists():
                backup.rename(workspace)
            raise

        shutil.rmtree(backup, ignore_errors=True)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
