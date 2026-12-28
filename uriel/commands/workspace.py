

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys

from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

from uriel.core.config import ConfigError, load_config
from uriel.core.integration import IntegrationContext, IntegrationError
from uriel.core.paths import (
    PathsError,
    UrielPaths,
    resolve_paths,
    validate_workspace_name,
    workspace_paths,
)
from uriel.core.plugins import (
    PluginError,
    list_plugins,
    remove_plugin,
)


class WorkspaceCommandError(RuntimeError):
    """A workspace management command could not be completed."""


@dataclass(frozen=True, slots=True)
class WorkspaceInfo:
    """Resolved paths and basic status for one managed workspace."""

    name: str
    root: Path
    workspace: Path
    state: Path
    build_dir: Path
    is_default: bool
    exists: bool


@dataclass(frozen=True, slots=True)
class WorkspaceContext:
    """Configuration and canonical paths shared by workspace operations."""

    resolved: UrielPaths
    feature_root: Path


def _load_workspace_context() -> WorkspaceContext:
    """
    Load Uriel configuration and resolve its managed storage paths.

    Input:
        None. Uses the configured default Uriel config file.

    Output:
        WorkspaceContext with canonical storage paths and feature root.

    Failures:
        Propagates ConfigError and PathsError with their original context.

    Side effects:
        Reads the Uriel configuration. Creates no directories.
    """
    config = load_config()
    resolved = resolve_paths(config)

    return WorkspaceContext(
        resolved=resolved,
        feature_root=resolved.features,
    )


def _workspace_info(
    name: str,
    resolved: UrielPaths,
) -> WorkspaceInfo:
    """
    Resolve one workspace and describe whether its source directory exists.

    Input:
        name: Workspace identifier.
        resolved: Canonical Uriel storage paths.

    Output:
        WorkspaceInfo for the requested workspace.

    Failures:
        Raises PathsError for invalid names or unsafe managed paths.

    Side effects:
        None.
    """
    workspace_name = validate_workspace_name(name)
    paths = workspace_paths(workspace_name, paths=resolved)

    return WorkspaceInfo(
        name=workspace_name,
        root=paths["root"],
        workspace=paths["workspace"],
        state=paths["state"],
        build_dir=paths["build_dir"],
        is_default=workspace_name == resolved.default_workspace,
        exists=paths["workspace"].is_dir(),
    )


def _discover_workspaces(
    resolved: UrielPaths,
) -> list[WorkspaceInfo]:
    """
    Discover workspace directories under the configured workspace root.

    Input:
        resolved: Canonical Uriel storage paths.

    Output:
        WorkspaceInfo records sorted by workspace name.

    Failures:
        Raises WorkspaceCommandError if the workspace root cannot be read.
        Raises PathsError if a discovered workspace has unsafe managed paths.

    Side effects:
        Reads the workspace directory.
    """
    if not resolved.workspaces.exists():
        return []

    if resolved.workspaces.is_symlink():
        raise WorkspaceCommandError(
            f"Workspace storage root is a symbolic link: {resolved.workspaces}"
        )

    try:
        entries = sorted(resolved.workspaces.iterdir())
    except OSError as exc:
        raise WorkspaceCommandError(
            f"Could not inspect workspace storage: {exc}"
        ) from exc

    workspaces: list[WorkspaceInfo] = []

    for entry in entries:
        if entry.is_symlink() or not entry.is_dir():
            continue

        workspaces.append(
            _workspace_info(entry.name, resolved)
        )

    return workspaces


def _print_workspace_table(
    workspaces: Sequence[WorkspaceInfo],
) -> None:
    """
    Print a compact table of discovered workspaces.

    Input:
        workspaces: WorkspaceInfo records.

    Output:
        None.

    Failures:
        Propagates terminal output errors.

    Side effects:
        Writes to stdout.
    """
    if not workspaces:
        print("No workspaces found.")
        return

    print(
        f"{'NAME':<22} {'STATUS':<12} {'DEFAULT':<9} "
        f"{'SOURCE'}"
    )
    print("-" * 78)

    for workspace in workspaces:
        status = "ready" if workspace.exists else "incomplete"
        default = "yes" if workspace.is_default else "no"

        print(
            f"{workspace.name:<22} "
            f"{status:<12} "
            f"{default:<9} "
            f"{workspace.workspace}"
        )


def _print_workspace_details(
    workspace: WorkspaceInfo,
    *,
    feature_root: Path,
) -> None:
    """
    Print paths and plugin metadata for one workspace.

    Input:
        workspace: Resolved workspace information.
        feature_root: Configured shared feature directory.

    Output:
        None.

    Failures:
        Raises PluginError if workspace plugin metadata is malformed.

    Side effects:
        Reads plugin metadata and writes to stdout.
    """
    print(f"Workspace: {workspace.name}")
    print(f"Default:   {'yes' if workspace.is_default else 'no'}")
    print(f"Status:    {'ready' if workspace.exists else 'incomplete'}")
    print()
    print(f"Root:      {workspace.root}")
    print(f"Source:    {workspace.workspace}")
    print(f"State:     {workspace.state}")
    print(f"Build:     {workspace.build_dir}")

    if not workspace.exists:
        return

    paths = {
        "name": Path(workspace.name),
        "root": workspace.root,
        "workspace": workspace.workspace,
        "state": workspace.state,
        "plugins_state": workspace.state / "plugins.json",
        "build_dir": workspace.build_dir,
    }

    plugins = list_plugins(
        paths,
        feature_root=feature_root,
    )

    installed = [plugin for plugin in plugins if plugin.installed]

    print()
    print(f"Installed plugins: {len(installed)}")

    if not installed:
        print("  None")
        return

    for plugin in installed:
        status = "enabled" if plugin.enabled else "disabled"
        print(f"  {plugin.id:<20} {status}")


def _replace_default_workspace(
    name: str,
    config_path: Path,
) -> None:
    """
    Update only [workspace].default while preserving unrelated TOML content.

    Input:
        name: Validated workspace identifier.
        config_path: Existing Uriel TOML configuration file.

    Output:
        None.

    Failures:
        Raises WorkspaceCommandError if the expected table or key is missing.
        Raises ConfigError if the resulting configuration is invalid.
        Restores the original text if validation after writing fails.

    Side effects:
        Writes the Uriel configuration file.
    """
    try:
        original_text = config_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise WorkspaceCommandError(
            f"Could not read Uriel configuration {config_path}: {exc}"
        ) from exc

    section_pattern = re.compile(
        r"(?ms)(^\[workspace\][ \t]*\r?\n)(.*?)(?=^\[|\Z)"
    )
    section_match = section_pattern.search(original_text)

    if section_match is None:
        raise WorkspaceCommandError(
            "Configuration is missing the [workspace] table."
        )

    section_body = section_match.group(2)

    default_pattern = re.compile(
        r"(?m)^([ \t]*default[ \t]*=[ \t]*)[^\r\n]*"
    )

    updated_body, replacements = default_pattern.subn(
        lambda match: match.group(1) + json.dumps(name),
        section_body,
        count=1,
    )

    if replacements != 1:
        raise WorkspaceCommandError(
            "Configuration is missing [workspace].default."
        )

    updated_text = (
        original_text[:section_match.start(2)]
        + updated_body
        + original_text[section_match.end(2):]
    )

    try:
        config_path.write_text(updated_text, encoding="utf-8")
        load_config(config_path)
    except (OSError, ConfigError) as exc:
        try:
            config_path.write_text(original_text, encoding="utf-8")
        except OSError as restore_error:
            raise WorkspaceCommandError(
                "Configuration update failed and the original file "
                f"could not be restored: {restore_error}"
            ) from exc

        raise WorkspaceCommandError(
            f"Could not update the default workspace: {exc}"
        ) from exc


def list_workspaces() -> int:
    """
    List all discovered workspaces.

    Input:
        None.

    Output:
        Exit code 0.

    Failures:
        Propagates configuration and path errors.

    Side effects:
        Reads configuration and workspace directory entries.
        Writes the workspace table to stdout.
    """
    context = _load_workspace_context()
    workspaces = _discover_workspaces(context.resolved)

    _print_workspace_table(workspaces)
    return 0


def show_workspace(name: str) -> int:
    """
    Show paths and installed plugin metadata for one workspace.

    Input:
        name: Workspace identifier.

    Output:
        Exit code 0.

    Failures:
        Raises PathsError for invalid paths.
        Raises PluginError for malformed plugin metadata.

    Side effects:
        Reads workspace paths and plugin metadata.
        Writes details to stdout.
    """
    context = _load_workspace_context()
    workspace = _workspace_info(name, context.resolved)

    _print_workspace_details(
        workspace,
        feature_root=context.feature_root,
    )

    return 0


def set_default_workspace(name: str) -> int:
    """
    Set the configured default to an existing workspace.

    Input:
        name: Existing workspace identifier.

    Output:
        Exit code 0.

    Failures:
        Raises WorkspaceCommandError if the workspace source is missing.
        Raises ConfigError or PathsError for invalid configuration.

    Side effects:
        Updates [workspace].default in the Uriel config file.
    """
    context = _load_workspace_context()
    workspace = _workspace_info(name, context.resolved)

    if not workspace.exists:
        raise WorkspaceCommandError(
            f"Cannot select a workspace that does not exist: {name}"
        )

    _replace_default_workspace(
        workspace.name,
        context.resolved.config_file,
    )

    print(f"Default workspace set to: {workspace.name}")
    return 0


def _ledger_feature_ids(
    workspace: Path,
    state: Path,
) -> list[str]:
    """
    Read feature ownership IDs from one workspace's integration ledger.

    Input:
        workspace: Existing Caelestia source workspace.
        state: Per-workspace Uriel state directory.

    Output:
        Sorted feature IDs recorded in that workspace's ledger.

    Failures:
        Raises IntegrationError if the workspace or ledger is invalid.

    Side effects:
        Reads and recovers the workspace ledger.
        The integration lock may create the state directory and lock file.
    """
    context = IntegrationContext(
        workspace,
        "workspace-cleanup",
        state_home=state,
    )

    return context.list_installed_features()



def _remove_workspace_features(
    paths: dict[str, Path],
    *,
    feature_root: Path,
) -> None:
    """
    Remove every ledger-owned or metadata-installed feature.

    Input:
        paths: Canonical paths for one workspace.
        feature_root: Configured shared feature directory.

    Output:
        None.

    Failures:
        Raises WorkspaceCommandError if a feature cannot be removed or
        ledger contributions remain after cleanup.

    Side effects:
        Calls remove_plugin() for each relevant feature. Updates the
        workspace ledger and plugins.json through existing core logic.
    """
    workspace = paths["workspace"]
    state = paths["state"]

    ledger_ids = set(_ledger_feature_ids(workspace, state))

    plugin_records = list_plugins(
        paths,
        feature_root=feature_root,
    )
    metadata_ids = {
        plugin.id
        for plugin in plugin_records
        if plugin.installed
    }

    feature_ids = sorted(ledger_ids | metadata_ids)

    if not feature_ids:
        print("  No installed feature integrations.")
        return

    print(f"  Removing {len(feature_ids)} feature record(s)...")

    for feature_id in feature_ids:
        try:
            remove_plugin(
                feature_id,
                paths,
                feature_root=feature_root,
            )
        except Exception as exc:
            raise WorkspaceCommandError(
                f"Could not remove feature {feature_id!r}: {exc}"
            ) from exc

        print(f"    Removed: {feature_id}")

    remaining_ids = _ledger_feature_ids(workspace, state)

    if remaining_ids:
        remaining = ", ".join(remaining_ids)
        raise WorkspaceCommandError(
            "Feature cleanup finished but the workspace ledger still "
            f"contains: {remaining}"
        )

def remove_workspace(
    name: str,
    *,
    yes: bool = False,
) -> int:
    """
    Remove one workspace and its workspace-specific integration state.

    Input:
        name: Workspace identifier.
        yes: Skip the interactive confirmation prompt.

    Output:
        Exit code 0 on successful removal or when nothing exists.

    Failures:
        Refuses to remove the configured default workspace.
        Raises WorkspaceCommandError if feature cleanup or filesystem
        removal fails. A failed feature cleanup leaves the workspace
        source and state directories in place.

    Side effects:
        Calls remove_plugin() for ledger-owned and installed features.
        Deletes the workspace root and its per-workspace state directory.
        Preserves the external build cache, pristine upstream, shared
        feature directory, and shared ccache.
    """
    context = _load_workspace_context()
    workspace = _workspace_info(name, context.resolved)

    if workspace.is_default:
        raise WorkspaceCommandError(
            "Cannot remove the configured default workspace. "
            "Set another workspace as default first."
        )

    if workspace.root.is_symlink() or workspace.state.is_symlink():
        raise WorkspaceCommandError(
            "Refusing to remove a workspace with a symlinked root or state path."
        )

    if workspace.workspace.is_symlink():
        raise WorkspaceCommandError(
            f"Refusing to remove a symlinked workspace source: {workspace.workspace}"
        )

    root_exists = workspace.root.is_dir()
    state_exists = workspace.state.is_dir()

    if not root_exists and not state_exists:
        print(f"Workspace does not exist: {workspace.name}")
        return 0

    if not yes:
        reply = input(
            f"Remove workspace '{workspace.name}' and its state? [y/N]: "
        ).strip().lower()

        if reply not in {"y", "yes"}:
            print("Aborted.")
            return 1

    if workspace.exists:
        paths = workspace_paths(
            workspace.name,
            paths=context.resolved,
        )

        print(f"Removing workspace: {workspace.name}")
        _remove_workspace_features(
            paths,
            feature_root=context.feature_root,
        )
    elif state_exists:
        print(
            "Workspace source is already missing. "
            "Removing its orphaned per-workspace state."
        )
    else:
        print("Workspace source is missing.")

    try:
        if root_exists:
            shutil.rmtree(workspace.root)

        if state_exists:
            shutil.rmtree(workspace.state)

    except OSError as exc:
        raise WorkspaceCommandError(
            f"Could not finish removing workspace {workspace.name!r}: {exc}"
        ) from exc

    print(f"Removed workspace: {workspace.name}")
    print(f"Preserved build cache: {workspace.build_dir}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    """
    Build the standalone workspace command parser.

    Input:
        None.

    Output:
        Configured ArgumentParser.

    Failures:
        Propagates argparse construction errors.

    Side effects:
        None.
    """
    parser = argparse.ArgumentParser(
        prog="uriel workspace",
        description="Discover and manage Uriel workspaces.",
    )
    subparsers = parser.add_subparsers(
        dest="workspace_command",
        required=True,
    )

    subparsers.add_parser(
        "list",
        aliases=["ls"],
        help="List managed workspaces",
    )

    show_parser = subparsers.add_parser(
        "show",
        help="Show workspace paths and installed features",
    )
    show_parser.add_argument("name")

    set_parser = subparsers.add_parser(
        "set",
        help="Set the default workspace",
    )
    set_parser.add_argument("name")

    remove_parser = subparsers.add_parser(
        "remove",
        aliases=["rm"],
        help="Remove a workspace and its workspace-specific state",
    )
    remove_parser.add_argument("name")
    remove_parser.add_argument(
        "-y",
        "--yes",
        action="store_true",
        help="Skip confirmation",
    )

    return parser


def run(argv: Sequence[str] | None = None) -> int:
    """
    Parse and execute one workspace subcommand.

    Input:
        argv: Argument sequence, or None to use process arguments.

    Output:
        Command exit code.

    Failures:
        Propagates WorkspaceCommandError and core errors to the caller.

    Side effects:
        Depends on the selected workspace operation.
    """
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.workspace_command in {"list", "ls"}:
        return list_workspaces()

    if args.workspace_command == "show":
        return show_workspace(args.name)

    if args.workspace_command == "set":
        return set_default_workspace(args.name)

    if args.workspace_command in {"remove", "rm"}:
        return remove_workspace(
            args.name,
            yes=args.yes,
        )

    parser.error(f"Unknown workspace command: {args.workspace_command}")
    return 2


def main(argv: Sequence[str] | None = None) -> int:
    """
    Run the standalone workspace command with user-facing error reporting.

    Input:
        argv: Argument sequence, or None to use process arguments.

    Output:
        Command exit code.

    Failures:
        Expected command and core errors are printed and return exit code 1.

    Side effects:
        Executes the selected workspace operation.
    """
    try:
        return run(argv)
    except (
        WorkspaceCommandError,
        ConfigError,
        PathsError,
        PluginError,
        IntegrationError,
    ) as exc:
        print(f"Workspace error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
