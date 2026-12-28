


from __future__ import annotations

import argparse
import sys

from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

from uriel.core.builder import BuildError, build_workspace
from uriel.core.config import (
    DEFAULT_CONFIG_PATH,
    ConfigError,
    ensure_config_file,
    load_config,
)
from uriel.core.integration import IntegrationError
from uriel.core.paths import (
    PathsError,
    create_storage_directories,
    resolve_paths,
    workspace_paths,
)
from uriel.core.plugins import (
    PluginError,
    PluginInfo,
    install_plugin,
    list_plugins,
    verify_plugin,
)
from uriel.core.preflight import PreflightReport, run_preflight
from uriel.core.upstream import UpstreamError, acquire_upstream
from uriel.core.workspace import (
    WorkspaceError,
    prepare_workspace,
    rebuild_workspace,
)


# ---------------------------------------------------------------------------
# Installer configuration
# ---------------------------------------------------------------------------

INSTALL_STAGES = (
    "upstream",
    "workspace",
    "features",
    "build",
)

DEFAULT_BUILD_TYPE = "Release"


class InstallerError(RuntimeError):
    """The installer could not complete its requested workflow."""


@dataclass(frozen=True, slots=True)
class InstallOptions:
    """
    Explicit options for one Uriel installation workflow.

    Inputs:
        workspace: Managed workspace identifier.
        config_path: Optional Uriel TOML configuration path.
        only: Explicit installation stages.
        feature_ids: Features explicitly requested for installation.
        all_features: Include every discovered feature, including disabled ones.
        no_features: Skip feature installation.
        build: Explicitly request or suppress compilation.
        clean_build: Remove the selected build directory before compilation.
        build_type: CMake build configuration.
        rebuild_workspace: Replace the workspace and replay enabled features.
        yes: Skip destructive-operation confirmation.
        dry_run: Print the plan without modifying files.

    Failures:
        Invalid combinations are rejected before filesystem mutation.

    Side effects:
        None.
    """

    workspace: str | None = None
    config_path: Path | None = None

    only: tuple[str, ...] = ()
    feature_ids: tuple[str, ...] = ()

    all_features: bool = False
    no_features: bool = False

    build: bool | None = None
    clean_build: bool = False
    build_type: str = DEFAULT_BUILD_TYPE

    rebuild_workspace: bool = False
    yes: bool = False
    dry_run: bool = False


# ---------------------------------------------------------------------------
# Stage planning
# ---------------------------------------------------------------------------

def _resolve_install_stages(options: InstallOptions) -> tuple[str, ...]:
    """
    Resolve requested stages and their mandatory dependencies.

    Input:
        options: Validated installer options.

    Output:
        Canonically ordered stage names.

    Failures:
        Raises InstallerError for contradictory or invalid options.

    Side effects:
        None.
    """
    requested = set(options.only)

    unknown_stages = requested - set(INSTALL_STAGES)

    if unknown_stages:
        raise InstallerError(
            "Unknown installation stage(s): "
            + ", ".join(sorted(unknown_stages))
        )

    if options.only and len(requested) != len(options.only):
        raise InstallerError("An installation stage was requested more than once.")

    # Without --only, installation always means the complete non-build
    # workflow. Building remains an independent explicit operation.
    if not options.only:
        requested.update({"upstream", "workspace"})

        if not options.no_features:
            requested.add("features")

    if options.build is True:
        requested.add("build")

    if options.clean_build:
        requested.add("build")

    if options.rebuild_workspace:
        requested.add("workspace")

    has_explicit_features = bool(options.feature_ids) or options.all_features

    if has_explicit_features:
        requested.add("features")

    if options.no_features and has_explicit_features:
        raise InstallerError(
            "--no-features cannot be combined with --feature or --all-features."
        )

    if options.no_features and "features" in options.only:
        raise InstallerError(
            "--no-features conflicts with the explicitly requested features stage."
        )

    if options.build is False and "build" in requested:
        raise InstallerError(
            "--no-build cannot be combined with a requested build."
        )

    if options.rebuild_workspace and "upstream" in options.only:
        raise InstallerError(
            "--rebuild-workspace cannot be combined with --only upstream."
        )

    # Feature integration requires a prepared workspace and its pristine
    # upstream baseline.
    if "features" in requested:
        requested.update({"upstream", "workspace"})

    if "workspace" in requested:
        requested.add("upstream")

    return tuple(
        stage
        for stage in INSTALL_STAGES
        if stage in requested
    )


def _validate_options(options: InstallOptions) -> None:
    """
    Validate option values that do not require filesystem access.

    Input:
        options: Installer options.

    Output:
        None.

    Failures:
        Raises InstallerError for invalid values or combinations.

    Side effects:
        None.
    """
    if options.workspace is not None and not options.workspace.strip():
        raise InstallerError("Workspace name cannot be empty.")

    if not options.build_type.strip():
        raise InstallerError("Build type cannot be empty.")

    if options.build not in {None, True, False}:
        raise InstallerError("Build selection must be True, False, or None.")

    if len(set(options.feature_ids)) != len(options.feature_ids):
        raise InstallerError("A feature identifier was supplied more than once.")

    if options.feature_ids and any(
        not feature_id.strip()
        for feature_id in options.feature_ids
    ):
        raise InstallerError("Feature identifiers cannot be empty.")

    if options.all_features and options.feature_ids:
        raise InstallerError(
            "--all-features cannot be combined with explicit --feature IDs."
        )

    if options.no_features and (
        options.all_features or options.feature_ids
    ):
        raise InstallerError(
            "--no-features cannot be combined with explicit feature selection."
        )

    if options.clean_build and options.build is False:
        raise InstallerError(
            "--clean-build cannot be combined with --no-build."
        )


# ---------------------------------------------------------------------------
# Preflight and reporting
# ---------------------------------------------------------------------------

def _print_preflight(report: PreflightReport) -> None:
    """
    Print the read-only environment report.

    Input:
        report: Result from core.preflight.run_preflight().

    Output:
        None.

    Failures:
        None.

    Side effects:
        Writes diagnostic information to stdout.
    """
    print("\n=== Environment Preflight ===")
    print(f"Operating system: {report.os_name}")

    if report.supported_os:
        print("Distribution support: supported")
    else:
        print("Distribution support: unconfirmed")

    for tool_name, available in sorted(report.tools.items()):
        status = "available" if available else "missing"
        print(f"  {tool_name}: {status}")

    if report.missing_runtime:
        print("\nMissing runtime packages:")
        for package_name in report.missing_runtime:
            print(f"  - {package_name}")

    if report.missing_build:
        print("\nMissing build packages:")
        for package_name in report.missing_build:
            print(f"  - {package_name}")

    if report.errors:
        print("\nPreflight errors:")
        for error_message in report.errors:
            print(f"  - {error_message}")


def _validate_preflight(
    report: PreflightReport,
    stages: Sequence[str],
) -> None:
    """
    Reject an installation when required host tools are unavailable.

    Input:
        report: Read-only environment report.
        stages: Planned installation stages.

    Output:
        None.

    Failures:
        Raises InstallerError when required tools are missing.

    Side effects:
        None.
    """
    if "upstream" in stages and not report.tools.get("git", False):
        raise InstallerError(
            "Git is required for upstream acquisition."
        )

    if "build" in stages:
        missing_build_tools = [
            tool_name
            for tool_name in ("cmake", "ninja")
            if not report.tools.get(tool_name, False)
        ]

        if missing_build_tools:
            raise InstallerError(
                "Build tools are missing: "
                + ", ".join(missing_build_tools)
            )


def _print_install_plan(
    stages: Sequence[str],
    workspace: dict[str, Path],
    options: InstallOptions,
) -> None:
    """
    Display the resolved installation plan.

    Input:
        stages: Ordered installation stages.
        workspace: Canonical workspace paths.
        options: User-selected installer options.

    Output:
        None.

    Failures:
        None.

    Side effects:
        Writes the plan to stdout.
    """
    print("\n=== Installation Plan ===")

    for stage in stages:
        print(f"  - {stage}")

    print(f"\nWorkspace: {workspace['name']}")
    print(f"Upstream:  {workspace['upstream']}")
    print(f"Source:    {workspace['workspace']}")
    print(f"State:     {workspace['state']}")
    print(f"Build:     {workspace['build_dir']}")

    if options.feature_ids:
        print("Features:  " + ", ".join(options.feature_ids))
    elif options.all_features:
        print("Features:  all discovered features")
    elif options.no_features:
        print("Features:  skipped")
    elif "features" in stages:
        print("Features:  all eligible features")

    if "build" in stages:
        print(f"Build type: {options.build_type}")
        print(f"Clean build: {'yes' if options.clean_build else 'no'}")


def _confirm_workspace_rebuild(
    workspace: Path,
    *,
    yes: bool,
) -> bool:
    """
    Obtain confirmation before replacing an existing workspace.

    Input:
        workspace: Existing workspace source directory.
        yes: Whether confirmation should be skipped.

    Output:
        True when replacement is authorized.

    Failures:
        Raises InstallerError if interactive input is unavailable.

    Side effects:
        May read from stdin.
    """
    if yes:
        return True

    print(
        "\nWARNING: This operation replaces the existing workspace "
        "and its feature integration state."
    )
    print(f"Workspace: {workspace}")

    try:
        answer = input("Continue? [y/N]: ").strip().lower()
    except EOFError as exc:
        raise InstallerError(
            "Cannot confirm workspace rebuild without interactive input. "
            "Use --yes to authorize it explicitly."
        ) from exc

    return answer in {"y", "yes"}


# ---------------------------------------------------------------------------
# Upstream and workspace operations
# ---------------------------------------------------------------------------

def _acquire_upstream(
    paths: dict[str, Path],
    *,
    config,
) -> None:
    """
    Acquire pristine upstream or verify the existing managed checkout.

    Input:
        paths: Canonical workspace paths.
        config: Validated Uriel configuration.

    Output:
        None.

    Failures:
        Propagates UpstreamError with acquisition context.

    Side effects:
        Clones upstream when no checkout exists. Otherwise verifies the
        existing checkout and its integrity manifest.
    """
    print("\n=== Acquiring / Verifying Upstream ===")

    manifest = acquire_upstream(
        paths["upstream"],
        paths["upstream_manifest"],
        config=config,
    )

    commit = manifest.get("commit", "unknown")
    branch = manifest.get("branch", "unknown")

    print(f"Verified commit: {commit}")
    print(f"Configured branch: {branch}")


def _replay_enabled_features(
    staging_paths: dict[str, Path],
    *,
    feature_root: Path,
) -> None:
    """
    Restore previously enabled features into a rebuilt staging workspace.

    Input:
        staging_paths: Workspace and state paths supplied by rebuild_workspace.
        feature_root: Configured local feature directory.

    Output:
        None.

    Failures:
        Propagates PluginError and integration failures.

    Side effects:
        Installs and verifies enabled features in the staging workspace.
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
        return

    print("\n=== Replaying Enabled Features ===")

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


def _prepare_workspace(
    paths: dict[str, Path],
    *,
    config,
    feature_root: Path,
    rebuild: bool,
    yes: bool,
) -> None:
    """
    Create or transactionally rebuild the mutable workspace.

    Input:
        paths: Canonical workspace paths.
        config: Validated Uriel configuration.
        feature_root: Configured local feature directory.
        rebuild: Whether to replace the existing workspace.
        yes: Whether destructive confirmation is skipped.

    Output:
        None.

    Failures:
        Propagates WorkspaceError and feature replay failures.

    Side effects:
        Creates a workspace or replaces it using the core staging workflow.
    """
    workspace = paths["workspace"]

    if rebuild:
        if workspace.exists() and not _confirm_workspace_rebuild(
            workspace,
            yes=yes,
        ):
            raise InstallerError("Workspace rebuild cancelled.")

        print("\n=== Rebuilding Workspace ===")

        rebuild_workspace(
            paths,
            lambda staging_paths: _replay_enabled_features(
                staging_paths,
                feature_root=feature_root,
            ),
            config=config,
        )

        print(f"Rebuilt workspace: {workspace}")
        return

    print("\n=== Preparing Workspace ===")

    created = prepare_workspace(
        paths,
        config=config,
    )

    if created:
        print(f"Created workspace: {workspace}")
    else:
        print(f"Preserved existing workspace: {workspace}")


# ---------------------------------------------------------------------------
# Feature installation
# ---------------------------------------------------------------------------

def _select_features(
    available_features: Sequence[PluginInfo],
    options: InstallOptions,
) -> list[PluginInfo]:
    """
    Select feature records according to the requested installation policy.

    Input:
        available_features: Discovered and previously installed features.
        options: Feature selection options.

    Output:
        Feature records in deterministic identifier order.

    Failures:
        Raises InstallerError when an explicitly requested feature is unknown.

    Side effects:
        None.
    """
    features_by_id = {
        feature.id: feature
        for feature in available_features
    }

    if options.feature_ids:
        missing_features = [
            feature_id
            for feature_id in options.feature_ids
            if feature_id not in features_by_id
        ]

        if missing_features:
            raise InstallerError(
                "Unknown feature identifier(s): "
                + ", ".join(missing_features)
            )

        selected = [
            features_by_id[feature_id]
            for feature_id in options.feature_ids
        ]

    elif options.all_features:
        selected = list(available_features)

    else:
        selected = [
            feature
            for feature in available_features
            if not (feature.installed and not feature.enabled)
        ]

    return sorted(selected, key=lambda feature: feature.id)


def _install_one_feature(
    feature: PluginInfo,
    paths: dict[str, Path],
    *,
    feature_root: Path,
) -> PluginInfo:
    """
    Install a feature or verify an integration that is already enabled.

    Input:
        feature: Discovered feature metadata.
        paths: Canonical workspace path mapping.
        feature_root: Configured local feature directory.

    Output:
        The installed or already-enabled PluginInfo record.

    Failures:
        Propagates PluginError and integration verification failures.

    Side effects:
        Installs a feature when needed. Existing enabled integrations
        are only verified, avoiding destructive remove-and-reinstall.
    """
    if feature.installed and feature.enabled:
        verify_plugin(
            feature.id,
            paths,
            feature_root=feature_root,
        )
        return feature

    installed_feature = install_plugin(
        feature.id,
        paths,
        feature_root=feature_root,
    )

    verify_plugin(
        feature.id,
        paths,
        feature_root=feature_root,
    )

    return installed_feature


def _install_features(
    paths: dict[str, Path],
    *,
    feature_root: Path,
    options: InstallOptions,
) -> bool:
    """
    Install selected features and report whether compilation is required.

    Input:
        paths: Canonical workspace paths.
        feature_root: Configured local feature directory.
        options: Feature selection options.

    Output:
        True if at least one selected feature requires compilation.

    Failures:
        Raises InstallerError when a requested feature is unavailable.
        Propagates PluginError and integration failures.

    Side effects:
        Modifies workspace integrations and plugin state.
    """
    available_features = list_plugins(
        paths,
        feature_root=feature_root,
    )

    selected_features = _select_features(
        available_features,
        options,
    )

    if not selected_features:
        print("\nNo eligible features found.")
        return False

    print("\n=== Installing Features ===")

    requires_build = False

    for feature in selected_features:
        installed_feature = _install_one_feature(
            feature,
            paths,
            feature_root=feature_root,
        )

        print(
            f"  Installed and verified: "
            f"{installed_feature.id} "
            f"({installed_feature.version})"
        )

        requires_build = (
            requires_build or installed_feature.requires_build
        )

    return requires_build


# ---------------------------------------------------------------------------
# Build orchestration
# ---------------------------------------------------------------------------

def _build_workspace(
    paths: dict[str, Path],
    *,
    build_type: str,
    clean: bool,
) -> None:
    """
    Compile and install the workspace's C++ QML plugins into its build cache.

    Input:
        paths: Canonical workspace paths.
        build_type: CMake build configuration.
        clean: Whether the workspace build directory should be removed first.

    Output:
        None.

    Failures:
        Propagates BuildError with CMake or Ninja failure context.

    Side effects:
        Creates or replaces the selected build directory.
        The external ccache directory is not removed.
    """
    print("\n=== Building Caelestia Plugins ===")

    build_directory = build_workspace(
        paths["workspace"],
        build_dir=paths["build_dir"],
        build_type=build_type,
        clean=clean,
    )

    print(f"Build completed: {build_directory}")


# ---------------------------------------------------------------------------
# Installer workflow
# ---------------------------------------------------------------------------

def _load_install_context(
    options: InstallOptions,
) -> tuple[object, object, dict[str, Path]]:
    """
    Load configuration and resolve the selected workspace.

    Input:
        options: Installer options.

    Output:
        Validated configuration, resolved storage paths, workspace mapping.

    Failures:
        Raises ConfigError or PathsError for invalid configuration or paths.

    Side effects:
        None.
    """
    config_path = (
        options.config_path.expanduser()
        if options.config_path is not None
        else DEFAULT_CONFIG_PATH
    )

    config = load_config(config_path)

    resolved_paths = resolve_paths(
        config,
        config_path=config_path,
    )

    paths = workspace_paths(
        options.workspace,
        paths=resolved_paths,
    )

    return config, resolved_paths, paths


def _run_install(options: InstallOptions) -> int:
    """
    Execute the planned installer workflow.

    Input:
        options: Validated installer options.

    Output:
        Process-style exit code: 0 for success, 1 for operational failure.

    Failures:
        Expected core errors are reported with their original context.

    Side effects:
        May acquire upstream, prepare or rebuild a workspace, integrate
        features, and explicitly requested compilation.
    """
    stages = _resolve_install_stages(options)

    config_path = (
        options.config_path.expanduser()
        if options.config_path is not None
        else DEFAULT_CONFIG_PATH
    )

    if options.dry_run and not config_path.is_file():
        raise InstallerError(
            f"Dry-run requires an existing configuration file: {config_path}"
        )

    if not options.dry_run:
        ensure_config_file(config_path)

    config, resolved_paths, paths = _load_install_context(options)

    report = run_preflight()
    _print_preflight(report)
    _validate_preflight(report, stages)

    _print_install_plan(
        stages,
        paths,
        options,
    )

    if options.dry_run:
        print("\nDry-run complete. No files were changed.")
        return 0

    if any(
        stage in stages
        for stage in ("upstream", "workspace", "features")
    ):
        create_storage_directories(resolved_paths)

    if "upstream" in stages:
        _acquire_upstream(
            paths,
            config=config,
        )

    if "workspace" in stages:
        _prepare_workspace(
            paths,
            config=config,
            feature_root=resolved_paths.features,
            rebuild=options.rebuild_workspace,
            yes=options.yes,
        )

    if "build" in stages and "workspace" not in stages:
        if not paths["workspace"].is_dir():
            raise InstallerError(
                "The selected workspace does not exist. "
                "Prepare it first or run the full installer."
            )

    features_require_build = False

    if "features" in stages:
        features_require_build = _install_features(
            paths,
            feature_root=resolved_paths.features,
            options=options,
        )

    # Rebuilding replays existing features. Report compilation requirements,
    # but never turn feature metadata into an implicit build request.
    if options.rebuild_workspace and "features" not in stages:
        replayed_features = list_plugins(
            paths,
            feature_root=resolved_paths.features,
        )

        features_require_build = any(
            feature.installed
            and feature.enabled
            and feature.requires_build
            for feature in replayed_features
        )

    # Compilation is exclusively controlled by the requested build stage.
    if "build" in stages:
        _build_workspace(
            paths,
            build_type=options.build_type,
            clean=options.clean_build,
        )
    elif features_require_build:
        print(
            "\nOne or more enabled features require compilation. "
            "No build was requested, so compilation was skipped. "
            "Run `uriel build` when ready."
        )

    print("\n=== Uriel Installation Complete ===")
    print(f"Upstream:  {paths['upstream']}")
    print(f"Workspace: {paths['workspace']}")
    print(f"State:     {paths['state']}")
    print(f"Build:     {paths['build_dir']}")

    return 0


def run(options: InstallOptions) -> int:
    """
    Public programmatic entry point for installation.

    Input:
        options: Explicit InstallOptions instance.

    Output:
        Exit code suitable for CLI dispatch.

    Failures:
        Expected operational failures are printed and return 1.
        Programming errors are not silently swallowed.

    Side effects:
        Delegates to the requested core installation operations.
    """
    try:
        _validate_options(options)
        return _run_install(options)

    except (
        InstallerError,
        ConfigError,
        PathsError,
        UpstreamError,
        WorkspaceError,
        PluginError,
        IntegrationError,
        BuildError,
        OSError,
    ) as exc:
        print(f"\nInstaller failed: {exc}", file=sys.stderr)
        return 1


# ---------------------------------------------------------------------------
# Standalone command-line interface
# ---------------------------------------------------------------------------

def _build_parser() -> argparse.ArgumentParser:
    """
    Construct the standalone installer argument parser.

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
        prog="python -m uriel.commands.installer",
        description=(
            "Acquire Caelestia upstream, prepare an isolated workspace, "
            "and integrate features. Building is explicitly opt-in."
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

    parser.add_argument(
        "--only",
        action="append",
        choices=INSTALL_STAGES,
        default=[],
        metavar="STAGE",
        help=(
            "Restrict the workflow to selected stage(s). "
            "May be repeated. Required dependencies are included automatically."
        ),
    )

    parser.add_argument(
        "--feature",
        dest="feature_ids",
        action="append",
        default=[],
        metavar="ID",
        help="Install one specific feature. May be repeated.",
    )

    feature_selection = parser.add_mutually_exclusive_group()

    feature_selection.add_argument(
        "--all-features",
        action="store_true",
        help="Install every discovered feature, including disabled features.",
    )

    feature_selection.add_argument(
        "--no-features",
        action="store_true",
        help="Skip feature installation.",
    )

    build_selection = parser.add_mutually_exclusive_group()

    build_selection.add_argument(
        "--build",
        dest="build",
        action="store_true",
        help="Explicitly build C++ plugins after installation.",
    )

    build_selection.add_argument(
        "--no-build",
        dest="build",
        action="store_false",
        help="Explicitly prohibit compilation.",
    )

    parser.set_defaults(build=None)

    parser.add_argument(
        "--clean-build",
        action="store_true",
        help=(
            "Request a build after removing this workspace's CMake build "
            "directory. The external ccache cache is preserved."
        ),
    )

    parser.add_argument(
        "--build-type",
        default=DEFAULT_BUILD_TYPE,
        metavar="TYPE",
        help=f"CMake build type (default: {DEFAULT_BUILD_TYPE}).",
    )

    parser.add_argument(
        "--rebuild-workspace",
        action="store_true",
        help=(
            "Replace the workspace from verified upstream and replay "
            "previously enabled features."
        ),
    )

    parser.add_argument(
        "-y",
        "--yes",
        action="store_true",
        help="Skip confirmation for destructive workspace rebuilds.",
    )

    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Display the resolved plan without modifying files.",
    )

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """
    Parse standalone arguments and execute the installer.

    Input:
        argv: Optional argument sequence. None uses process arguments.

    Output:
        Process-style exit code.

    Failures:
        argparse reports malformed arguments and exits normally.

    Side effects:
        Executes the selected installer workflow.
    """
    parser = _build_parser()
    arguments = parser.parse_args(argv)

    options = InstallOptions(
        workspace=arguments.workspace,
        config_path=arguments.config_path,
        only=tuple(arguments.only),
        feature_ids=tuple(arguments.feature_ids),
        all_features=arguments.all_features,
        no_features=arguments.no_features,
        build=arguments.build,
        clean_build=arguments.clean_build,
        build_type=arguments.build_type,
        rebuild_workspace=arguments.rebuild_workspace,
        yes=arguments.yes,
        dry_run=arguments.dry_run,
    )

    return run(options)


if __name__ == "__main__":
    raise SystemExit(main())
