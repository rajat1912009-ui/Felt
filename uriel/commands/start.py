

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys

from pathlib import Path
from typing import Sequence

from uriel.core.config import ConfigError, load_config
from uriel.core.ledger import atomic_write
from uriel.core.paths import PathsError, resolve_paths, workspace_paths


PROCESS_RECORD = "quickshell.json"


class StartError(RuntimeError):
    """A workspace could not be launched safely."""


def _load_paths(
    workspace: str | None,
    config_path: Path | None,
) -> dict[str, Path]:
    """
    Resolve configuration and paths for one workspace.

    Inputs:
        workspace: Managed workspace name, or None for the configured default.
        config_path: Optional alternate Uriel TOML configuration path.

    Output:
        Canonical workspace path mapping.

    Failures:
        Propagates ConfigError and PathsError.

    Side effects:
        Reads configuration and filesystem metadata only.
    """
    config = load_config(config_path) if config_path else load_config()
    resolved = resolve_paths(
        config,
        config_path=config_path if config_path else config.config_file,
    )
    return workspace_paths(workspace, paths=resolved)


def _read_process_record(record_path: Path) -> dict | None:
    """
    Read and validate a workspace's Quickshell process record.

    Input:
        record_path: Per-workspace process record path.

    Output:
        Validated record, or None if no record exists.

    Failures:
        Raises StartError for symlinks, malformed records, or filesystem errors.

    Side effects:
        Reads the process record.
    """
    if record_path.is_symlink():
        raise StartError(
            f"Process record must not be a symlink: {record_path}"
        )

    if not record_path.exists():
        return None

    try:
        record = json.loads(record_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise StartError(
            f"Could not read process record {record_path}: {exc}"
        ) from exc

    if not isinstance(record, dict):
        raise StartError(f"Invalid process record: {record_path}")

    pid = record.get("pid")
    shell_path = record.get("shell")

    if (
        not isinstance(pid, int)
        or isinstance(pid, bool)
        or pid <= 1
        or not isinstance(shell_path, str)
        or not shell_path
    ):
        raise StartError(f"Invalid process record fields: {record_path}")

    return record


def _process_matches(pid: int, shell_path: Path) -> bool:
    """
    Check whether a PID belongs to the expected Quickshell workspace.

    Inputs:
        pid: Operating-system process identifier.
        shell_path: Canonical shell.qml path expected in the process arguments.

    Output:
        True if the process matches, False if it does not, or False if absent.

    Failures:
        Raises StartError if process information cannot be inspected.

    Side effects:
        Reads Linux /proc process metadata.
    """
    command_line = Path("/proc") / str(pid) / "cmdline"

    try:
        arguments = command_line.read_bytes().split(b"\0")
    except FileNotFoundError:
        return False
    except OSError as exc:
        raise StartError(
            f"Could not inspect process {pid}: {exc}"
        ) from exc

    decoded_arguments = [
        os.fsdecode(argument)
        for argument in arguments
        if argument
    ]

    if not decoded_arguments:
        return False

    executable_name = Path(decoded_arguments[0]).name

    return (
        executable_name == "qs"
        and str(shell_path) in decoded_arguments[1:]
    )


def _remove_stale_record(record_path: Path) -> None:
    """
    Remove a stale process record.

    Input:
        record_path: Per-workspace process record path.

    Output:
        None.

    Failures:
        Raises StartError if the record cannot be removed.

    Side effects:
        Deletes the stale record.
    """
    try:
        record_path.unlink(missing_ok=True)
    except OSError as exc:
        raise StartError(
            f"Could not remove stale process record {record_path}: {exc}"
        ) from exc


def run(
    workspace: str | None = None,
    *,
    config_path: Path | None = None,
    qs_args: Sequence[str] = (),
) -> int:
    """
    Launch Quickshell for one managed workspace.

    Inputs:
        workspace: Managed workspace name, or None for the configured default.
        config_path: Optional alternate Uriel TOML configuration path.
        qs_args: Additional arguments forwarded to the qs executable.

    Output:
        Process-style exit code.

    Failures:
        Returns 1 for configuration, path, process-record, or launch failures.

    Side effects:
        Creates workspace state storage, launches qs, and writes a PID record.
    """
    try:
        paths = _load_paths(workspace, config_path)
        workspace_dir = paths["workspace"]
        shell_path = workspace_dir / "shell.qml"
        record_path = paths["state"] / PROCESS_RECORD

        if not workspace_dir.is_dir():
            raise StartError(
                f"Workspace does not exist: {workspace_dir}"
            )

        if shell_path.is_symlink() or not shell_path.is_file():
            raise StartError(
                f"Workspace shell.qml is missing or unsafe: {shell_path}"
            )

        shell_path = shell_path.resolve(strict=True)
        record = _read_process_record(record_path)

        if record is not None:
            previous_shell = Path(record["shell"])

            if _process_matches(record["pid"], previous_shell):
                raise StartError(
                    f"Workspace is already running (PID {record['pid']}): "
                    f"{workspace_dir}"
                )

            _remove_stale_record(record_path)

        paths["state"].mkdir(parents=True, exist_ok=True)

        environment = os.environ.copy()
        qml_directory = paths["build_dir"] / "qml"

        if qml_directory.is_dir():
            existing_paths = [
                entry
                for entry in environment.get("QML2_IMPORT_PATH", "").split(os.pathsep)
                if entry
            ]

            qml_path = str(qml_directory.resolve())

            if qml_path not in existing_paths:
                environment["QML2_IMPORT_PATH"] = os.pathsep.join(
                    [qml_path, *existing_paths]
                )

        arguments = list(qs_args)

        if arguments and arguments[0] == "--":
            arguments.pop(0)

        command = [
            "qs",
            "-n",
            "-p",
            str(shell_path),
            *arguments,
        ]

        process = subprocess.Popen(
            command,
            cwd=workspace_dir,
            env=environment,
            start_new_session=True,
        )

        process_record = {
            "schema": 1,
            "pid": process.pid,
            "shell": str(shell_path),
        }

        try:
            atomic_write(
                record_path,
                (
                    json.dumps(process_record, indent=2, sort_keys=True) + "\n"
                ).encode("utf-8"),
                mode=0o600,
            )
        except OSError as exc:
            process.terminate()
            raise StartError(
                f"Could not save process record; launch was terminated: {exc}"
            ) from exc

    except (ConfigError, PathsError, StartError, OSError) as exc:
        print(f"\nStart failed: {exc}", file=sys.stderr)
        return 1

    print(
        f"Started workspace '{paths['name']}' "
        f"(PID {process.pid})."
    )
    return 0


def _build_parser() -> argparse.ArgumentParser:
    """Construct the standalone start command parser."""
    parser = argparse.ArgumentParser(
        prog="uriel start",
        description="Launch a managed workspace with Quickshell.",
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
        "qs_args",
        nargs=argparse.REMAINDER,
        help="Additional arguments forwarded to qs (place them after --).",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Parse arguments and execute the start command."""
    parser = _build_parser()
    arguments = parser.parse_args(argv)

    return run(
        arguments.workspace,
        config_path=arguments.config_path,
        qs_args=arguments.qs_args,
    )


if __name__ == "__main__":
    raise SystemExit(main())
