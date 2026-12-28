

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
from uriel.core.upstream import UpstreamError, update_upstream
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
        build: Force, suppress, or automatically determine compilation.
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
    requires_build: bool,
) -> None:
    """
    Validate host tools required by the planned update.

    Input:
        report: Read-only environment report.
        requires_build: Whether automatic compilation may be required.

    Output:
        None.

    Failures:
        Raises UpdaterError when required tools are unavailable.

    Side effects:
        None.
    """
    stages = ("upstream", "build") if requires_build else ("upstream",)

    _validate_preflight(report, stages)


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
    print("\n=== Rebuilding Updated Workspace ===")

    rebuild_workspace(
        paths,
        lambda staging_paths: _replay_enabled_features(
            staging_paths,
            feature_root=feature_root,
        ),
        config=config,
    )

    print("Workspace migration completed successfully.")


def _run_update(options: UpdateOptions) -> int:
    """
    Execute the upstream update and workspace migration.

    Input:
        options: Validated updater options.

    Output:
        Process-style exit code: 0 for success, 1 for operational failure.

    Failures:
        Expected core errors are reported with their original context.

    Side effects:
        May replace the pristine upstream checkout, rebuild the workspace,
        replay enabled features, and compile C++ plugins.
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

    preflight = run_preflight()
    _print_preflight(preflight)

    potential_build = (
        options.build is True
        or options.clean_build
        or (options.build is None and requires_build)
    )

    _validate_update_preflight(
        preflight,
        requires_build=potential_build,
    )

    print("\n=== Updating Upstream ===")

    manifest, changed = update_upstream(
        paths["upstream"],
        paths["upstream_manifest"],
        config=config,
    )

    commit = manifest.get("commit", "unknown")

    if not changed:
        print(f"Upstream is already up to date ({commit[:12]}).")

        if options.build is True or options.clean_build:
            _build_workspace(
                paths,
                build_type=options.build_type,
                clean=options.clean_build,
            )

        return 0

    print(f"Upstream updated to {commit[:12]}.")

    _rebuild_updated_workspace(
        paths,
        config=config,
        feature_root=resolved_paths.features,
    )

    should_build = (
        options.build is True
        or options.clean_build
        or (
            options.build is None
            and requires_build
        )
    )

    if should_build:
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
        help="Suppress automatic compilation after migration.",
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
