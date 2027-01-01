

from __future__ import annotations

import argparse
import sys

from pathlib import Path
from typing import Sequence

from uriel.core.cli_manager import (
    CLIManagerError,
    cli_status,
    install_cli,
    remove_cli,
    update_cli,
    verify_cli,
)
from uriel.core.config import (
    DEFAULT_CONFIG_PATH,
    ConfigError,
    load_config,
)
from uriel.core.paths import (
    PathsError,
    resolve_paths,
)


DEFAULT_BUILD_TYPE = "Release"

VALID_ACTIONS = (
    "install",
    "update",
    "status",
    "verify",
    "remove",
)


def run(
    action: str,
    *,
    config_path: Path | None = None,
    build_type: str = DEFAULT_BUILD_TYPE,
    confirmed: bool = False,
) -> int:
    """
    Execute one Caelestia CLI management operation.

    Input:
        action: install, update, status, verify or remove.
        config_path: Optional Uriel TOML configuration path.
        build_type: CMake build configuration for install/update.
        confirmed: Whether the caller has explicitly confirmed removal.

    Output:
        Process-style exit code.

    Failures:
        Returns 1 for invalid actions, configuration, path or manager errors.

    Side effects:
        Delegates source, build and installation operations to cli_manager.
        Removal prompts unless the caller has already confirmed it.
    """
    if action not in VALID_ACTIONS:
        print(
            f"Unknown CLI manager action: {action}",
            file=sys.stderr,
        )
        return 2

    active_config_path = config_path or DEFAULT_CONFIG_PATH

    try:
        config = load_config(active_config_path)
        paths = resolve_paths(
            config,
            config_path=active_config_path,
        )

        if action == "install":
            result = install_cli(
                config,
                paths,
                build_type=build_type,
            )

            print("Caelestia CLI installed successfully.")
            print(f"  Commit:    {result.commit}")
            print(f"  Executable: {result.executable}")
            print("  Files:")

            for installed_file in result.installed_files:
                print(f"    - {installed_file}")

            return 0

        if action == "update":
            result = update_cli(
                config,
                paths,
                build_type=build_type,
            )

            print("Caelestia CLI updated successfully.")
            print(f"  Commit:     {result.commit}")
            print(f"  Executable: {result.executable}")
            return 0

        if action == "status":
            status = cli_status(config, paths)

            print("=== Caelestia CLI Status ===")
            print(f"Source checkout: {'present' if status.source_exists else 'missing'}")
            print(f"Source commit:   {status.source_commit or 'unavailable'}")
            print(f"Installed:       {'yes' if status.installed else 'no'}")
            print(f"Installed commit: {status.installed_commit or 'unavailable'}")
            print(f"Files valid:     {'yes' if status.files_valid else 'no'}")
            print(f"Executable:      {status.executable}")

            if status.detail:
                print(f"Status:          {status.detail}")

            return 0 if status.installed and status.files_valid else 1

        if action == "verify":
            status = verify_cli(config, paths)

            print("Caelestia CLI verification passed.")
            print(f"  Source commit:    {status.source_commit}")
            print(f"  Installed commit: {status.installed_commit}")
            print(f"  Executable:       {status.executable}")
            return 0

        if action == "remove":
            if not confirmed:
                print(
                    "This removes only unchanged files recorded in "
                    "Uriel's CLI manifest."
                )

                try:
                    answer = input(
                        "Remove the local Caelestia CLI installation? [y/N] "
                    ).strip().lower()
                except (EOFError, KeyboardInterrupt):
                    print("\nRemoval cancelled.")
                    return 1

                if answer not in {"y", "yes"}:
                    print("Removal cancelled.")
                    return 0

            removed_files = remove_cli(config, paths)

            print("Caelestia CLI removed.")
            for removed_file in removed_files:
                print(f"  Removed: {removed_file}")

            print("Source checkout and build cache were retained.")
            return 0

    except (ConfigError, PathsError, CLIManagerError) as exc:
        print(
            f"\nCaelestia CLI manager failed: {exc}",
            file=sys.stderr,
        )
        return 1

    return 1


def _build_parser() -> argparse.ArgumentParser:
    """
    Construct the standalone CLI manager argument parser.

    Input:
        None.

    Output:
        ArgumentParser for CLI management operations.

    Failures:
        None.

    Side effects:
        None.
    """
    parser = argparse.ArgumentParser(
        prog="uriel cli",
        description="Build and manage the local Caelestia CLI installation.",
    )

    parser.add_argument(
        "action",
        choices=VALID_ACTIONS,
        help="CLI management operation.",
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

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """
    Parse standalone arguments and execute the CLI manager.

    Input:
        argv: Optional argument sequence. None uses process arguments.

    Output:
        Process-style exit code.

    Failures:
        Returns 130 for interruption and 2 for parser errors.

    Side effects:
        Executes the selected CLI management operation.
    """
    parser = _build_parser()
    arguments = parser.parse_args(argv)

    return run(
        arguments.action,
        config_path=arguments.config_path,
        build_type=arguments.build_type,
    )


if __name__ == "__main__":
    raise SystemExit(main())
