

from __future__ import annotations

import argparse
import importlib
import sys

from collections.abc import Callable, Sequence
from typing import Any


# ---------------------------------------------------------------------------
# Command Registry
# ---------------------------------------------------------------------------

COMMANDS: dict[str, tuple[str, str]] = {
    "install": ("uriel.commands.installer", "main"),
    "update": ("uriel.commands.updater", "main"),
    "workspace": ("uriel.commands.workspace", "run"),
    "plugin": ("uriel.commands.plugin", "main"),
    "build": ("uriel.commands.build", "main"),
    "start": ("uriel.commands.start", "main"),
    "stop": ("uriel.commands.stop", "main"),
    "cli": ("uriel.commands.cli", "main"),
    "master-install": ("uriel.commands.master_installer", "main"),
    "master-update": ("uriel.commands.master_updater", "main"),
    "master-remove": ("uriel.commands.master_remover", "main"),
    "doctor": ("uriel.commands.doctor", "main"),
    "test": ("uriel.commands.testing", "main"),
}


class CLIError(RuntimeError):
    """The CLI could not resolve or execute a registered command."""


# ---------------------------------------------------------------------------
# Command Loading
# ---------------------------------------------------------------------------

def _load_command(command_name: str) -> Callable[..., int]:
    """
    Load a registered command entry point.

    Inputs:
        command_name: Registered command identifier.

    Outputs:
        Callable command entry point.

    Failures:
        Raises CLIError for unknown commands, import failures, or missing
        entry points.

    Side effects:
        Imports the selected command module.
    """
    registration = COMMANDS.get(command_name)

    if registration is None:
        available = ", ".join(sorted(COMMANDS))
        raise CLIError(
            f"Unknown command '{command_name}'. "
            f"Available commands: {available}"
        )

    module_path, entry_point = registration

    try:
        command_module = importlib.import_module(module_path)
    except ImportError as exc:
        raise CLIError(
            f"Could not load command '{command_name}' "
            f"from '{module_path}': {exc}"
        ) from exc

    command_runner: Any = getattr(command_module, entry_point, None)

    if not callable(command_runner):
        raise CLIError(
            f"Command '{command_name}' does not expose "
            f"a callable '{entry_point}' entry point."
        )

    return command_runner


# ---------------------------------------------------------------------------
# Help
# ---------------------------------------------------------------------------

def _build_parser() -> argparse.ArgumentParser:
    """
    Build the top-level Uriel argument parser.

    Inputs:
        None.

    Outputs:
        Parser containing the registered command choices.

    Failures:
        None.

    Side effects:
        None.
    """
    parser = argparse.ArgumentParser(
        prog="uriel",
        description="Caelestia extension and migration manager.",
    )

    parser.add_argument(
        "command",
        nargs="?",
        choices=sorted(COMMANDS),
        help="Command to execute.",
    )

    return parser


# ---------------------------------------------------------------------------
# Dispatch
# ---------------------------------------------------------------------------

def _dispatch(arguments: Sequence[str]) -> int:
    """
    Dispatch arguments to the registered command entry point.

    Inputs:
        arguments: Command name followed by command-specific arguments.

    Outputs:
        Integer exit code returned by the command.

    Failures:
        Raises CLIError for invalid command registration or return values.

    Side effects:
        Imports and executes the selected command.
    """
    if not arguments:
        _build_parser().print_help()
        return 2

    command_name = arguments[0]

    if command_name in ("-h", "--help"):
        _build_parser().print_help()
        return 0

    command_runner = _load_command(command_name)
    command_arguments = arguments[1:]

    exit_code = command_runner(command_arguments)

    if type(exit_code) is not int:
        raise CLIError(
            f"Command '{command_name}' returned an invalid exit code: "
            f"{type(exit_code).__name__}"
        )

    return exit_code


# ---------------------------------------------------------------------------
# Entry Point
# ---------------------------------------------------------------------------

def main(argv: Sequence[str] | None = None) -> int:
    """
    Execute the Uriel CLI.

    Inputs:
        argv: Optional command-line argument sequence. None uses sys.argv.

    Outputs:
        Integer process exit code.

    Failures:
        Returns 1 for CLI errors, 130 for interruption.

    Side effects:
        Executes the selected command and writes errors to stderr.
    """
    arguments = list(sys.argv[1:] if argv is None else argv)

    try:
        return _dispatch(arguments)

    except KeyboardInterrupt:
        print("\nInterrupted.", file=sys.stderr)
        return 130

    except Exception as exc:
        print(f"\nUriel error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
