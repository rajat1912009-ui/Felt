

from __future__ import annotations

import argparse
import os
import shutil
import sys

from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

from uriel.commands.updater import UpdateOptions, run as run_workspace_update
from uriel.core.auth import AuthenticationError, authenticate_current_user
from uriel.core.cli_manager import CLIManagerError, update_cli
from uriel.core.config import (
    DEFAULT_CONFIG_PATH,
    ConfigError,
    ensure_config_file,
    load_config,
)
from uriel.core.deployment import (
    DeploymentError,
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
    inspect_user_config,
    link_user_config,
)


DEFAULT_BUILD_TYPE = "Release"


class MasterUpdaterError(RuntimeError):
    """The master Caelestia update could not complete safely."""


@dataclass(frozen=True, slots=True)
class MasterUpdateOptions:
    """
    Explicit options for one live Caelestia update.

    Inputs:
        workspace: Managed workspace name, or None for the configured default.
        config_path: Optional Uriel TOML configuration path.
        build_type: CMake build configuration.
        clean_build: Whether to clear the selected workspace build directory.

    Failures:
        Invalid workspace names and empty build types are rejected.

    Side effects:
        None. This dataclass only stores user options.
    """

    workspace: str | None = None
    config_path: Path | None = None
    build_type: str = DEFAULT_BUILD_TYPE
    clean_build: bool = False


def _validate_options(options: MasterUpdateOptions) -> None:
    """
    Validate option values before any update operation.

    Inputs:
        options: Requested master update configuration.

    Output:
        None.

    Failures:
        Raises MasterUpdaterError for invalid values.

    Side effects:
        None.
    """
    if options.workspace is not None and not options.workspace.strip():
        raise MasterUpdaterError("Workspace name cannot be empty.")

    if not options.build_type.strip():
        raise MasterUpdaterError("Build type cannot be empty.")


def _load_context(
    options: MasterUpdateOptions,
) -> tuple[object, object, dict[str, Path]]:
    """
    Load configuration and resolve the selected workspace.

    Inputs:
        options: Master update configuration.

    Output:
        Validated configuration, resolved Uriel paths, and workspace paths.

    Failures:
        Propagates ConfigError and PathsError.

    Side effects:
        May create the default configuration file.
    """
    config_path = options.config_path or DEFAULT_CONFIG_PATH

    ensure_config_file(config_path)
    config = load_config(config_path)

    resolved_paths = resolve_paths(
        config,
        config_path=config_path,
    )

    selected_workspace = workspace_paths(
        options.workspace,
        paths=resolved_paths,
    )

    return config, resolved_paths, selected_workspace


def _resolve_user_config_paths() -> tuple[Path, Path]:
    """
    Resolve the managed Lua configuration source and live destination.

    Inputs:
        None.

    Output:
        Source directory and ~/.config/caelestia destination.

    Failures:
        Raises MasterUpdaterError if the source directory is missing.

    Side effects:
        Reads filesystem metadata.
    """
    source_root = PROJECT_ROOT / "dotfiles"
    destination_root = Path.home() / ".config" / "caelestia"

    if not source_root.is_dir():
        raise MasterUpdaterError(
            f"Managed dotfiles directory does not exist: {source_root}"
        )

    return source_root, destination_root


def _confirm_update() -> bool:
    """
    Require explicit confirmation before changing the live shell.

    Inputs:
        None.

    Output:
        True when the user confirms.

    Failures:
        Raises MasterUpdaterError when interactive input is unavailable.

    Side effects:
        Reads from stdin.
    """
    print(
        "\nThis operation will replace the live Caelestia deployment."
    )
    print(
        "The current deployment will be retained as the rollback backup."
    )

    try:
        answer = input("Continue with master update? [y/N]: ")
    except EOFError as exc:
        raise MasterUpdaterError(
            "Interactive confirmation is unavailable."
        ) from exc

    return answer.strip().lower() in {"y", "yes"}


def _rollback_created_links(
    source_root: Path,
    destination_root: Path,
    created_names: Sequence[str],
) -> list[str]:
    """
    Remove only configuration links created by this update invocation.

    Inputs:
        source_root: Canonical managed dotfiles directory.
        destination_root: Live Caelestia configuration directory.
        created_names: Filenames missing before this invocation.

    Output:
        Descriptions of rollback failures, if any.

    Failures:
        Does not raise for individual unlink failures. Reports them instead.

    Side effects:
        Removes matching symlinks created by this invocation.
    """
    failures: list[str] = []

    for name in reversed(created_names):
        source = source_root / name
        destination = destination_root / name

        try:
            if not destination.is_symlink():
                continue

            target = Path(os.readlink(destination))

            if not target.is_absolute():
                target = destination.parent / target

            if target.resolve(strict=False) != source.resolve(strict=True):
                continue

            destination.unlink()

        except (OSError, RuntimeError) as exc:
            failures.append(f"{destination}: {exc}")

    return failures


def _stage_updated_shell(
    workspace: dict[str, Path],
    destination: Path,
) -> Path:
    """
    Prepare a complete live-deployment staging copy.

    Inputs:
        workspace: Resolved workspace paths.
        destination: Live Caelestia shell directory.

    Output:
        Prepared sibling staging directory.

    Failures:
        Propagates DeploymentError.

    Side effects:
        Copies the updated workspace into a staging directory.
        Does not modify the live deployment.
    """
    source = workspace["workspace"]

    print("\n=== Preparing Live Deployment ===")
    print(f"Source:      {source}")
    print(f"Destination: {destination}")

    staging = prepare_deployment(source, destination)

    print(f"Staging:     {staging}")
    return staging


def _install_live_update(
    *,
    config,
    resolved_paths,
    source_root: Path,
    destination_root: Path,
    staging: Path,
    destination: Path,
) -> None:
    """
    Apply the authenticated live update.

    Inputs:
        config: Validated Uriel configuration.
        resolved_paths: Canonical Uriel storage paths.
        source_root: Managed Lua configuration source.
        destination_root: Live Lua configuration destination.
        staging: Prepared shell deployment.
        destination: Live shell deployment.

    Output:
        None.

    Failures:
        Propagates authentication, CLI, user-config, and deployment errors.

    Side effects:
        Creates missing managed config links, updates the local Caelestia
        CLI, and promotes the prepared shell deployment.
    """
    authenticate_current_user()

    initial_report = inspect_user_config(
        source_root,
        destination_root,
    )

    if initial_report.conflicts:
        conflicting_names = ", ".join(
            entry.name for entry in initial_report.conflicts
        )
        raise MasterUpdaterError(
            "User configuration conflicts appeared before deployment: "
            f"{conflicting_names}"
        )

    created_names = tuple(
        entry.name for entry in initial_report.missing
    )

    try:
        print("\n=== Updating User Configuration Links ===")

        link_user_config(
            source_root,
            destination_root,
        )

        print("\n=== Updating Local Caelestia CLI ===")

        update_cli(
            config,
            resolved_paths,
        )

        print("\n=== Promoting Live Shell ===")

        deployment = promote_deployment(
            staging,
            destination,
        )

        print(f"Live deployment: {deployment.destination}")
        print(f"Rollback backup: {deployment.backup}")

        if deployment.retired_backup is not None:
            print(
                "Previous backup retained at: "
                f"{deployment.retired_backup}"
            )

    except (
        CLIManagerError,
        UserConfigError,
        DeploymentError,
        OSError,
    ) as exc:
        rollback_failures = _rollback_created_links(
            source_root,
            destination_root,
            created_names,
        )

        if rollback_failures:
            detail = "; ".join(rollback_failures)
            raise MasterUpdaterError(
                f"Live update failed: {exc}. "
                f"Configuration-link rollback also failed: {detail}"
            ) from exc

        raise


def _run_update(options: MasterUpdateOptions) -> int:
    """
    Execute the complete master update workflow.

    Inputs:
        options: Validated master update configuration.

    Output:
        Process-style exit code.

    Failures:
        Returns 1 when workspace updating or live deployment fails.

    Side effects:
        Updates upstream and the selected workspace, builds it, stages the
        shell, authenticates, updates managed live components, and promotes
        the deployment.
    """
    config, resolved_paths, workspace = _load_context(options)

    destination = resolved_paths.shell_config

    status = deployment_status(destination)

    if not status.deployed:
        raise MasterUpdaterError(
            f"No live Caelestia deployment exists at {destination}. "
            "Run the master installer first."
        )

    source_root, destination_root = _resolve_user_config_paths()

    config_report = inspect_user_config(
        source_root,
        destination_root,
    )

    if config_report.conflicts:
        conflicting_names = ", ".join(
            entry.name for entry in config_report.conflicts
        )
        raise MasterUpdaterError(
            "User configuration conflicts detected: "
            f"{conflicting_names}. Resolve them before updating."
        )

    print("\n=== Master Update Plan ===")
    print(f"Workspace:       {workspace['name']}")
    print(f"Upstream:        {workspace['upstream']}")
    print(f"Workspace source:{workspace['workspace']}")
    print(f"Build directory: {workspace['build_dir']}")
    print(f"Live shell:      {destination}")
    print(f"Rollback backup: {status.backup}")
    print(f"Build type:      {options.build_type}")
    print(f"Clean build:     {'yes' if options.clean_build else 'no'}")

    print("\n=== Updating Workspace ===")

    workspace_result = run_workspace_update(
        UpdateOptions(
            workspace=options.workspace,
            config_path=options.config_path,
            build=True,
            clean_build=options.clean_build,
            build_type=options.build_type,
        )
    )

    if workspace_result != 0:
        raise MasterUpdaterError(
            "Workspace update failed. Live deployment was not modified."
        )

    staging = _stage_updated_shell(
        workspace,
        destination,
    )

    try:
        print("\n=== Live Update Preview ===")
        print(f"Updated source: {workspace['workspace']}")
        print(f"Live target:    {destination}")
        print(f"Backup target:  {status.backup}")
        print(
            "Config links to create: "
            + (
                ", ".join(entry.name for entry in config_report.missing)
                if config_report.missing
                else "none"
            )
        )

        if not _confirm_update():
            print("\nMaster update cancelled.")
            return 0

        print("\n=== Authenticating ===")

        _install_live_update(
            config=config,
            resolved_paths=resolved_paths,
            source_root=source_root,
            destination_root=destination_root,
            staging=staging,
            destination=destination,
        )

    finally:
        if staging.exists() and staging.is_dir() and not staging.is_symlink():
            shutil.rmtree(staging, ignore_errors=True)

    print("\n=== Master Update Complete ===")
    print(f"Live shell: {destination}")
    print(f"Backup:     {status.backup}")

    return 0


def run(options: MasterUpdateOptions) -> int:
    """
    Public programmatic entry point for master update.

    Inputs:
        options: Explicit master update options.

    Output:
        Process-style exit code.

    Failures:
        Expected operational failures are printed and return 1.
        Programming errors are not silently swallowed.

    Side effects:
        Executes the complete master update workflow.
    """
    try:
        _validate_options(options)
        return _run_update(options)

    except (
        MasterUpdaterError,
        AuthenticationError,
        ConfigError,
        PathsError,
        DeploymentError,
        UserConfigError,
        CLIManagerError,
        OSError,
    ) as exc:
        print(f"\nMaster update failed: {exc}", file=sys.stderr)
        return 1


def _build_parser() -> argparse.ArgumentParser:
    """
    Construct the standalone master updater parser.

    Inputs:
        None.

    Output:
        Configured argparse parser.

    Failures:
        None.

    Side effects:
        None.
    """
    parser = argparse.ArgumentParser(
        prog="uriel master update",
        description=(
            "Update upstream Caelestia, rebuild the selected workspace, "
            "and safely promote it to the live deployment."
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
        "--build-type",
        default=DEFAULT_BUILD_TYPE,
        metavar="TYPE",
        help=f"CMake build configuration (default: {DEFAULT_BUILD_TYPE}).",
    )

    parser.add_argument(
        "--clean-build",
        action="store_true",
        help=(
            "Clear the selected workspace build directory before compiling. "
            "The external ccache cache is preserved."
        ),
    )

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """
    Parse arguments and execute master update.

    Inputs:
        argv: Optional argument sequence. None uses process arguments.

    Output:
        Process-style exit code.

    Failures:
        argparse reports malformed arguments.

    Side effects:
        Executes the master update workflow.
    """
    parser = _build_parser()
    arguments = parser.parse_args(argv)

    return run(
        MasterUpdateOptions(
            workspace=arguments.workspace,
            config_path=arguments.config_path,
            build_type=arguments.build_type,
            clean_build=arguments.clean_build,
        )
    )


if __name__ == "__main__":
    raise SystemExit(main())
