

from __future__ import annotations

import argparse
import shutil
import sys

from pathlib import Path
from typing import Sequence

from uriel.commands.installer import (
    DEFAULT_BUILD_TYPE,
    InstallOptions,
    run as run_workspace_install,
)
from uriel.core.auth import AuthenticationError, authenticate_current_user
from uriel.core.cli_manager import (
    CLIManagerError,
    CLIResult,
    cli_status,
    install_cli,
)
from uriel.core.config import (
    DEFAULT_CONFIG_PATH,
    ConfigError,
    ensure_config_file,
    load_config,
)
from uriel.core.deployment import (
    DeploymentError,
    DeploymentResult,
    deployment_status,
    prepare_deployment,
    promote_deployment,
)
from uriel.core.paths import (
    PROJECT_ROOT,
    PathsError,
    resolve_paths,
    workspace_paths,
)
from uriel.core.user_config import (
    UserConfigError,
    UserConfigEntry,
    inspect_user_config,
    link_user_config,
)


class MasterInstallerError(RuntimeError):
    """The master installation could not be completed safely."""


# ---------------------------------------------------------------------------
# Configuration and path resolution
# ---------------------------------------------------------------------------

def _load_context(
    config_path: Path | None,
    workspace_name: str | None,
) -> tuple[object, object, dict[str, Path]]:
    """
    Load configuration and resolve the selected workspace.

    Inputs:
        config_path: Optional Uriel TOML path.
        workspace_name: Optional managed workspace identifier.

    Outputs:
        Validated config, canonical UrielPaths, workspace path mapping.

    Failures:
        Raises ConfigError or PathsError for invalid configuration or paths.

    Side effects:
        Creates the default configuration if it is absent.
    """
    selected_config = (
        config_path.expanduser()
        if config_path is not None
        else DEFAULT_CONFIG_PATH
    )

    ensure_config_file(selected_config)
    config = load_config(selected_config)

    resolved_paths = resolve_paths(
        config,
        config_path=selected_config,
    )

    selected_workspace = workspace_paths(
        workspace_name,
        paths=resolved_paths,
    )

    return config, resolved_paths, selected_workspace


def _resolve_user_config_paths(
    resolved_paths: object,
) -> tuple[Path, Path]:
    """
    Resolve the curated source and live Caelestia configuration directories.

    Inputs:
        resolved_paths: Canonical UrielPaths instance.

    Outputs:
        Source dotfiles directory and ~/.config/caelestia destination.

    Failures:
        Raises MasterInstallerError if the source directory is missing
        or unsafe.

    Side effects:
        Reads filesystem metadata only.
    """
    source_root = PROJECT_ROOT / "dotfiles"
    destination_root = Path.home() / ".config" / "caelestia"

    if source_root.is_symlink() or not source_root.is_dir():
        raise MasterInstallerError(
            f"Curated dotfiles directory is missing or unsafe: {source_root}"
        )

    if destination_root.is_symlink():
        raise MasterInstallerError(
            f"Caelestia configuration directory cannot be a symlink: "
            f"{destination_root}"
        )

    return source_root, destination_root


# ---------------------------------------------------------------------------
# Preparation
# ---------------------------------------------------------------------------

def _prepare_workspace(
    workspace_name: str | None,
    config_path: Path | None,
    *,
    feature_ids: tuple[str, ...],
    all_features: bool,
    no_features: bool,
    build_type: str,
    clean_build: bool,
) -> tuple[object, object, dict[str, Path]]:
    """
    Prepare the workspace and compile its Caelestia plugins.

    Inputs:
        workspace_name: Optional managed workspace identifier.
        config_path: Optional Uriel TOML path.
        feature_ids: Explicit feature identifiers.
        all_features: Whether every discovered feature should be installed.
        no_features: Whether feature installation should be skipped.
        build_type: CMake build configuration.
        clean_build: Whether to clean the workspace build cache.

    Outputs:
        Validated config, resolved UrielPaths, workspace path mapping.

    Failures:
        Raises MasterInstallerError if the workspace installer fails.

    Side effects:
        Acquires or verifies upstream, prepares the workspace, installs
        selected features, and builds the selected workspace.
    """
    config, resolved_paths, selected_workspace = _load_context(
        config_path,
        workspace_name,
    )

    options = InstallOptions(
        workspace=workspace_name,
        config_path=(
            config_path.expanduser()
            if config_path is not None
            else DEFAULT_CONFIG_PATH
        ),
        feature_ids=feature_ids,
        all_features=all_features,
        no_features=no_features,
        build=True,
        clean_build=clean_build,
        build_type=build_type,
    )

    print("\n=== Preparing Caelestia Workspace ===")

    exit_code = run_workspace_install(options)

    if exit_code != 0:
        raise MasterInstallerError(
            "Workspace preparation or compilation failed. "
            "The live shell has not been changed."
        )

    return config, resolved_paths, selected_workspace


def _stage_shell(
    source: Path,
    destination: Path,
) -> Path:
    """
    Copy the completed workspace into a sibling deployment staging directory.

    Inputs:
        source: Prepared workspace source directory.
        destination: Configured live shell destination.

    Outputs:
        Prepared staging directory.

    Failures:
        Propagates DeploymentError if staging fails.

    Side effects:
        Creates a staging copy beside the live deployment.
        Does not modify the live deployment.
    """
    print("\n=== Staging Live Shell ===")

    staging = prepare_deployment(
        source,
        destination,
    )

    print(f"Prepared staging directory: {staging}")
    return staging


# ---------------------------------------------------------------------------
# Preview and confirmation
# ---------------------------------------------------------------------------

def _print_preview(
    deployment,
    config_report,
    cli_state,
    *,
    workspace: dict[str, Path],
) -> None:
    """
    Display every live destination affected by master installation.

    Inputs:
        deployment: DeploymentStatus.
        config_report: UserConfigReport.
        cli_state: CLIStatus.
        workspace: Selected workspace paths.

    Outputs:
        None.

    Failures:
        None.

    Side effects:
        Writes the installation preview to stdout.
    """
    print("\n=== Master Installation Preview ===")

    print(f"Workspace:       {workspace['workspace']}")
    print(f"Live shell:      {deployment.destination}")
    print(f"Existing shell:  {'present' if deployment.deployed else 'absent'}")
    print(f"Backup:          {deployment.backup}")
    print(f"Existing backup: {'present' if deployment.backed_up else 'absent'}")

    print("\nManaged configuration links:")

    for entry in config_report.entries:
        print(f"  {entry.name}: {entry.status}")

    print("\nLocal Caelestia CLI:")

    if cli_state.installed and cli_state.files_valid:
        print(f"  Existing installation: valid")
        print(f"  Installed commit:       {cli_state.installed_commit}")
    else:
        print("  Installation:            install or repair required")

    print("  Destination:             ~/.local/bin/caelestia")


def _confirm_installation() -> bool:
    """
    Require explicit interactive confirmation for live changes.

    Inputs:
        None.

    Outputs:
        True if the user explicitly confirms.

    Failures:
        Raises MasterInstallerError if interactive input is unavailable.

    Side effects:
        Reads from stdin.
    """
    print(
        "\nThis operation will modify the live Caelestia shell, "
        "managed configuration links, and local CLI installation."
    )

    try:
        answer = input("Proceed with master installation? [y/N]: ")
    except EOFError as exc:
        raise MasterInstallerError(
            "Cannot confirm master installation without interactive input."
        ) from exc

    return answer.strip().lower() in {"y", "yes"}


# ---------------------------------------------------------------------------
# Configuration link rollback
# ---------------------------------------------------------------------------

def _rollback_created_links(
    entries: Sequence[UserConfigEntry],
) -> list[str]:
    """
    Remove only links created by this master installation.

    Inputs:
        entries: Entries reported as missing before linking.

    Outputs:
        List of rollback failures.

    Failures:
        Individual unlink failures are returned to the caller.

    Side effects:
        Removes newly created symlinks only when they still point to
        their expected managed source files.
    """
    failures: list[str] = []

    for entry in reversed(entries):
        destination = entry.destination

        try:
            if not destination.is_symlink():
                continue

            if destination.resolve(strict=False) != entry.source.resolve(
                strict=True
            ):
                continue

            destination.unlink()

        except OSError as exc:
            failures.append(f"{destination}: {exc}")

    return failures


# ---------------------------------------------------------------------------
# Live installation
# ---------------------------------------------------------------------------

def _install_live_components(
    config,
    resolved_paths,
    workspace: dict[str, Path],
    staging: Path,
    *,
    destination: Path,
    source_root: Path,
    config_root: Path,
) -> DeploymentResult:
    """
    Authenticate and promote the CLI, configuration links, and shell.

    Inputs:
        config: Validated Uriel configuration.
        resolved_paths: Canonical UrielPaths.
        workspace: Selected workspace mapping.
        staging: Prepared shell staging directory.
        destination: Live shell destination.
        source_root: Curated dotfiles source directory.
        config_root: Live Caelestia configuration directory.

    Outputs:
        DeploymentResult describing the committed shell deployment.

    Failures:
        Raises AuthenticationError, CLIManagerError, UserConfigError,
        or DeploymentError when an operation fails.

    Side effects:
        Authenticates through PAM, installs the local CLI, creates managed
        symlinks, and promotes the shell deployment.
    """
    before_links = inspect_user_config(
        source_root,
        config_root,
    )

    if before_links.conflicts:
        conflicting_names = ", ".join(
            entry.name for entry in before_links.conflicts
        )

        raise MasterInstallerError(
            "Existing user configuration conflicts must be resolved first: "
            f"{conflicting_names}"
        )

    print("\n=== User Authentication ===")
    authenticate_current_user()

    created_links: tuple[UserConfigEntry, ...] = ()

    try:
        print("\n=== Linking Managed Configuration ===")

        link_report = link_user_config(
            source_root,
            config_root,
        )

        created_links = before_links.missing

        print(
            f"Managed links present: "
            f"{len(link_report.linked)}/{len(link_report.entries)}"
        )

        print("\n=== Installing Local Caelestia CLI ===")

        cli_result: CLIResult = install_cli(
            config,
            resolved_paths,
        )

        print(f"CLI commit:  {cli_result.commit}")
        print(f"CLI binary:  {cli_result.executable}")

        print("\n=== Promoting Live Shell ===")

        deployment_result = promote_deployment(
            staging,
            destination,
        )

        print(f"Live shell:  {deployment_result.destination}")

        if deployment_result.previous_deployment_backed_up:
            print(f"Backup:      {deployment_result.backup}")

        if deployment_result.retired_backup is not None:
            print(
                "Previous backup retained at: "
                f"{deployment_result.retired_backup}"
            )

        return deployment_result

    except (
        AuthenticationError,
        CLIManagerError,
        UserConfigError,
        DeploymentError,
        OSError,
    ):
        rollback_failures = _rollback_created_links(created_links)

        if rollback_failures:
            print(
                "\nWARNING: Configuration-link rollback was incomplete:",
                file=sys.stderr,
            )

            for failure in rollback_failures:
                print(f"  {failure}", file=sys.stderr)

        raise


# ---------------------------------------------------------------------------
# Public command
# ---------------------------------------------------------------------------

def run(
    *,
    workspace_name: str | None = None,
    config_path: Path | None = None,
    feature_ids: tuple[str, ...] = (),
    all_features: bool = False,
    no_features: bool = False,
    build_type: str = DEFAULT_BUILD_TYPE,
    clean_build: bool = False,
) -> int:
    """
    Execute the complete master installation workflow.

    Inputs:
        workspace_name: Optional managed workspace identifier.
        config_path: Optional Uriel TOML path.
        feature_ids: Explicit feature identifiers.
        all_features: Whether all discovered features should be installed.
        no_features: Whether feature installation should be skipped.
        build_type: CMake build configuration.
        clean_build: Whether to clean the selected workspace build cache.

    Outputs:
        Process-style exit code.

    Failures:
        Returns 1 for expected configuration, deployment, authentication,
        build, or CLI installation failures.
        Returns 130 for interruption.

    Side effects:
        Prepares and builds the workspace, stages deployment, authenticates,
        installs the local CLI, creates managed links, and promotes the shell.
    """
    staging: Path | None = None

    try:
        if not build_type.strip():
            raise MasterInstallerError("Build type cannot be empty.")

        if all_features and feature_ids:
            raise MasterInstallerError(
                "--all-features cannot be combined with --feature."
            )

        if no_features and (all_features or feature_ids):
            raise MasterInstallerError(
                "--no-features cannot be combined with feature selection."
            )

        config, resolved_paths, workspace = _prepare_workspace(
            workspace_name,
            config_path,
            feature_ids=feature_ids,
            all_features=all_features,
            no_features=no_features,
            build_type=build_type,
            clean_build=clean_build,
        )

        destination = resolved_paths.shell_config

        source_root, config_root = _resolve_user_config_paths(
            resolved_paths,
        )

        deployment = deployment_status(destination)

        config_report = inspect_user_config(
            source_root,
            config_root,
        )

        cli_state = cli_status(
            config,
            resolved_paths,
        )

        if config_report.conflicts:
            conflicting_names = ", ".join(
                entry.name for entry in config_report.conflicts
            )

            raise MasterInstallerError(
                "Managed configuration conflicts detected: "
                f"{conflicting_names}"
            )

        staging = _stage_shell(
            workspace["workspace"],
            destination,
        )

        _print_preview(
            deployment,
            config_report,
            cli_state,
            workspace=workspace,
        )

        if not _confirm_installation():
            raise MasterInstallerError(
                "Master installation cancelled. "
                "The live shell has not been changed."
            )

        _install_live_components(
            config,
            resolved_paths,
            workspace,
            staging,
            destination=destination,
            source_root=source_root,
            config_root=config_root,
        )

        staging = None

        print("\n=== Master Installation Complete ===")
        print(f"Live shell: {destination}")
        print(f"Workspace:  {workspace['workspace']}")
        print(f"CLI:        {Path.home() / '.local' / 'bin' / 'caelestia'}")

        return 0

    except KeyboardInterrupt:
        print("\nMaster installation interrupted.", file=sys.stderr)
        return 130

    except (
        MasterInstallerError,
        AuthenticationError,
        CLIManagerError,
        ConfigError,
        DeploymentError,
        PathsError,
        UserConfigError,
        OSError,
    ) as exc:
        print(f"\nMaster installation failed: {exc}", file=sys.stderr)
        return 1

    finally:
        if staging is not None and staging.exists():
            try:
                shutil.rmtree(staging)
            except OSError as exc:
                print(
                    f"WARNING: Could not remove staging directory "
                    f"{staging}: {exc}",
                    file=sys.stderr,
                )


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _build_parser() -> argparse.ArgumentParser:
    """
    Construct the master installer argument parser.

    Inputs:
        None.

    Outputs:
        Configured argparse parser.

    Failures:
        None.

    Side effects:
        None.
    """
    parser = argparse.ArgumentParser(
        prog="uriel master install",
        description=(
            "Prepare, build, and deploy the managed Caelestia shell."
        ),
    )

    parser.add_argument(
        "-w",
        "--workspace",
        dest="workspace_name",
        help="Managed workspace name. Defaults to the configured workspace.",
    )

    parser.add_argument(
        "--config",
        dest="config_path",
        type=Path,
        help="Use an alternate Uriel TOML configuration file.",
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

    parser.add_argument(
        "--build-type",
        default=DEFAULT_BUILD_TYPE,
        metavar="TYPE",
        help=f"CMake build configuration (default: {DEFAULT_BUILD_TYPE}).",
    )

    parser.add_argument(
        "--clean-build",
        action="store_true",
        help="Remove this workspace's CMake build directory before compiling.",
    )

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """
    Parse master installer arguments and execute the workflow.

    Inputs:
        argv: Optional argument sequence. None uses process arguments.

    Outputs:
        Process-style exit code.

    Failures:
        Returns the code from run().

    Side effects:
        Executes the master installation workflow.
    """
    parser = _build_parser()
    arguments = parser.parse_args(argv)

    return run(
        workspace_name=arguments.workspace_name,
        config_path=arguments.config_path,
        feature_ids=tuple(arguments.feature_ids),
        all_features=arguments.all_features,
        no_features=arguments.no_features,
        build_type=arguments.build_type,
        clean_build=arguments.clean_build,
    )


if __name__ == "__main__":
    raise SystemExit(main())
