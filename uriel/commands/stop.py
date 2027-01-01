

from __future__ import annotations

import argparse
import json
import os
import signal
import sys
import time

from pathlib import Path
from typing import Sequence

from uriel.core.config import ConfigError, load_config
from uriel.core.paths import (
    PathsError,
    UrielPaths,
    resolve_paths,
    workspace_paths,
)


PROCESS_RECORD = "quickshell.json"
STOP_TIMEOUT_SECONDS = 5.0
STOP_POLL_INTERVAL_SECONDS = 0.1


class StopError(RuntimeError):
    """A managed Quickshell process could not be stopped safely."""


def _load_paths(
    config_path: Path | None,
) -> UrielPaths:
    """
    Load Uriel configuration and resolve managed storage paths.

    Input:
        config_path: Optional alternate Uriel TOML configuration path.

    Output:
        Canonical UrielPaths instance.

    Failures:
        Propagates ConfigError and PathsError.

    Side effects:
        Reads configuration and filesystem metadata only.
    """
    config = load_config(config_path) if config_path else load_config()
    return resolve_paths(
        config,
        config_path=config_path if config_path else config.config_file,
    )


def _read_process_record(record_path: Path) -> dict | None:
    """
    Read and validate a workspace's Quickshell process record.

    Input:
        record_path: Per-workspace process record path.

    Output:
        Validated process record, or None if absent.

    Failures:
        Raises StopError for symlinks, malformed records, or filesystem errors.

    Side effects:
        Reads the process record.
    """
    if record_path.is_symlink():
        raise StopError(
            f"Process record must not be a symlink: {record_path}"
        )

    if not record_path.exists():
        return None

    try:
        record = json.loads(record_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise StopError(
            f"Could not read process record {record_path}: {exc}"
        ) from exc

    if not isinstance(record, dict):
        raise StopError(f"Invalid process record: {record_path}")

    pid = record.get("pid")
    shell_path = record.get("shell")

    if (
        not isinstance(pid, int)
        or isinstance(pid, bool)
        or pid <= 1
        or not isinstance(shell_path, str)
        or not shell_path
    ):
        raise StopError(f"Invalid process record fields: {record_path}")

    return record


def _process_matches(pid: int, shell_path: Path) -> bool:
    """
    Verify that a PID belongs to the expected Quickshell workspace.

    Inputs:
        pid: Operating-system process identifier.
        shell_path: Canonical shell.qml path expected in process arguments.

    Output:
        True if the process matches; False if absent or unrelated.

    Failures:
        Raises StopError if Linux process metadata cannot be inspected.

    Side effects:
        Reads Linux /proc process metadata.
    """
    command_line = Path("/proc") / str(pid) / "cmdline"

    try:
        arguments = command_line.read_bytes().split(b"\0")
    except FileNotFoundError:
        return False
    except OSError as exc:
        raise StopError(
            f"Could not inspect process {pid}: {exc}"
        ) from exc

    decoded_arguments = [
        os.fsdecode(argument)
        for argument in arguments
        if argument
    ]

    if not decoded_arguments:
        return False

    return (
        Path(decoded_arguments[0]).name == "qs"
        and str(shell_path) in decoded_arguments[1:]
    )


def _remove_process_record(record_path: Path) -> None:
    """
    Remove a process record after its process is no longer managed.

    Input:
        record_path: Per-workspace process record path.

    Output:
        None.

    Failures:
        Raises StopError if the record cannot be removed.

    Side effects:
        Deletes the process record.
    """
    try:
        record_path.unlink(missing_ok=True)
    except OSError as exc:
        raise StopError(
            f"Could not remove process record {record_path}: {exc}"
        ) from exc


def _stop_workspace(paths: dict[str, Path]) -> bool:
    """
    Stop the Quickshell process recorded for one workspace.

    Input:
        paths: Canonical workspace path mapping.

    Output:
        True if a recorded process was signalled; False if none was running.

    Failures:
        Raises StopError for invalid records, unrelated PID reuse,
        permission failures, or timeout.

    Side effects:
        Sends SIGTERM and removes stale or completed process records.
    """
    record_path = paths["state"] / PROCESS_RECORD
    record = _read_process_record(record_path)

    if record is None:
        return False

    pid = record["pid"]
    shell_path = Path(record["shell"])

    if not _process_matches(pid, shell_path):
        _remove_process_record(record_path)
        return False

    # Recheck immediately before signalling to reduce PID-reuse risk.
    if not _process_matches(pid, shell_path):
        _remove_process_record(record_path)
        return False

    try:
        os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        _remove_process_record(record_path)
        return False
    except PermissionError as exc:
        raise StopError(
            f"Permission denied while stopping workspace process {pid}."
        ) from exc
    except OSError as exc:
        raise StopError(
            f"Could not signal workspace process {pid}: {exc}"
        ) from exc

    deadline = time.monotonic() + STOP_TIMEOUT_SECONDS

    while time.monotonic() < deadline:
        if not _process_matches(pid, shell_path):
            _remove_process_record(record_path)
            return True

        time.sleep(STOP_POLL_INTERVAL_SECONDS)

    raise StopError(
        f"Workspace process {pid} did not exit within "
        f"{STOP_TIMEOUT_SECONDS:g} seconds. Its process record was preserved."
    )


def _stop_all(resolved: UrielPaths) -> int:
    """
    Stop all workspaces with Uriel-managed process records.

    Input:
        resolved: Canonical Uriel storage paths.

    Output:
        Zero if all stop operations succeeded, otherwise one.

    Failures:
        Reports workspace-specific StopError failures and continues.

    Side effects:
        Reads workspace state directories and signals matching processes.
    """
    storage_root = resolved.targets

    if storage_root.is_symlink():
        raise StopError(
            f"Workspace state root must not be a symlink: {storage_root}"
        )

    if not storage_root.exists():
        print("No Uriel-managed workspace processes found.")
        return 0

    if not storage_root.is_dir():
        raise StopError(
            f"Workspace state root is not a directory: {storage_root}"
        )

    try:
        entries = sorted(storage_root.iterdir())
    except OSError as exc:
        raise StopError(
            f"Could not inspect workspace state root: {exc}"
        ) from exc

    failures = 0
    stopped = 0

    for entry in entries:
        if entry.is_symlink():
            raise StopError(
                f"Workspace state entry must not be a symlink: {entry}"
            )

        if not entry.is_dir():
            continue

        paths = workspace_paths(entry.name, paths=resolved)

        try:
            if _stop_workspace(paths):
                print(f"Stopped workspace '{entry.name}'.")
                stopped += 1
        except StopError as exc:
            print(f"Could not stop '{entry.name}': {exc}", file=sys.stderr)
            failures += 1

    if stopped == 0 and failures == 0:
        print("No Uriel-managed workspace processes are running.")

    return 1 if failures else 0


def run(
    workspace: str | None = None,
    *,
    config_path: Path | None = None,
    all_workspaces: bool = False,
) -> int:
    """
    Stop one managed workspace or all Uriel-managed workspaces.

    Inputs:
        workspace: Managed workspace name, or None for configured default.
        config_path: Optional alternate Uriel TOML configuration path.
        all_workspaces: Stop every workspace with a Uriel process record.

    Output:
        Process-style exit code.

    Failures:
        Returns 1 for configuration, path, or process-management failures.

    Side effects:
        Sends SIGTERM to verified Uriel-managed Quickshell processes.
    """
    try:
        resolved = _load_paths(config_path)

        if all_workspaces:
            return _stop_all(resolved)

        paths = workspace_paths(workspace, paths=resolved)

        if _stop_workspace(paths):
            print(f"Stopped workspace '{paths['name']}'.")
        else:
            print(f"Workspace '{paths['name']}' is not running.")

        return 0

    except (ConfigError, PathsError, StopError) as exc:
        print(f"\nStop failed: {exc}", file=sys.stderr)
        return 1


def _build_parser() -> argparse.ArgumentParser:
    """Construct the standalone stop command parser."""
    parser = argparse.ArgumentParser(
        prog="uriel stop",
        description="Stop one or all Uriel-managed Quickshell workspaces.",
    )

    target = parser.add_mutually_exclusive_group()
    target.add_argument(
        "-w",
        "--workspace",
        help="Managed workspace name. Defaults to the configured workspace.",
    )
    target.add_argument(
        "--all",
        dest="all_workspaces",
        action="store_true",
        help="Stop all Uriel-managed workspace instances.",
    )

    parser.add_argument(
        "--config",
        dest="config_path",
        type=Path,
        help="Use an alternate Uriel TOML configuration file.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Parse arguments and execute the stop command."""
    parser = _build_parser()
    arguments = parser.parse_args(argv)

    return run(
        arguments.workspace,
        config_path=arguments.config_path,
        all_workspaces=arguments.all_workspaces,
    )


if __name__ == "__main__":
    raise SystemExit(main())
