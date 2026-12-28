


from __future__ import annotations

import argparse
import json
import shutil
import sys

from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

from uriel.core.builder import BuildError, build_workspace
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
    PluginInfo,
    install_plugin,
    list_plugins,
    remove_plugin,
    verify_plugin,
)
from uriel.core.upstream import UpstreamError, update_upstream
from uriel.core.workspace import WorkspaceError, rebuild_workspace


DEFAULT_BUILD_TYPE = "Release"


class WorkspaceCommandError(RuntimeError):
    """A workspace management command could not be completed."""


@dataclass(frozen=True, slots=True)
class WorkspaceInfo:
    """Resolved paths and independent storage status for one workspace."""

    name: str
    root: Path
    workspace: Path
    state: Path
    build_dir: Path
    is_default: bool
    root_exists: bool
    source_exists: bool
    state_exists: bool
    build_exists: bool


@dataclass(frozen=True, slots=True)
class WorkspaceContext:
    """Configuration and canonical paths shared by workspace operations."""

    resolved: UrielPaths
    feature_root: Path


def _load_workspace_context() -> WorkspaceContext:
    """
    Load Uriel configuration and resolve managed storage paths.

    Input:
        None. Uses the configured default Uriel config file.

    Output:
        WorkspaceContext containing canonical paths and feature root.

    Failures:
        Propagates ConfigError and PathsError.

    Side effects:
        Reads configuration. Creates no directories.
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
    Resolve one workspace and inspect its independent storage locations.

    Input:
        name: Workspace identifier.
        resolved: Canonical Uriel storage paths.

    Output:
        WorkspaceInfo describing source, state and build availability.

    Failures:
        Raises PathsError for invalid names or unsafe managed paths.

    Side effects:
        Reads filesystem metadata only.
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
        root_exists=paths["root"].is_dir(),
        source_exists=paths["workspace"].is_dir(),
        state_exists=paths["state"].is_dir(),
        build_exists=paths["build_dir"].is_dir(),
    )


def _discover_workspace_names(resolved: UrielPaths) -> set[str]:
    """
    Discover workspace names from source roots and per-workspace state.

    Input:
        resolved: Canonical Uriel storage paths.

    Output:
        Set of workspace identifiers found in either storage location.

    Failures:
        Raises WorkspaceCommandError for unreadable storage roots or
        symbolic-link entries.
        Raises PathsError for unsafe workspace names.

    Side effects:
        Reads directory entries. Does not create directories.
    """
    discovered: set[str] = set()

    for storage_root in (resolved.workspaces, resolved.targets):
        if storage_root.is_symlink():
            raise WorkspaceCommandError(
                f"Workspace storage root is a symbolic link: {storage_root}"
            )

        if not storage_root.exists():
            continue

        if not storage_root.is_dir():
            raise WorkspaceCommandError(
                f"Workspace storage path is not a directory: {storage_root}"
            )

        try:
            entries = sorted(storage_root.iterdir())
        except OSError as exc:
            raise WorkspaceCommandError(
                f"Could not inspect workspace storage {storage_root}: {exc}"
            ) from exc

        for entry in entries:
            if entry.is_symlink():
                raise WorkspaceCommandError(
                    f"Workspace storage contains a symbolic link: {entry}"
                )

            if entry.is_dir():
                discovered.add(validate_workspace_name(entry.name))

    return discovered


def _discover_workspaces(
    resolved: UrielPaths,
) -> list[WorkspaceInfo]:
    """
    Discover workspaces from source and state storage.

    Input:
        resolved: Canonical Uriel storage paths.

    Output:
        WorkspaceInfo records sorted by workspace name.

    Failures:
        Propagates WorkspaceCommandError and PathsError.

    Side effects:
        Reads workspace and state directory entries.
    """
    return [
        _workspace_info(name, resolved)
        for name in sorted(_discover_workspace_names(resolved))
    ]


def _print_workspace_table(
    workspaces: Sequence[WorkspaceInfo],
) -> None:
    """
    Print discovered workspaces with independent storage statuses.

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
        f"{'NAME':<20} {'SOURCE':<10} {'STATE':<10} "
        f"{'BUILD':<10} {'DEFAULT'}"
    )
    print("-" * 70)

    for workspace in workspaces:
        source = "present" if workspace.source_exists else "absent"
        state = "present" if workspace.state_exists else "absent"
        build = "present" if workspace.build_exists else "absent"
        default = "yes" if workspace.is_default else "no"

        print(
            f"{workspace.name:<20} "
            f"{source:<10} "
            f"{state:<10} "
            f"{build:<10} "
            f"{default}"
        )


def _print_workspace_details(
    workspace: WorkspaceInfo,
    *,
    feature_root: Path,
    resolved: UrielPaths,
) -> None:
    """
    Print workspace storage status, paths and installed feature metadata.

    Input:
        workspace: Resolved workspace information.
        feature_root: Configured shared feature directory.
        resolved: Canonical Uriel storage paths.

    Output:
        None.

    Failures:
        Raises PluginError for malformed plugin metadata.

    Side effects:
        Reads plugin metadata and writes to stdout.
    """
    print(f"Workspace: {workspace.name}")
    print(f"Default:   {'yes' if workspace.is_default else 'no'}")
    print()
    print(
        f"Source:    {'present' if workspace.source_exists else 'absent'}"
    )
    print(
        f"State:     {'present' if workspace.state_exists else 'absent'}"
    )
    print(
        f"Build:     {'present' if workspace.build_exists else 'absent'}"
    )
    print()
    print(f"Root:      {workspace.root}")
    print(f"Source:    {workspace.workspace}")
    print(f"State:     {workspace.state}")
    print(f"Build:     {workspace.build_dir}")

    if not workspace.source_exists:
        return

    paths = workspace_paths(
        workspace.name,
        paths=resolved,
    )

    plugins = list_plugins(
        paths,
        feature_root=feature_root,
    )

    installed = [
        plugin
        for plugin in plugins
        if plugin.installed
    ]

    print()
    print(f"Installed features: {len(installed)}")

    if not installed:
        print("  None")
        return

    for plugin in installed:
        status = "enabled" if plugin.enabled else "disabled"
        build_marker = (
            " [rebuild required]"
            if plugin.requires_build
            else ""
        )

        print(f"  {plugin.id:<20} {status}{build_marker}")


def _replace_default_workspace(
    name: str,
    config_path: Path,
) -> None:
    """
    Update [workspace].default while preserving unrelated TOML content.

    Input:
        name: Validated workspace identifier.
        config_path: Existing Uriel TOML configuration file.

    Output:
        None.

    Failures:
        Raises WorkspaceCommandError if the expected table or key is missing,
        or if the updated configuration cannot be validated.
        Restores original text after a failed write or validation.

    Side effects:
        Writes the Uriel configuration file.
    """
    try:
        original_text = config_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise WorkspaceCommandError(
            f"Could not read Uriel configuration {config_path}: {exc}"
        ) from exc

    lines = original_text.splitlines(keepends=True)

    workspace_section_start: int | None = None
    workspace_section_end = len(lines)

    for line_index, line in enumerate(lines):
        stripped = line.strip()

        if stripped == "[workspace]":
            if workspace_section_start is not None:
                raise WorkspaceCommandError(
                    "Configuration contains duplicate [workspace] tables."
                )

            workspace_section_start = line_index
            continue

        if (
            workspace_section_start is not None
            and stripped.startswith("[")
            and stripped.endswith("]")
        ):
            workspace_section_end = line_index
            break

    if workspace_section_start is None:
        raise WorkspaceCommandError(
            "Configuration is missing the [workspace] table."
        )

    default_line_index: int | None = None

    for line_index in range(
        workspace_section_start + 1,
        workspace_section_end,
    ):
        stripped = lines[line_index].lstrip()

        if stripped.startswith("#"):
            continue

        if stripped.startswith("default") and "=" in stripped:
            key = stripped.split("=", maxsplit=1)[0].strip()

            if key == "default":
                if default_line_index is not None:
                    raise WorkspaceCommandError(
                        "Configuration contains duplicate workspace.default keys."
                    )

                default_line_index = line_index

    if default_line_index is None:
        raise WorkspaceCommandError(
            "Configuration is missing [workspace].default."
        )

    original_line = lines[default_line_index]
    newline = (
        "\r\n"
        if original_line.endswith("\r\n")
        else "\n"
        if original_line.endswith("\n")
        else ""
    )

    indentation = original_line[
        :len(original_line) - len(original_line.lstrip())
    ]

    lines[default_line_index] = (
        f"{indentation}default = {json.dumps(name)}{newline}"
    )

    updated_text = "".join(lines)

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
    List discovered workspaces, including state-only workspaces.

    Input:
        None.

    Output:
        Exit code 0.

    Failures:
        Propagates configuration, path and discovery errors.

    Side effects:
        Reads configuration and storage directories.
        Writes the workspace table to stdout.
    """
    context = _load_workspace_context()
    workspaces = _discover_workspaces(context.resolved)

    _print_workspace_table(workspaces)
    return 0


def show_workspace(name: str) -> int:
    """
    Show storage status and installed features for one workspace.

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
        resolved=context.resolved,
    )

    return 0


def set_default_workspace(name: str) -> int:
    """
    Set the configured default to a workspace with an existing source.

    Input:
        name: Workspace identifier.

    Output:
        Exit code 0.

    Failures:
        Raises WorkspaceCommandError if the source checkout is missing.
        Raises ConfigError or PathsError for invalid configuration or paths.

    Side effects:
        Updates [workspace].default in the Uriel config file.
    """
    context = _load_workspace_context()
    workspace = _workspace_info(name, context.resolved)

    if not workspace.source_exists:
        raise WorkspaceCommandError(
            f"Cannot select a workspace without a source checkout: {name}"
        )

    _replace_default_workspace(
        workspace.name,
        context.resolved.config_file,
    )

    print(f"Default workspace set to: {workspace.name}")
    return 0


def _confirm_workspace_removal(
    name: str,
    *,
    yes: bool,
) -> bool:
    """
    Confirm destructive workspace removal.

    Input:
        name: Workspace identifier.
        yes: Whether confirmation should be skipped.

    Output:
        True when removal is authorized.

    Failures:
        Raises WorkspaceCommandError when input is unavailable.

    Side effects:
        May read from stdin.
    """
    if yes:
        return True

    try:
        reply = input(
            f"Remove workspace '{name}' and its state? [y/N]: "
        ).strip().lower()
    except EOFError as exc:
        raise WorkspaceCommandError(
            "Cannot confirm workspace removal without interactive input. "
            "Use --yes to authorize it explicitly."
        ) from exc

    return reply in {"y", "yes"}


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
        Acquiring the integration lock may create the state directory.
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
        Raises WorkspaceCommandError if feature cleanup fails or ledger
        contributions remain afterward.

    Side effects:
        Removes feature integrations and updates plugin metadata.
    """
    workspace = paths["workspace"]
    state = paths["state"]

    ledger_ids = set(
        _ledger_feature_ids(workspace, state)
    )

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
        except PluginError as exc:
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
        yes: Skip interactive confirmation when True.

    Output:
        Exit code 0 on successful removal or when nothing exists.
        Exit code 1 when confirmation is declined.

    Failures:
        Refuses to remove the configured default workspace.
        Raises WorkspaceCommandError if cleanup or filesystem removal fails.

    Side effects:
        Removes workspace integrations and deletes its source root and state.
        Preserves external build caches, pristine upstream, shared features
        and shared ccache.
    """
    command_context = _load_workspace_context()
    workspace = _workspace_info(name, command_context.resolved)

    if workspace.is_default:
        raise WorkspaceCommandError(
            "Cannot remove the configured default workspace. "
            "Set another workspace as default first."
        )

    if not workspace.root.exists() and not workspace.state.exists():
        print(f"Workspace does not exist: {workspace.name}")
        return 0

    if not _confirm_workspace_removal(
        workspace.name,
        yes=yes,
    ):
        print("Aborted.")
        return 1

    if workspace.source_exists:
        paths = workspace_paths(
            workspace.name,
            paths=command_context.resolved,
        )

        print(f"Removing workspace: {workspace.name}")

        _remove_workspace_features(
            paths,
            feature_root=command_context.feature_root,
        )

    elif workspace.state_exists:
        print(
            "Workspace source is already missing. "
            "Removing its orphaned per-workspace state."
        )
    else:
        print("Workspace source is missing.")

    # Ledger cleanup can create state files, so inspect both targets again.
    if workspace.root.is_symlink() or workspace.state.is_symlink():
        raise WorkspaceCommandError(
            "Refusing to remove a workspace whose root or state "
            "became a symbolic link."
        )

    try:
        if workspace.root.exists():
            if not workspace.root.is_dir():
                raise WorkspaceCommandError(
                    f"Workspace root is not a directory: {workspace.root}"
                )

            shutil.rmtree(workspace.root)

        if workspace.state.exists():
            if not workspace.state.is_dir():
                raise WorkspaceCommandError(
                    f"Workspace state is not a directory: {workspace.state}"
                )

            shutil.rmtree(workspace.state)

    except OSError as exc:
        raise WorkspaceCommandError(
            f"Could not finish removing workspace "
            f"{workspace.name!r}: {exc}"
        ) from exc

    print(f"Removed workspace: {workspace.name}")
    print(f"Preserved build cache: {workspace.build_dir}")

    return 0


def _replay_enabled_features(
    staging_paths: dict[str, Path],
    *,
    feature_root: Path,
) -> list[PluginInfo]:
    """
    Reinstall and verify previously enabled features in a staged workspace.

    Input:
        staging_paths: Workspace and state paths supplied by rebuild_workspace.
        feature_root: Configured shared feature directory.

    Output:
        Installed feature records after replay.

    Failures:
        Propagates PluginError and integration failures.

    Side effects:
        Installs enabled features into the staged workspace and state.
    """
    previous_features = list_plugins(
        staging_paths,
        feature_root=feature_root,
    )

    enabled_features = [
        feature
        for feature in previous_features
        if feature.installed and feature.enabled
    ]

    if not enabled_features:
        print("No enabled features need replay.")
        return []

    print("\nReplaying enabled features:")

    for feature in enabled_features:
        install_plugin(
            feature.id,
            staging_paths,
            feature_root=feature_root,
        )

        verify_plugin(
            feature.id,
            staging_paths,
            feature_root=feature_root,
        )

        print(f"  Replayed and verified: {feature.id}")

    return list_plugins(
        staging_paths,
        feature_root=feature_root,
    )


def _confirm_workspace_update(
    name: str,
    *,
    yes: bool,
) -> bool:
    """
    Confirm replacement of an existing workspace before updating it.

    Input:
        name: Workspace identifier.
        yes: Whether confirmation should be skipped.

    Output:
        True when replacement is authorized.

    Failures:
        Raises WorkspaceCommandError when interactive input is unavailable.

    Side effects:
        May read from stdin.
    """
    if yes:
        return True

    print(
        "\nWARNING: Updating this workspace replaces its source checkout "
        "and integration state."
    )
    print("Enabled features will be replayed from the configured feature source.")

    try:
        reply = input(
            f"Update workspace '{name}'? [y/N]: "
        ).strip().lower()
    except EOFError as exc:
        raise WorkspaceCommandError(
            "Cannot confirm workspace update without interactive input. "
            "Use --yes to authorize it explicitly."
        ) from exc

    return reply in {"y", "yes"}


def update_workspace(
    name: str,
    *,
    yes: bool = False,
    build_type: str = DEFAULT_BUILD_TYPE,
) -> int:
    """
    Refresh upstream and rebuild exactly one existing workspace.

    Input:
        name: Workspace identifier.
        yes: Skip destructive-operation confirmation when True.
        build_type: CMake build configuration used when enabled features
                    require compilation.

    Output:
        Exit code 0 on success, or 1 when confirmation is declined.

    Failures:
        Raises WorkspaceCommandError if the workspace source is missing.
        Propagates upstream, workspace, feature and build failures.

    Side effects:
        Updates the shared upstream checkout.
        Replaces only the selected workspace and its state.
        Replays previously enabled features.
        Builds the selected workspace if an enabled feature requires it.
        Does not remove or clean the external ccache.
    """
    if not build_type.strip():
        raise WorkspaceCommandError("Build type cannot be empty.")

    command_context = _load_workspace_context()
    workspace = _workspace_info(name, command_context.resolved)

    if not workspace.source_exists:
        raise WorkspaceCommandError(
            f"Cannot update a workspace without a source checkout: "
            f"{workspace.name}"
        )

    if not _confirm_workspace_update(
        workspace.name,
        yes=yes,
    ):
        print("Update cancelled.")
        return 1

    config = load_config()
    paths = workspace_paths(
        workspace.name,
        paths=command_context.resolved,
    )

    print("\n=== Refreshing Caelestia Upstream ===")

    upstream_manifest, upstream_changed = update_upstream(
        command_context.resolved.upstream,
        command_context.resolved.upstream_manifest,
        config=config,
    )

    print(f"Upstream commit: {upstream_manifest['commit']}")

    if upstream_changed:
        print("Upstream changed.")
    else:
        print("Upstream is already current.")

    replayed_features: list[PluginInfo] = []

    def replay(staging_paths: dict[str, Path]) -> None:
        nonlocal replayed_features

        replayed_features = _replay_enabled_features(
            staging_paths,
            feature_root=command_context.feature_root,
        )

    print(f"\n=== Updating Workspace: {workspace.name} ===")

    rebuild_workspace(
        paths,
        replay,
        config=config,
    )

    print(f"Workspace updated: {workspace.workspace}")

    requires_build = any(
        feature.installed
        and feature.enabled
        and feature.requires_build
        for feature in replayed_features
    )

    if requires_build:
        print("\n=== Rebuilding Feature Dependencies ===")

        build_directory = build_workspace(
            workspace.workspace,
            build_dir=workspace.build_dir,
            build_type=build_type,
            clean=False,
        )

        print(f"Build completed: {build_directory}")
    else:
        print("\nNo enabled features require a C++ rebuild.")

    print("\n=== Workspace Update Complete ===")
    print(f"Workspace: {workspace.name}")
    print(f"Upstream:  {upstream_manifest['commit']}")
    print(f"Source:    {workspace.workspace}")
    print(f"Build:     {workspace.build_dir}")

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

    update_parser = subparsers.add_parser(
        "update",
        help="Refresh upstream and rebuild one workspace",
    )
    update_parser.add_argument("name")
    update_parser.add_argument(
        "-y",
        "--yes",
        action="store_true",
        help="Skip confirmation before replacing the workspace",
    )
    update_parser.add_argument(
        "--build-type",
        default=DEFAULT_BUILD_TYPE,
        metavar="TYPE",
        help=f"CMake build type (default: {DEFAULT_BUILD_TYPE}).",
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
        Propagates command and core errors to the caller.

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

    if args.workspace_command == "update":
        return update_workspace(
            args.name,
            yes=args.yes,
            build_type=args.build_type,
        )

    parser.error(
        f"Unknown workspace command: {args.workspace_command}"
    )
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
        UpstreamError,
        WorkspaceError,
        PluginError,
        IntegrationError,
        BuildError,
        OSError,
    ) as exc:
        print(f"Workspace error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
