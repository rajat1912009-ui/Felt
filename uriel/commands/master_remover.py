

from __future__ import annotations

import argparse
import shutil
import sys

from pathlib import Path
from typing import Sequence

from uriel.core.auth import (
    AuthenticationError,
    authenticate_current_user,
)
from uriel.core.cli_manager import (
    CLIManagerError,
    CLIStatus,
    cli_status,
    remove_cli,
)
from uriel.core.config import (
    DEFAULT_CONFIG_PATH,
    ConfigError,
    ensure_config_file,
    load_config,
)
from uriel.core.deployment import (
    DeploymentError,
    DeploymentStatus,
    deployment_status,
    restore_deployment,
)
from uriel.core.paths import (
    PROJECT_ROOT,
    PathsError,
    resolve_paths,
)
from uriel.core.user_config import (
    UserConfigError,
    UserConfigReport,
    inspect_user_config,
    remove_user_config,
)


class MasterRemoverError(RuntimeError):
    """The master Caelestia removal could not be completed safely."""


# ---------------------------------------------------------------------------
# Configuration and path resolution
# ---------------------------------------------------------------------------

def _load_context(
    config_path: Path | None,
) -> tuple[object, object]:
    """
    Load Uriel configuration and resolve canonical paths.

    Inputs:
        config_path: Optional TOML configuration path.

    Outputs:
        Validated UrielConfig and UrielPaths instances.

    Failures:
        Raises ConfigError or PathsError for invalid configuration.

    Side effects:
        Creates the default configuration if it does not exist.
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

    return config, resolved_paths


def _resolve_user_config_paths() -> tuple[Path, Path]:
    """
    Resolve Uriel's managed dotfiles and live configuration directories.

    Inputs:
        None.

    Outputs:
        Source dotfiles directory and live Caelestia configuration directory.

    Failures:
        Raises MasterRemoverError for missing or unsafe source directories.

    Side effects:
        Reads filesystem metadata only.
    """
    source_root = PROJECT_ROOT / "dotfiles"
    destination_root = Path.home() / ".config" / "caelestia"

    if source_root.is_symlink() or not source_root.is_dir():
        raise MasterRemoverError(
            f"Managed dotfiles source is missing or unsafe: {source_root}"
        )

    if destination_root.is_symlink():
        raise MasterRemoverError(
            f"Caelestia configuration directory cannot be a symlink: "
            f"{destination_root}"
        )

    return source_root, destination_root


# ---------------------------------------------------------------------------
# Deployment validation
# ---------------------------------------------------------------------------

def _validate_backup(
    status: DeploymentStatus,
) -> None:
    """
    Validate the previous deployment before permitting restoration.

    Inputs:
        status: DeploymentStatus from deployment_status().

    Outputs:
        None.

    Failures:
        Raises MasterRemoverError if the backup is missing or incomplete.

    Side effects:
        Reads filesystem metadata only.
    """
    if not status.backed_up:
        raise MasterRemoverError(
            "No previous deployment backup exists."
        )

    backup = status.backup
    shell_entry = backup / "shell.qml"

    if backup.is_symlink() or not backup.is_dir():
        raise MasterRemoverError(
            f"Deployment backup is not a safe directory: {backup}"
        )

    if shell_entry.is_symlink() or not shell_entry.is_file():
        raise MasterRemoverError(
            "The existing deployment backup is invalid. "
            f"Missing or unsafe shell.qml: {shell_entry}. "
            "Removal is refused, including with --no-backup."
        )


# ---------------------------------------------------------------------------
# CLI validation
# ---------------------------------------------------------------------------

def _validate_cli(
    cli_state: CLIStatus,
) -> None:
    """
    Ensure the managed CLI installation can be removed safely.

    Inputs:
        cli_state: Read-only CLI status report.

    Outputs:
        None.

    Failures:
        Raises MasterRemoverError if installed files are modified or invalid.

    Side effects:
        None.
    """
    if not cli_state.installed:
        return

    if not cli_state.files_valid:
        raise MasterRemoverError(
            "The local Caelestia CLI installation failed ownership "
            "verification. Refusing to remove potentially modified files.\n"
            f"{cli_state.detail or ''}"
        )


# ---------------------------------------------------------------------------
# Preview and confirmation
# ---------------------------------------------------------------------------

def _print_preview(
    deployment: DeploymentStatus,
    config_report: UserConfigReport,
    cli_state: CLIStatus,
    *,
    no_backup: bool,
) -> None:
    """
    Display the complete master removal plan.

    Inputs:
        deployment: Current live deployment status.
        config_report: Managed configuration inspection report.
        cli_state: Local CLI installation status.
        no_backup: Whether removal without a backup was explicitly allowed.

    Outputs:
        None.

    Failures:
        None.

    Side effects:
        Writes the removal plan to stdout.
    """
    print("\n=== Master Removal Preview ===")

    print(f"Live shell:       {deployment.destination}")
    print(f"Deployment:       {'present' if deployment.deployed else 'absent'}")
    print(f"Backup:           {deployment.backup}")
    print(f"Valid backup:     {'yes' if deployment.backed_up else 'no'}")

    if deployment.backed_up:
        print("Shell action:     Restore previous deployment")
    elif no_backup:
        print("Shell action:     Remove without restoration")
    else:
        print("Shell action:     Refused")

    print("\nManaged configuration:")

    for entry in config_report.entries:
        if entry.status == "linked":
            action = "remove managed symlink"
        elif entry.status == "missing":
            action = "already absent"
        else:
            action = "preserve conflicting file/link"

        print(f"  {entry.name}: {action}")

    print("\nLocal Caelestia CLI:")

    if cli_state.installed:
        print("  Installation:    verified")
        print(f"  Commit:          {cli_state.installed_commit}")
        print(f"  Executable:      {cli_state.executable}")
        print("  Action:          remove managed installation")
    else:
        print("  Installation:    not managed by Uriel")
        print("  Action:          skip")

    print("\nPreserved Uriel resources:")
    print("  - Upstream checkout")
    print("  - Workspace source")
    print("  - Build caches and ccache")
    print("  - CLI source checkout")
    print("  - Uriel configuration and state")


def _confirm_removal() -> bool:
    """
    Require explicit interactive confirmation.

    Inputs:
        None.

    Outputs:
        True only when the user explicitly confirms.

    Failures:
        Raises MasterRemoverError if interactive input is unavailable.

    Side effects:
        Reads from stdin.
    """
    print(
        "\nThis operation will remove the managed live Caelestia "
        "deployment components."
    )

    try:
        answer = input("Proceed with master removal? [y/N]: ")
    except EOFError as exc:
        raise MasterRemoverError(
            "Cannot perform master removal without interactive confirmation."
        ) from exc

    return answer.strip().lower() in {"y", "yes"}


# ---------------------------------------------------------------------------
# Removal operations
# ---------------------------------------------------------------------------

def _remove_managed_configuration(
    source_root: Path,
    destination_root: Path,
) -> UserConfigReport:
    """
    Remove Uriel-owned Lua configuration links.

    Inputs:
        source_root: Curated dotfiles directory.
        destination_root: Live Caelestia configuration directory.

    Outputs:
        UserConfigReport describing the remaining entries.

    Failures:
        Raises UserConfigError if inspection or removal fails.

    Side effects:
        Removes only symlinks pointing to the managed source files.
        Preserves regular files and unrelated symlinks.
    """
    print("\n=== Removing Managed Configuration Links ===")

    report = remove_user_config(
        source_root,
        destination_root,
    )

    print(f"Removed links: {len(report.missing)}")

    if report.conflicts:
        print("Preserved conflicting entries:")

        for entry in report.conflicts:
            print(f"  {entry.destination}")

    return report


def _remove_managed_cli(
    config,
    resolved_paths,
    cli_state: CLIStatus,
) -> tuple[Path, ...]:
    """
    Remove the verified local Caelestia CLI installation.

    Inputs:
        config: Validated UrielConfig.
        resolved_paths: Canonical UrielPaths.
        cli_state: Previously verified CLI status.

    Outputs:
        Tuple of removed installation paths.

    Failures:
        Raises CLIManagerError if ownership or file integrity checks fail.

    Side effects:
        Removes manifest-owned files and their ownership manifest.
        Retains CLI source and build directories.
    """
    if not cli_state.installed:
        print("\n=== Local Caelestia CLI ===")
        print("No managed CLI installation found. Skipping.")
        return ()

    print("\n=== Removing Local Caelestia CLI ===")

    removed_paths = remove_cli(
        config,
        resolved_paths,
    )

    for removed_path in removed_paths:
        print(f"Removed: {removed_path}")

    return removed_paths


def _remove_live_shell(
    deployment: DeploymentStatus,
    *,
    no_backup: bool,
) -> Path | None:
    """
    Restore the previous deployment or remove the live shell explicitly.

    Inputs:
        deployment: Previously inspected deployment status.
        no_backup: Explicit permission to remove without restoration.

    Outputs:
        Restored destination, removed destination, or None if absent.

    Failures:
        Raises DeploymentError or MasterRemoverError for unsafe operations.

    Side effects:
        Either consumes the previous backup through restore_deployment()
        or permanently removes the live deployment directory.
    """
    if deployment.backed_up:
        print("\n=== Restoring Previous Deployment ===")

        restored = restore_deployment(
            deployment.destination,
            backup=deployment.backup,
        )

        print(f"Restored: {restored}")
        return restored

    if not no_backup:
        raise MasterRemoverError(
            "No valid deployment backup exists. "
            "Removal requires --no-backup."
        )

    if not deployment.deployed:
        print("\nNo live deployment exists. Nothing to remove.")
        return None

    destination = deployment.destination

    # Recheck immediately before deletion to avoid following a replacement
    # symlink introduced after the initial deployment inspection.
    if destination.is_symlink() or not destination.is_dir():
        raise MasterRemoverError(
            f"Live deployment changed or became unsafe: {destination}"
        )

    print("\n=== Removing Live Deployment Without Restoration ===")

    try:
        shutil.rmtree(destination)
    except OSError as exc:
        raise DeploymentError(
            f"Could not remove live deployment {destination}: {exc}"
        ) from exc

    print(f"Removed: {destination}")
    return None


# ---------------------------------------------------------------------------
# Public command
# ---------------------------------------------------------------------------

def run(
    *,
    config_path: Path | None = None,
    no_backup: bool = False,
) -> int:
    """
    Execute the complete master removal workflow.

    Inputs:
        config_path: Optional Uriel TOML configuration path.
        no_backup: Permit removal when no deployment backup exists.

    Outputs:
        Process-style exit code.

    Failures:
        Returns 1 for configuration, authentication, ownership,
        deployment, or filesystem failures.
        Returns 130 for interruption.

    Side effects:
        Authenticates the current user, removes managed configuration links
        and CLI files, then restores or removes the live shell.
        Retains Uriel workspaces, upstream, build caches, and state.
    """
    try:
        config, resolved_paths = _load_context(config_path)

        destination = resolved_paths.shell_config

        deployment = deployment_status(destination)

        if deployment.backed_up:
            _validate_backup(deployment)
        elif not no_backup:
            raise MasterRemoverError(
                "No previous deployment backup exists. "
                "Refusing removal. Use --no-backup to explicitly "
                "permit removal without restoration."
            )

        source_root, config_root = _resolve_user_config_paths()

        config_report = inspect_user_config(
            source_root,
            config_root,
        )

        cli_state = cli_status(
            config,
            resolved_paths,
        )

        _validate_cli(cli_state)

        _print_preview(
            deployment,
            config_report,
            cli_state,
            no_backup=no_backup,
        )

        if not _confirm_removal():
            print("\nMaster removal cancelled.")
            return 0

        print("\n=== User Authentication ===")
        authenticate_current_user()

        # Remove secondary managed components first. The live shell remains
        # in place until their ownership-checked removal has completed.
        _remove_managed_cli(
            config,
            resolved_paths,
            cli_state,
        )

        remaining_config = _remove_managed_configuration(
            source_root,
            config_root,
        )

        # Deployment restoration/removal is deliberately last. If it fails,
        # the deployment manager retains its own rollback guarantees.
        _remove_live_shell(
            deployment,
            no_backup=no_backup,
        )

        print("\n=== Master Removal Complete ===")

        if deployment.backed_up:
            print("Previous Caelestia deployment restored.")
        elif no_backup:
            print("No previous deployment was restored.")

        print(
            f"Managed configuration links remaining: "
            f"{len(remaining_config.linked)}"
        )

        if remaining_config.conflicts:
            print(
                f"Preserved conflicting configuration entries: "
                f"{len(remaining_config.conflicts)}"
            )

        print("\nRetained:")
        print(f"  Uriel upstream: {resolved_paths.upstream}")
        print(f"  Workspaces:     {resolved_paths.workspaces}")
        print(f"  Build caches:   {resolved_paths.builds}")
        print(f"  State:          {resolved_paths.state_root}")

        return 0

    except KeyboardInterrupt:
        print("\nMaster removal interrupted.", file=sys.stderr)
        return 130

    except (
        MasterRemoverError,
        AuthenticationError,
        CLIManagerError,
        ConfigError,
        DeploymentError,
        PathsError,
        UserConfigError,
        OSError,
    ) as exc:
        print(f"\nMaster removal failed: {exc}", file=sys.stderr)
        return 1


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _build_parser() -> argparse.ArgumentParser:
    """
    Construct the master remover argument parser.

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
        prog="uriel master-remove",
        description=(
            "Safely remove the live Caelestia deployment and "
            "Uriel-managed live components."
        ),
    )

    parser.add_argument(
        "--config",
        dest="config_path",
        type=Path,
        help="Use an alternate Uriel TOML configuration file.",
    )

    parser.add_argument(
        "--no-backup",
        action="store_true",
        help=(
            "Permit removal without restoring a previous deployment "
            "when no backup exists."
        ),
    )

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """
    Parse standalone arguments and execute master removal.

    Inputs:
        argv: Optional argument sequence. None uses process arguments.

    Outputs:
        Process-style exit code.

    Failures:
        argparse reports malformed arguments.

    Side effects:
        Executes the master removal workflow.
    """
    parser = _build_parser()
    arguments = parser.parse_args(argv)

    return run(
        config_path=arguments.config_path,
        no_backup=arguments.no_backup,
    )


if __name__ == "__main__":
    raise SystemExit(main())
