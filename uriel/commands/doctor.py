

from __future__ import annotations

import argparse
import importlib
import inspect
import sys

from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Sequence


class DoctorError(RuntimeError):
    """A diagnostic operation could not complete."""


@dataclass(frozen=True, slots=True)
class CheckResult:
    """One diagnostic result.

    Inputs:
        name: Stable diagnostic identifier.
        status: pass, fail, or warn.
        detail: Human-readable diagnostic explanation.

    Side effects:
        None.
    """

    name: str
    status: str
    detail: str


API_CONTRACTS: dict[str, dict[str, tuple[str, ...]]] = {
    "uriel.core.config": {
        "ensure_config_file": ("config_path",),
        "load_config": ("config_path",),
    },
    "uriel.core.paths": {
        "resolve_paths": ("config",),
        "workspace_paths": ("name", "paths"),
        "create_storage_directories": ("paths",),
    },
    "uriel.core.upstream": {
        "run_git": (),
        "validate_source": ("source",),
        "file_inventory": ("source",),
        "write_manifest": ("manifest", "target"),
        "verify_existing_source": (
            "source",
            "manifest_file",
            "config",
        ),
        "acquire_upstream": (
            "destination",
            "manifest_file",
            "config",
        ),
        "update_upstream": (
            "destination",
            "manifest_file",
            "config",
        ),
        "reinstall_upstream": (
            "destination",
            "manifest_file",
            "config",
        ),
    },
    "uriel.core.workspace": {
        "prepare_workspace": ("paths", "config"),
        "rebuild_workspace": ("paths", "replay_fn", "config"),
    },
    "uriel.core.plugins": {
        "list_plugins": ("paths", "feature_root"),
        "install_plugin": ("feature_id", "paths", "feature_root"),
        "verify_plugin": ("feature_id", "paths", "feature_root"),
        "remove_plugin": ("feature_id", "paths", "feature_root"),
        "enable_plugin": ("feature_id", "paths", "feature_root"),
        "disable_plugin": ("feature_id", "paths", "feature_root"),
    },
    "uriel.core.builder": {
        "build_workspace": ("workspace", "build_dir"),
    },
    "uriel.core.preflight": {
        "run_preflight": (),
    },
    "uriel.core.archives": {
        "is_feature_archive": ("target",),
        "import_feature_archive": ("archive_path", "feature_root"),
    },
    "uriel.core.deployment": {
        "deployment_status": ("destination",),
        "prepare_deployment": ("source", "destination"),
        "promote_deployment": ("staging", "destination"),
        "restore_deployment": ("destination",),
        "discard_backup": ("destination",),
    },
    "uriel.core.cli_manager": {
        "resolve_cli_paths": ("paths",),
        "install_cli": ("config", "paths"),
        "update_cli": ("config", "paths"),
        "cli_status": ("config", "paths"),
        "verify_cli": ("config", "paths"),
        "remove_cli": ("config", "paths"),
    },
    "uriel.core.user_config": {
        "inspect_user_config": ("source_root", "destination_root"),
        "link_user_config": ("source_root", "destination_root"),
        "remove_user_config": ("source_root", "destination_root"),
    },
    "uriel.core.auth": {
        "authenticate_current_user": (),
    },
    "uriel.core.ledger": {
        "atomic_write": ("path", "data"),
        "decode_ledger": ("data",),
        "empty_ledger": (),
    },
}


CLASS_CONTRACTS: dict[str, dict[str, tuple[str, ...]]] = {
    "uriel.core.integration": {
        "IntegrationContext": (
            "add_file",
            "add_block",
            "replace_text",
            "ensure_shared_file",
            "install",
            "verify",
            "remove",
        ),
    },
}


REQUIRED_COMMANDS = {
    "master-remove",
}


def _record(
    results: list[CheckResult],
    name: str,
    status: str,
    detail: str,
) -> None:
    """Append one normalized diagnostic result.

    Inputs:
        results: Mutable result collection.
        name: Diagnostic identifier.
        status: pass, fail, or warn.
        detail: Explanation.

    Failures:
        Raises ValueError for an unsupported status.

    Side effects:
        Mutates results.
    """
    if status not in {"pass", "fail", "warn"}:
        raise ValueError(f"Unsupported diagnostic status: {status}")

    results.append(CheckResult(name, status, detail))


def _discover_modules(package_root: Path) -> list[str]:
    """Discover importable Python modules beneath the Uriel package.

    Inputs:
        package_root: Filesystem path to the uriel package.

    Outputs:
        Import names ordered from shallowest to deepest.

    Failures:
        Raises DoctorError if the package root is unavailable.

    Side effects:
        Reads package directory entries only.
    """
    if not package_root.is_dir():
        raise DoctorError(f"Uriel package directory is missing: {package_root}")

    discovered = {"uriel"}

    for source_file in package_root.rglob("*.py"):
        if "__pycache__" in source_file.parts:
            continue

        relative_parts = source_file.relative_to(package_root).parts

        if relative_parts[-1] == "__init__.py":
            package_parts = relative_parts[:-1]
        else:
            package_parts = (
                *relative_parts[:-1],
                source_file.stem,
            )

        if not package_parts:
            discovered.add("uriel")
            continue

        discovered.add("uriel." + ".".join(package_parts))

    return sorted(
        discovered,
        key=lambda module_name: (
            module_name.count("."),
            module_name,
        ),
    )


def _check_imports(results: list[CheckResult]) -> dict[str, object]:
    """Import each discovered Uriel module independently.

    Inputs:
        results: Shared diagnostic result collection.

    Outputs:
        Mapping of successfully imported module names to module objects.

    Failures:
        Individual import failures are recorded and do not stop later imports.

    Side effects:
        Imports Python modules and executes their module-level initialization.
    """
    try:
        package = importlib.import_module("uriel")
        package_file = getattr(package, "__file__", None)

        if package_file is None:
            raise DoctorError("The uriel package has no filesystem location.")

        package_root = Path(package_file).resolve().parent
        module_names = _discover_modules(package_root)

    except Exception as exc:
        _record(
            results,
            "package-discovery",
            "fail",
            f"{type(exc).__name__}: {exc}",
        )
        return {}

    imported: dict[str, object] = {}

    for module_name in module_names:
        try:
            imported[module_name] = importlib.import_module(module_name)
        except Exception as exc:
            _record(
                results,
                f"import:{module_name}",
                "fail",
                f"{type(exc).__name__}: {exc}",
            )
        else:
            _record(
                results,
                f"import:{module_name}",
                "pass",
                "Imported successfully.",
            )

    return imported


def _check_function_contracts(
    results: list[CheckResult],
    imported: dict[str, object],
) -> None:
    """Check required core functions and their parameter names.

    Inputs:
        results: Shared diagnostic result collection.
        imported: Successfully imported modules.

    Outputs:
        None.

    Failures:
        Missing functions and incompatible signatures are recorded.

    Side effects:
        Reads Python object metadata only.
    """
    for module_name, functions in API_CONTRACTS.items():
        module = imported.get(module_name)

        if module is None:
            _record(
                results,
                f"api:{module_name}",
                "fail",
                "Module could not be imported; API checks skipped.",
            )
            continue

        for function_name, expected_parameters in functions.items():
            function = getattr(module, function_name, None)
            check_name = f"api:{module_name}.{function_name}"

            if not callable(function):
                _record(
                    results,
                    check_name,
                    "fail",
                    "Required callable is missing.",
                )
                continue

            try:
                signature = inspect.signature(function)
            except (TypeError, ValueError) as exc:
                _record(
                    results,
                    check_name,
                    "fail",
                    f"Could not inspect signature: {exc}",
                )
                continue

            actual_parameters = set(signature.parameters)
            missing_parameters = [
                parameter
                for parameter in expected_parameters
                if parameter not in actual_parameters
            ]

            if missing_parameters:
                _record(
                    results,
                    check_name,
                    "fail",
                    "Missing parameter(s): "
                    + ", ".join(missing_parameters)
                    + f". Actual signature: {signature}",
                )
                continue

            _record(
                results,
                check_name,
                "pass",
                f"Available with signature {signature}.",
            )


def _check_class_contracts(
    results: list[CheckResult],
    imported: dict[str, object],
) -> None:
    """Check required core classes and instance methods.

    Inputs:
        results: Shared diagnostic result collection.
        imported: Successfully imported modules.

    Outputs:
        None.

    Failures:
        Missing classes or methods are recorded.

    Side effects:
        Reads class attributes only. Does not instantiate classes.
    """
    for module_name, classes in CLASS_CONTRACTS.items():
        module = imported.get(module_name)

        if module is None:
            _record(
                results,
                f"class-api:{module_name}",
                "fail",
                "Module could not be imported; class checks skipped.",
            )
            continue

        for class_name, required_methods in classes.items():
            class_type = getattr(module, class_name, None)
            check_name = f"class-api:{module_name}.{class_name}"

            if not inspect.isclass(class_type):
                _record(
                    results,
                    check_name,
                    "fail",
                    "Required class is missing.",
                )
                continue

            missing_methods = [
                method_name
                for method_name in required_methods
                if not callable(getattr(class_type, method_name, None))
            ]

            if missing_methods:
                _record(
                    results,
                    check_name,
                    "fail",
                    "Missing method(s): " + ", ".join(missing_methods),
                )
                continue

            _record(
                results,
                check_name,
                "pass",
                "Required class and methods are available.",
            )


def _check_command_registry(
    results: list[CheckResult],
    imported: dict[str, object],
) -> None:
    """Validate command registrations and their callable entry points.

    Inputs:
        results: Shared diagnostic result collection.
        imported: Successfully imported modules.

    Outputs:
        None.

    Failures:
        Invalid registrations and missing required commands are recorded.

    Side effects:
        Reads the CLI registry and module attributes only.
    """
    cli_module = imported.get("uriel.cli")

    if cli_module is None:
        _record(
            results,
            "command-registry",
            "fail",
            "uriel.cli could not be imported.",
        )
        return

    registry = getattr(cli_module, "COMMANDS", None)

    if not isinstance(registry, dict):
        _record(
            results,
            "command-registry",
            "fail",
            "COMMANDS is missing or is not a dictionary.",
        )
        return

    for required_command in sorted(REQUIRED_COMMANDS):
        if required_command not in registry:
            _record(
                results,
                f"command:{required_command}",
                "fail",
                "Required command is not registered.",
            )

    for command_name, registration in sorted(registry.items()):
        check_name = f"command:{command_name}"

        if (
            not isinstance(registration, tuple)
            or len(registration) != 2
            or not all(isinstance(part, str) for part in registration)
        ):
            _record(
                results,
                check_name,
                "fail",
                "Registration must be a (module_name, entry_point) tuple.",
            )
            continue

        module_name, entry_point = registration
        command_module = imported.get(module_name)

        if command_module is None:
            _record(
                results,
                check_name,
                "fail",
                f"Command module failed to import: {module_name}",
            )
            continue

        command_callable = getattr(command_module, entry_point, None)

        if not callable(command_callable):
            _record(
                results,
                check_name,
                "fail",
                f"Entry point {entry_point!r} is missing or not callable.",
            )
            continue

        _record(
            results,
            check_name,
            "pass",
            f"{module_name}.{entry_point} is callable.",
        )


def _check_configuration(
    results: list[CheckResult],
    config_path: Path | None,
) -> None:
    """Validate an existing Uriel configuration without creating one.

    Inputs:
        results: Shared diagnostic result collection.
        config_path: Explicit config path, or None for the default.

    Outputs:
        None.

    Failures:
        Invalid configuration and path resolution are recorded.

    Side effects:
        Reads configuration and filesystem metadata only.
    """
    try:
        from uriel.core.config import DEFAULT_CONFIG_PATH, load_config
        from uriel.core.paths import resolve_paths, workspace_paths

        selected_path = (
            config_path.expanduser()
            if config_path is not None
            else DEFAULT_CONFIG_PATH
        )

        if not selected_path.exists():
            status = "fail" if config_path is not None else "warn"
            detail = (
                f"Explicit configuration does not exist: {selected_path}"
                if config_path is not None
                else f"No default configuration found at {selected_path}."
            )
            _record(results, "configuration", status, detail)
            return

        config = load_config(selected_path)
        resolved_paths = resolve_paths(
            config,
            config_path=selected_path,
        )
        selected_workspace = workspace_paths(
            None,
            paths=resolved_paths,
        )

    except Exception as exc:
        _record(
            results,
            "configuration",
            "fail",
            f"{type(exc).__name__}: {exc}",
        )
        return

    _record(
        results,
        "configuration",
        "pass",
        f"Loaded and validated {selected_path}.",
    )
    _record(
        results,
        "canonical-paths",
        "pass",
        (
            f"Resolved workspace {selected_workspace['name']!r}: "
            f"{selected_workspace['workspace']}"
        ),
    )


def _check_environment(results: list[CheckResult]) -> None:
    """Run read-only host preflight and report missing dependencies.

    Inputs:
        results: Shared diagnostic result collection.

    Outputs:
        None.

    Failures:
        Preflight exceptions and missing mandatory tools are recorded.

    Side effects:
        Reads operating-system metadata, process metadata, and package state.
        May execute read-only package-manager queries.
    """
    try:
        from uriel.core.preflight import run_preflight

        report = run_preflight()
    except Exception as exc:
        _record(
            results,
            "environment-preflight",
            "fail",
            f"{type(exc).__name__}: {exc}",
        )
        return

    _record(
        results,
        "environment-os",
        "pass" if report.supported_os else "warn",
        f"Detected operating system: {report.os_name}.",
    )

    for tool_name, available in sorted(report.tools.items()):
        _record(
            results,
            f"tool:{tool_name}",
            "pass" if available else "warn",
            "Available." if available else "Not found.",
        )

    if report.errors:
        for index, error_message in enumerate(report.errors, start=1):
            _record(
                results,
                f"preflight-error:{index}",
                "fail",
                error_message,
            )

    if report.missing_runtime:
        _record(
            results,
            "runtime-packages",
            "warn",
            "Missing runtime packages: "
            + ", ".join(report.missing_runtime),
        )
    else:
        _record(
            results,
            "runtime-packages",
            "pass",
            "No missing runtime packages reported.",
        )

    if report.missing_build:
        _record(
            results,
            "build-packages",
            "warn",
            "Missing build packages: "
            + ", ".join(report.missing_build),
        )
    else:
        _record(
            results,
            "build-packages",
            "pass",
            "No missing build packages reported.",
        )

    if not report.tools.get("git", False):
        _record(
            results,
            "mandatory-tool:git",
            "fail",
            "Git is unavailable. Upstream lifecycle operations cannot run.",
        )


def _print_report(results: list[CheckResult]) -> tuple[int, int, int]:
    """Print a grouped diagnostic report.

    Inputs:
        results: Completed diagnostic results.

    Outputs:
        Tuple containing pass, fail, and warning counts.

    Side effects:
        Writes to stdout.
    """
    counts = {
        "pass": 0,
        "fail": 0,
        "warn": 0,
    }

    print("\n=== Uriel Doctor ===")

    for result in results:
        counts[result.status] += 1

        marker = {
            "pass": "PASS",
            "fail": "FAIL",
            "warn": "WARN",
        }[result.status]

        print(f"[{marker}] {result.name}: {result.detail}")

    print("\n=== Diagnostic Summary ===")
    print(f"Passed:   {counts['pass']}")
    print(f"Failed:   {counts['fail']}")
    print(f"Warnings: {counts['warn']}")

    if counts["fail"]:
        print("\nDoctor found issues that need attention.")
    elif counts["warn"]:
        print("\nCore checks passed, but some environment warnings remain.")
    else:
        print("\nAll diagnostic checks passed.")

    return counts["pass"], counts["fail"], counts["warn"]


def run(config_path: Path | None = None) -> int:
    """Execute all read-only Uriel diagnostics.

    Inputs:
        config_path: Optional explicit TOML configuration path.

    Outputs:
        Exit code: 0 when no failures, 1 when failures are reported.

    Failures:
        Individual checks are isolated. One failure does not stop later checks.

    Side effects:
        Imports Uriel modules and runs read-only environment/configuration checks.
        Does not create directories, acquire upstream, build, or authenticate.
    """
    results: list[CheckResult] = []

    imported = _check_imports(results)

    _check_function_contracts(results, imported)
    _check_class_contracts(results, imported)
    _check_command_registry(results, imported)
    _check_configuration(results, config_path)
    _check_environment(results)

    _, failures, _ = _print_report(results)
    return 1 if failures else 0


def _build_parser() -> argparse.ArgumentParser:
    """Construct the standalone doctor parser.

    Inputs:
        None.

    Outputs:
        Configured ArgumentParser.

    Side effects:
        None.
    """
    parser = argparse.ArgumentParser(
        prog="uriel doctor",
        description=(
            "Check Uriel imports, public APIs, command registrations, "
            "configuration, and host prerequisites."
        ),
    )
    parser.add_argument(
        "--config",
        type=Path,
        help="Inspect an alternate Uriel TOML configuration file.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Parse doctor arguments and run diagnostics.

    Inputs:
        argv: Optional command-line argument sequence.

    Outputs:
        Process-style exit code.

    Failures:
        argparse reports invalid arguments.

    Side effects:
        Runs the read-only diagnostic suite.
    """
    parser = _build_parser()
    arguments = parser.parse_args(argv)
    return run(arguments.config)


if __name__ == "__main__":
    raise SystemExit(main())
