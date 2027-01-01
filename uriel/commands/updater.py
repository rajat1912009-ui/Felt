

from __future__ import annotations

import argparse
import sys

from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

from uriel.core.builder import BuildError
from uriel.core.config import ConfigError
from uriel.core.integration import IntegrationError
from uriel.core.paths import PathsError
from uriel.core.plugins import PluginError, list_plugins
from uriel.core.preflight import PreflightReport, run_preflight
from uriel.core.upstream import UpstreamError, run_git, update_upstream
from uriel.core.workspace import WorkspaceError, rebuild_workspace

from .installer import (
    _build_workspace,
    _load_install_context,
    _print_preflight,
    _replay_enabled_features,
    _validate_preflight,
)


DEFAULT_BUILD_TYPE = "Release"


class UpdaterError(RuntimeError):
    """The upstream update could not complete safely."""


@dataclass(frozen=True, slots=True)
class UpdateOptions:
    """
    Explicit options for one upstream update workflow.

    Inputs:
        workspace: Managed workspace identifier, or None for the default.
        config_path: Optional Uriel TOML configuration path.
        build: Force, suppress, or leave compilation disabled.
        clean_build: Remove this workspace's build directory before building.
        build_type: CMake build configuration.

    Failures:
        Invalid combinations are rejected before filesystem mutation.

    Side effects:
        None. This dataclass only stores user options.
    """

    workspace: str | None = None
    config_path: Path | None = None
    build: bool | None = None
    clean_build: bool = False
    build_type: str = DEFAULT_BUILD_TYPE


def _validate_options(options: UpdateOptions) -> None:
    """
    Validate updater options that do not require filesystem access.

    Input:
        options: Explicit update options.

    Output:
        None.

    Failures:
        Raises UpdaterError for invalid values or combinations.

    Side effects:
        None.
    """
    if options.workspace is not None and not options.workspace.strip():
        raise UpdaterError("Workspace name cannot be empty.")

    if not options.build_type.strip():
        raise UpdaterError("Build type cannot be empty.")

    if options.build not in {None, True, False}:
        raise UpdaterError("Build selection must be True, False, or None.")

    if options.clean_build and options.build is False:
        raise UpdaterError(
            "--clean-build cannot be combined with --no-build."
        )


def _get_build_requirement(
    paths: dict[str, Path],
    *,
    feature_root: Path,
) -> bool:
    """
    Determine whether an enabled feature requires compilation.

    Input:
        paths: Current workspace path mapping.
        feature_root: Configured local feature directory.

    Output:
        True if any installed and enabled feature requires a build.

    Failures:
        Propagates PluginError for invalid feature metadata or state.

    Side effects:
        Reads feature definitions and workspace plugin metadata.
    """
    enabled_features = list_plugins(
        paths,
        feature_root=feature_root,
    )

    return any(
        feature.installed
        and feature.enabled
        and feature.requires_build
        for feature in enabled_features
    )


def _validate_update_preflight(
    report: PreflightReport,
    *,
    build_requested: bool,
) -> None:
    """
    Validate host tools required by the planned update.

    Input:
        report: Read-only environment report.
        build_requested: Whether the user explicitly requested compilation.

    Output:
        None.

    Failures:
        Raises UpdaterError when required tools are unavailable.

    Side effects:
        None.
    """
    stages = (
        ("upstream", "build")
        if build_requested
        else ("upstream",)
    )

    _validate_preflight(report, stages)


def _workspace_matches_upstream(
    paths: dict[str, Path],
    *,
    upstream_commit: str,
    config,
) -> bool:
    """
    Determine whether the workspace is based on the current upstream revision.

    The copied Git checkout retains its original HEAD. Feature integrations
    modify the working tree but do not need to change that commit.

    Input:
        paths: Canonical workspace path mapping.
        upstream_commit: Verified upstream commit identifier.
        config: Validated Uriel configuration.

    Output:
        True when workspace remote, branch, and HEAD match configured upstream.
        False when Git metadata is missing or the workspace is outdated.

    Failures:
        Raises UpdaterError for symlinked Git metadata.
        Propagates UpstreamError when existing Git metadata is invalid.

    Side effects:
        Reads workspace Git metadata.
    """
    workspace = paths["workspace"]
    git_metadata = workspace / ".git"

    if git_metadata.is_symlink():
        raise UpdaterError(
            f"Workspace Git metadata must not be a symlink: {git_metadata}"
        )

    if not git_metadata.exists():
        return False

    remote = run_git(
        "remote",
        "get-url",
        "origin",
        cwd=workspace,
    )

    expected_remote = config.shell_source.url

    if remote.rstrip("/") != expected_remote.rstrip("/"):
        return False

    branch = run_git(
        "branch",
        "--show-current",
        cwd=workspace,
    )

    if branch != config.shell_source.branch:
        return False

    workspace_commit = run_git(
        "rev-parse",
        "HEAD",
        cwd=workspace,
    )

    return workspace_commit == upstream_commit


def _rebuild_updated_workspace(
    paths: dict[str, Path],
    *,
    config,
    feature_root: Path,
) -> None:
    """
    Rebuild the mutable workspace and replay its enabled features.

    Input:
        paths: Canonical workspace path mapping.
        config: Validated Uriel configuration.
        feature_root: Configured local feature directory.

    Output:
        None.

    Failures:
        Propagates WorkspaceError, PluginError, and integration failures.
        The workspace core handles rollback when replay fails.

    Side effects:
        Replaces the workspace and its integration state transactionally.
    """
    print("\n=== Reconciling Workspace ===")

    rebuild_workspace(
        paths,
        lambda staging_paths: _replay_enabled_features(
            staging_paths,
            feature_root=feature_root,
        ),
        config=config,
    )

    print("Workspace reconciliation completed successfully.")


def _run_update(options: UpdateOptions) -> int:
    """
    Execute upstream update and reconcile the selected workspace when needed.

    Input:
        options: Validated updater options.

    Output:
        Process-style exit code: 0 for success, 1 for operational failure.

    Failures:
        Expected core errors are reported with their original context.

    Side effects:
        May replace pristine upstream, reconcile the selected workspace,
        replay enabled features, and explicitly requested compilation.
    """
    config, resolved_paths, paths = _load_install_context(options)

    if not paths["upstream"].is_dir():
        raise UpdaterError(
            f"Upstream checkout does not exist: {paths['upstream']}. "
            "Run the installer first."
        )

    if not paths["workspace"].is_dir():
        raise UpdaterError(
            f"Workspace does not exist: {paths['workspace']}. "
            "Run the installer first."
        )

    requires_build = _get_build_requirement(
        paths,
        feature_root=resolved_paths.features,
    )

    build_requested = (
        options.build is True
        or options.clean_build
    )

    preflight = run_preflight()
    _print_preflight(preflight)

    _validate_update_preflight(
        preflight,
        build_requested=build_requested,
    )

    print("\n=== Updating Upstream ===")

    manifest, upstream_changed = update_upstream(
        paths["upstream"],
        paths["upstream_manifest"],
        config=config,
    )

    upstream_commit = manifest["commit"]

    if upstream_changed:
        print(f"Upstream updated to {upstream_commit[:12]}.")
    else:
        print(f"Upstream is already current ({upstream_commit[:12]}).")

    workspace_current = _workspace_matches_upstream(
        paths,
        upstream_commit=upstream_commit,
        config=config,
    )

    if workspace_current:
        print("Workspace already matches the current upstream revision.")
    else:
        print("Workspace requires reconciliation.")

        _rebuild_updated_workspace(
            paths,
            config=config,
            feature_root=resolved_paths.features,
        )

    if build_requested:
        _build_workspace(
            paths,
            build_type=options.build_type,
            clean=options.clean_build,
        )
    elif requires_build:
        print(
            "\nCompilation was deferred. "
            "Run `uriel build` when ready."
        )

    print("\n=== Uriel Update Complete ===")
    print(f"Upstream:  {paths['upstream']}")
    print(f"Workspace: {paths['workspace']}")
    print(f"State:     {paths['state']}")
    print(f"Build:     {paths['build_dir']}")

    return 0


def run(options: UpdateOptions) -> int:
    """
    Public programmatic entry point for updating Uriel's upstream source.

    Input:
        options: Explicit UpdateOptions instance.

    Output:
        Exit code suitable for CLI dispatch.

    Failures:
        Expected operational failures are printed and return 1.
        Programming errors are not silently swallowed.

    Side effects:
        Delegates to upstream, workspace, plugin, and build core operations.
    """
    try:
        _validate_options(options)
        return _run_update(options)

    except (
        UpdaterError,
        ConfigError,
        PathsError,
        UpstreamError,
        WorkspaceError,
        PluginError,
        IntegrationError,
        BuildError,
        OSError,
    ) as exc:
        print(f"\nUpdate failed: {exc}", file=sys.stderr)
        return 1


def _build_parser() -> argparse.ArgumentParser:
    """
    Construct the standalone updater argument parser.

    Input:
        None.

    Output:
        Configured argparse parser.

    Failures:
        None.

    Side effects:
        None.
    """
    parser = argparse.ArgumentParser(
        prog="python -m uriel.commands.updater",
        description=(
            "Update Caelestia upstream and transactionally migrate "
            "the selected workspace."
        ),
    )

    parser.add_argument(
        "-w",
        "--workspace",
        help="Managed workspace name. Defaults to the configured workspace.",
    )

    parser.add_argument(
        "--config",
        dest="config_path",
        type=Path,
        help="Use an alternate Uriel TOML configuration file.",
    )

    build_selection = parser.add_mutually_exclusive_group()

    build_selection.add_argument(
        "--build",
        dest="build",
        action="store_true",
        help="Force a C++ build after migration.",
    )

    build_selection.add_argument(
        "--no-build",
        dest="build",
        action="store_false",
        help="Suppress compilation after migration.",
    )

    parser.set_defaults(build=None)

    parser.add_argument(
        "--clean-build",
        action="store_true",
        help=(
            "Remove this workspace's build directory before compilation. "
            "The external ccache cache is preserved."
        ),
    )

    parser.add_argument(
        "--build-type",
        default=DEFAULT_BUILD_TYPE,
        metavar="TYPE",
        help=f"CMake build type (default: {DEFAULT_BUILD_TYPE}).",
    )

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """
    Parse standalone arguments and execute the updater.

    Input:
        argv: Optional argument sequence. None uses process arguments.

    Output:
        Process-style exit code.

    Failures:
        argparse reports malformed arguments and exits normally.

    Side effects:
        Executes the selected update workflow.
    """
    parser = _build_parser()
    arguments = parser.parse_args(argv)

    options = UpdateOptions(
        workspace=arguments.workspace,
        config_path=arguments.config_path,
        build=arguments.build,
        clean_build=arguments.clean_build,
        build_type=arguments.build_type,
    )

    return run(options)


if __name__ == "__main__":
    raise SystemExit(main())
