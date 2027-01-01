

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Sequence
from unittest.mock import patch


class TestingError(RuntimeError):
    """The test harness could not prepare or execute a test."""


@dataclass(frozen=True, slots=True)
class TestResult:
    """Result of one isolated test operation.

    Inputs:
        name: Stable test identifier.
        passed: Whether the test completed successfully.
        detail: Human-readable result or failure reason.

    Side effects:
        None.
    """

    name: str
    passed: bool
    detail: str


TestFunction = Callable[[], None]


def _assert(condition: bool, message: str) -> None:
    """Raise AssertionError when a test condition is false.

    Inputs:
        condition: Expected condition.
        message: Failure explanation.

    Outputs:
        None.

    Failures:
        Raises AssertionError when condition is false.

    Side effects:
        None.
    """
    if not condition:
        raise AssertionError(message)


def _run_case(
    results: list[TestResult],
    name: str,
    test_function: TestFunction,
) -> None:
    """Execute one test without allowing its failure to stop the suite.

    Inputs:
        results: Mutable result collection.
        name: Test identifier.
        test_function: Zero-argument test callable.

    Outputs:
        None.

    Failures:
        Captures ordinary exceptions and records their context.

    Side effects:
        Executes the supplied test function.
    """
    try:
        test_function()
    except Exception as exc:
        results.append(
            TestResult(
                name=name,
                passed=False,
                detail=f"{type(exc).__name__}: {exc}",
            )
        )
    else:
        results.append(
            TestResult(
                name=name,
                passed=True,
                detail="Completed successfully.",
            )
        )


def _print_results(
    title: str,
    results: Sequence[TestResult],
) -> bool:
    """Print a test report and return its aggregate result.

    Inputs:
        title: Report heading.
        results: Completed test records.

    Outputs:
        True if every test passed.

    Side effects:
        Writes the report to stdout.
    """
    passed = sum(result.passed for result in results)
    failed = len(results) - passed

    print(f"\n=== {title} ===")

    for result in results:
        marker = "PASS" if result.passed else "FAIL"
        print(f"[{marker}] {result.name}: {result.detail}")

    print(f"\nPassed: {passed}/{len(results)}")
    print(f"Failed: {failed}/{len(results)}")

    return failed == 0


# ---------------------------------------------------------------------------
# Integration engine tests
# ---------------------------------------------------------------------------

def _test_exclusive_file_and_block(root: Path) -> None:
    """Test exclusive file ownership and reversible block insertion."""
    workspace = root / "workspace"
    state_root = root / "state"
    workspace.mkdir()

    original_shell = (
        "import qs.modules.background\n"
        "Lock {}\n"
    )
    (workspace / "shell.qml").write_text(original_shell, encoding="utf-8")

    payload = root / "Widget.qml"
    payload.write_text("Item {}\n", encoding="utf-8")

    from uriel.core.integration import IntegrationContext

    context = IntegrationContext(
        workspace,
        "fixture",
        state_home=state_root,
    )
    context.add_file(payload, "modules/fixture/Widget.qml")
    context.add_block(
        "shell.qml",
        key="fixture-import",
        anchor="import qs.modules.background\n",
        body="import qs.modules.fixture\n",
    )
    context.install()

    _assert(
        (workspace / "modules/fixture/Widget.qml").is_file(),
        "Exclusive file was not created.",
    )
    _assert(
        "import qs.modules.fixture" in
        (workspace / "shell.qml").read_text(encoding="utf-8"),
        "Integration block was not inserted.",
    )

    IntegrationContext(
        workspace,
        "fixture",
        state_home=state_root,
    ).verify()

    IntegrationContext(
        workspace,
        "fixture",
        state_home=state_root,
    ).remove()

    _assert(
        not (workspace / "modules/fixture/Widget.qml").exists(),
        "Exclusive file was not removed.",
    )
    _assert(
        (workspace / "shell.qml").read_text(encoding="utf-8")
        == original_shell,
        "Original shell.qml content was not restored.",
    )


def _test_shared_file_ownership(root: Path) -> None:
    """Test shared-file co-ownership and independent contributor removal."""
    workspace = root / "workspace"
    state_root = root / "state"
    workspace.mkdir()

    template = root / "BackgroundPage.qml"
    template.write_text(
        "PageBase {\n    // ANCHOR\n}\n",
        encoding="utf-8",
    )

    from uriel.core.integration import IntegrationContext

    first = IntegrationContext(
        workspace,
        "fixture-a",
        state_home=state_root,
    )
    first.ensure_shared_file(
        template,
        "modules/nexus/BackgroundPage.qml",
    )
    first.add_block(
        "modules/nexus/BackgroundPage.qml",
        key="first-entry",
        anchor="// ANCHOR\n",
        body="    NavRow { text: 'First' }\n",
    )
    first.install()

    second = IntegrationContext(
        workspace,
        "fixture-b",
        state_home=state_root,
    )
    second.ensure_shared_file(
        template,
        "modules/nexus/BackgroundPage.qml",
    )
    second.add_block(
        "modules/nexus/BackgroundPage.qml",
        key="second-entry",
        anchor="// ANCHOR\n",
        body="    NavRow { text: 'Second' }\n",
    )
    second.install()

    shared_file = workspace / "modules/nexus/BackgroundPage.qml"

    IntegrationContext(
        workspace,
        "fixture-a",
        state_home=state_root,
    ).remove()

    content = shared_file.read_text(encoding="utf-8")

    _assert(shared_file.is_file(), "Shared file was deleted prematurely.")
    _assert("First" not in content, "First contribution remains.")
    _assert("Second" in content, "Second contribution was clobbered.")

    IntegrationContext(
        workspace,
        "fixture-b",
        state_home=state_root,
    ).remove()

    _assert(
        not shared_file.exists(),
        "Shared file remained after its final contributor was removed.",
    )


def _test_regex_fallback(root: Path) -> None:
    """Test fallback selection using a regular-expression anchor."""
    workspace = root / "workspace"
    workspace.mkdir()

    target = workspace / "shell.qml"
    target.write_text(
        "    Lock   {\n        id: lock\n    }\n",
        encoding="utf-8",
    )

    from uriel.core.integration import IntegrationContext

    context = IntegrationContext(
        workspace,
        "regex-fixture",
        state_home=root / "state",
    )
    context.add_block(
        "shell.qml",
        key="fixture-host",
        anchor=[
            "MissingAnchor",
            r"Lock\s*\{\s*id:\s*lock\s*\}",
        ],
        body="    Overlay {}\n",
        regex=True,
    )
    context.install()

    _assert(
        "Overlay {}" in target.read_text(encoding="utf-8"),
        "Fallback regex anchor was not applied.",
    )

    context.remove()


def _test_tamper_detection(root: Path) -> None:
    """Ensure externally modified integration blocks cannot be removed."""
    workspace = root / "workspace"
    workspace.mkdir()

    target = workspace / "shell.qml"
    target.write_text("import qs.services\n", encoding="utf-8")

    from uriel.core.integration import IntegrationContext, IntegrationError

    context = IntegrationContext(
        workspace,
        "tamper-fixture",
        state_home=root / "state",
    )
    context.add_block(
        "shell.qml",
        key="fixture-import",
        anchor="import qs.services\n",
        body="import qs.custom\n",
    )
    context.install()

    target.write_text(
        target.read_text(encoding="utf-8").replace(
            "qs.custom",
            "qs.modified",
        ),
        encoding="utf-8",
    )

    removal_failed = False

    try:
        context.remove()
    except IntegrationError:
        removal_failed = True

    _assert(
        removal_failed,
        "Removal accepted an externally modified integration block.",
    )


def _test_replacement_lifecycle(root: Path) -> None:
    """Test multiple reversible replacements and permission preservation."""
    workspace = root / "workspace"
    workspace.mkdir()

    target = workspace / "Wrapper.qml"
    original = (
        "Loader {\n"
        "    active: visibilities.dashboard\n"
        "    property int closeDelay: 0\n"
        "}\n"
    )
    target.write_text(original, encoding="utf-8")
    target.chmod(0o640)

    from uriel.core.integration import IntegrationContext

    context = IntegrationContext(
        workspace,
        "replacement-fixture",
        state_home=root / "state",
    )
    context.replace_text(
        "Wrapper.qml",
        key="fixture.active",
        before="    active: visibilities.dashboard\n",
        after="    active: root.initialized || visibilities.dashboard\n",
    )
    context.replace_text(
        "Wrapper.qml",
        key="fixture.delay",
        before="    property int closeDelay: 0\n",
        after="    property int closeDelay: 250\n",
    )
    context.install()
    context.verify()

    patched = target.read_text(encoding="utf-8")

    _assert(
        "root.initialized || visibilities.dashboard" in patched,
        "First replacement is missing.",
    )
    _assert(
        "closeDelay: 250" in patched,
        "Second replacement is missing.",
    )
    _assert(
        target.stat().st_mode & 0o777 == 0o640,
        "Permissions changed during installation.",
    )

    context.remove()

    _assert(
        target.read_text(encoding="utf-8") == original,
        "Original content was not restored.",
    )
    _assert(
        target.stat().st_mode & 0o777 == 0o640,
        "Permissions changed during removal.",
    )


def _test_replacement_rejection(root: Path) -> None:
    """Test rejection of missing and ambiguous replacement fragments."""
    workspace = root / "workspace"
    workspace.mkdir()

    (workspace / "target.qml").write_text(
        "Item { x: 1 }\nItem { x: 1 }\n",
        encoding="utf-8",
    )

    from uriel.core.integration import IntegrationContext, IntegrationError

    context = IntegrationContext(
        workspace,
        "rejection-fixture",
        state_home=root / "state",
    )

    missing_failed = False

    try:
        context.replace_text(
            "target.qml",
            key="missing",
            before="not-present",
            after="replacement",
        )
    except IntegrationError:
        missing_failed = True

    ambiguous_failed = False

    try:
        context.replace_text(
            "target.qml",
            key="ambiguous",
            before="x: 1",
            after="x: 2",
        )
    except IntegrationError:
        ambiguous_failed = True

    _assert(missing_failed, "Missing fragment was accepted.")
    _assert(ambiguous_failed, "Ambiguous fragment was accepted.")


def _test_overlapping_replacements(root: Path) -> None:
    """Test rejection of overlapping feature replacements."""
    workspace = root / "workspace"
    workspace.mkdir()

    target = workspace / "target.qml"
    target.write_text("alpha beta gamma delta\n", encoding="utf-8")

    from uriel.core.integration import IntegrationContext, IntegrationError

    first = IntegrationContext(
        workspace,
        "first",
        state_home=root / "state",
    )
    first.replace_text(
        "target.qml",
        key="first-replacement",
        before="alpha beta",
        after="ALPHA BETA",
    )
    first.install()

    second = IntegrationContext(
        workspace,
        "second",
        state_home=root / "state",
    )
    second.replace_text(
        "target.qml",
        key="overlap",
        before="BETA gamma",
        after="OTHER",
    )

    overlap_failed = False

    try:
        second.install()
    except IntegrationError:
        overlap_failed = True

    _assert(overlap_failed, "Overlapping replacement was accepted.")

    first.remove()

    _assert(
        target.read_text(encoding="utf-8") == "alpha beta gamma delta\n",
        "Original content was not restored.",
    )


def _test_external_replacement_modification(root: Path) -> None:
    """Test that external replacement edits are preserved."""
    workspace = root / "workspace"
    workspace.mkdir()

    target = workspace / "Interactions.qml"
    target.write_text("Timer { interval: 0 }\n", encoding="utf-8")

    from uriel.core.integration import IntegrationContext, IntegrationError

    context = IntegrationContext(
        workspace,
        "external-edit-fixture",
        state_home=root / "state",
    )
    context.replace_text(
        "Interactions.qml",
        key="timer-interval",
        before="interval: 0",
        after="interval: 300",
    )
    context.install()

    target.write_text(
        "Timer { interval: 500 }\n",
        encoding="utf-8",
    )

    verify_failed = False

    try:
        context.verify()
    except IntegrationError:
        verify_failed = True

    remove_failed = False

    try:
        context.remove()
    except IntegrationError:
        remove_failed = True

    _assert(verify_failed, "Verification missed an external edit.")
    _assert(remove_failed, "Removal overwrote an external edit.")
    _assert(
        target.read_text(encoding="utf-8") == "Timer { interval: 500 }\n",
        "External content was overwritten.",
    )


# ---------------------------------------------------------------------------
# Deployment and user-configuration tests
# ---------------------------------------------------------------------------

def _test_deployment_lifecycle(root: Path) -> None:
    """Test deployment promotion, backup, restoration, and backup discard."""
    from uriel.core.deployment import (
        deployment_status,
        discard_backup,
        prepare_deployment,
        promote_deployment,
        restore_deployment,
    )

    source = root / "source"
    destination = root / "live"

    source.mkdir()
    destination.mkdir()

    (source / "shell.qml").write_text("Item { property int version: 2 }\n")
    (destination / "shell.qml").write_text(
        "Item { property int version: 1 }\n"
    )

    staging = prepare_deployment(source, destination)
    promote_deployment(staging, destination)

    status = deployment_status(destination)

    _assert(status.deployed, "Promoted deployment is not present.")
    _assert(status.backed_up, "Previous deployment was not backed up.")
    _assert(
        "version: 2" in (destination / "shell.qml").read_text(),
        "New deployment was not promoted.",
    )

    restore_deployment(destination)

    _assert(
        "version: 1" in (destination / "shell.qml").read_text(),
        "Previous deployment was not restored.",
    )

    staging = prepare_deployment(source, destination)
    promote_deployment(staging, destination)
    discard_backup(destination)

    status = deployment_status(destination)

    _assert(status.deployed, "Deployment disappeared after backup discard.")
    _assert(not status.backed_up, "Backup was not discarded.")


def _test_user_config_lifecycle(root: Path) -> None:
    """Test safe linking and removal of managed user configuration files."""
    from uriel.core.user_config import (
        MANAGED_FILES,
        inspect_user_config,
        link_user_config,
        remove_user_config,
    )

    source = root / "dotfiles"
    destination = root / "config"

    source.mkdir()
    destination.mkdir()

    for filename in MANAGED_FILES:
        (source / filename).write_text(
            f"-- fixture: {filename}\n",
            encoding="utf-8",
        )

    unrelated = destination / "unmanaged.lua"
    unrelated.write_text("-- preserve this\n", encoding="utf-8")

    initial = inspect_user_config(source, destination)
    _assert(
        len(initial.missing) == len(MANAGED_FILES),
        "Initial managed-file state is incorrect.",
    )

    linked = link_user_config(source, destination)
    _assert(
        len(linked.linked) == len(MANAGED_FILES),
        "Not all managed links were created.",
    )

    removed = remove_user_config(source, destination)

    _assert(
        not removed.linked,
        "Managed links remain after removal.",
    )
    _assert(unrelated.is_file(), "Unmanaged configuration was deleted.")


# ---------------------------------------------------------------------------
# Command and workspace lifecycle fixture
# ---------------------------------------------------------------------------

def _run_git_fixture(*arguments: str, cwd: Path | None = None) -> None:
    """Execute Git for a temporary test repository.

    Inputs:
        arguments: Git command arguments.
        cwd: Optional working directory.

    Outputs:
        None.

    Failures:
        Raises TestingError when Git fails.

    Side effects:
        Executes Git and changes only the supplied temporary repository.
    """
    try:
        result = subprocess.run(
            ["git", *arguments],
            cwd=cwd,
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError as exc:
        raise TestingError(f"Could not execute Git: {exc}") from exc

    if result.returncode != 0:
        detail = result.stderr.strip() or result.stdout.strip()
        raise TestingError(
            f"Git fixture command failed: git {' '.join(arguments)}: {detail}"
        )


def _create_upstream_fixture(root: Path) -> Path:
    """Create a minimal local bare Caelestia-compatible Git repository.

    Inputs:
        root: Temporary test directory.

    Outputs:
        Bare Git repository path.

    Failures:
        Raises TestingError when Git initialization or commit fails.

    Side effects:
        Creates and commits files exclusively beneath root.
    """
    working = root / "fixture-source"
    bare = root / "fixture-upstream.git"

    working.mkdir()

    (working / "shell.qml").write_text(
        "import QtQuick\nItem {}\n",
        encoding="utf-8",
    )
    (working / "CMakeLists.txt").write_text(
        "cmake_minimum_required(VERSION 3.20)\n"
        "project(UrielFixture NONE)\n"
        "if(NOT DEFINED INSTALL_QMLDIR)\n"
        "    message(FATAL_ERROR \"INSTALL_QMLDIR is required\")\n"
        "endif()\n"
        "file(MAKE_DIRECTORY \"${INSTALL_QMLDIR}\")\n"
        "install(DIRECTORY modules/ DESTINATION \"${INSTALL_QMLDIR}\")\n",
        encoding="utf-8",
    )

    plugin_root = working / "plugin"
    plugin_root.mkdir()
    (plugin_root / "CMakeLists.txt").write_text(
        "cmake_minimum_required(VERSION 3.20)\n",
        encoding="utf-8",
    )

    modules = working / "modules"
    modules.mkdir()
    (modules / "Fixture.qml").write_text(
        "import QtQuick\nItem {}\n",
        encoding="utf-8",
    )

    _run_git_fixture("init", "-b", "main", cwd=working)
    _run_git_fixture("config", "user.name", "Uriel Test", cwd=working)
    _run_git_fixture(
        "config",
        "user.email",
        "uriel-test@example.invalid",
        cwd=working,
    )
    _run_git_fixture("add", ".", cwd=working)
    _run_git_fixture(
        "commit",
        "-m",
        "Create isolated Uriel fixture",
        cwd=working,
    )
    _run_git_fixture("clone", "--bare", str(working), str(bare))

    return bare


def _create_test_config(
    root: Path,
    upstream_url: str,
    workspace_name: str,
):
    """Create an immutable configuration for the temporary test project.

    Inputs:
        root: Temporary project root.
        upstream_url: Local bare repository URL.
        workspace_name: Isolated workspace identifier.

    Outputs:
        Validated UrielConfig instance.

    Failures:
        Propagates configuration model construction failures.

    Side effects:
        None.
    """
    from uriel.core.config import (
        RepositorySource,
        RuntimeConfig,
        StorageConfig,
        UrielConfig,
        WorkspaceConfig,
    )

    return UrielConfig(
        shell_source=RepositorySource(
            url=upstream_url,
            branch="main",
        ),
        dotfiles_source=RepositorySource(
            url="https://example.invalid/dotfiles.git",
            branch="main",
        ),
        cli_source=RepositorySource(
            url="https://example.invalid/cli.git",
            branch="main",
        ),
        features_source=RepositorySource(
            url="",
            branch="main",
        ),
        paths=StorageConfig(
            upstream=str(root / "tests/upstream/caelestia"),
            workspaces=str(root / "tests/workspaces"),
            features=str(root / "features"),
            builds=str(root / "tests/builds"),
            targets=str(root / "tests/state/targets"),
        ),
        workspace=WorkspaceConfig(default=workspace_name),
        runtime=RuntimeConfig(
            shell_config=str(root / "runtime/caelestia"),
        ),
    )


def _create_fake_qs(directory: Path) -> None:
    """Create a disposable process that behaves like a minimal qs executable.

    Inputs:
        directory: Temporary executable directory.

    Outputs:
        None.

    Failures:
        Raises OSError if the executable cannot be written.

    Side effects:
        Creates one executable script beneath directory.
    """
    directory.mkdir(parents=True, exist_ok=True)

    executable = directory / "qs"
    executable.write_text(
        "#!/usr/bin/bash\n"
        f"exec -a qs {json.dumps(sys.executable)} "
        "-c 'import time; time.sleep(300)' \"$@\"\n",
        encoding="utf-8",
    )
    executable.chmod(0o755)


def _test_command_lifecycle(
    root: Path,
    *,
    include_build: bool,
) -> None:
    """Exercise non-master command workflows against an isolated project.

    Inputs:
        root: Temporary test directory.
        include_build: Whether to execute the CMake build command.

    Outputs:
        None.

    Failures:
        Raises TestingError or AssertionError when a command fails.

    Side effects:
        Creates a temporary Git upstream, workspace, state, build cache,
        and fake Quickshell process. All are contained beneath root.
    """
    from uriel.core import paths as paths_module
    from uriel.core.paths import (
        create_storage_directories,
        resolve_paths,
        workspace_paths,
    )

    from uriel.commands import (
        build as build_command,
        cli as cli_command,
        installer as installer_command,
        plugin as plugin_command,
        start as start_command,
        stop as stop_command,
        updater as updater_command,
        workspace as workspace_command,
    )

    from uriel.commands.installer import InstallOptions
    from uriel.commands.plugin import PluginOptions
    from uriel.commands.updater import UpdateOptions

    project_root = root / "project"
    project_root.mkdir()

    workspace_name = "uriel-test"
    fake_home = root / "home"
    fake_home.mkdir()

    bare_repository = _create_upstream_fixture(root / "git")
    config = _create_test_config(
        project_root,
        str(bare_repository),
        workspace_name,
    )

    config_path = root / "config.toml"
    config_path.write_text("# Isolated Uriel test configuration\n")

    with patch.object(paths_module, "PROJECT_ROOT", project_root):
        with patch.object(installer_command, "load_config", return_value=config):
            with patch.object(
                installer_command,
                "ensure_config_file",
                return_value=config_path,
            ):
                resolved = resolve_paths(
                    config,
                    config_path=config_path,
                )
                create_storage_directories(resolved)

                workspace = workspace_paths(
                    workspace_name,
                    paths=resolved,
                )

                install_result = installer_command.run(
                    InstallOptions(
                        workspace=workspace_name,
                        config_path=config_path,
                        only=("upstream", "workspace"),
                        no_features=True,
                        build=False,
                    )
                )

                _assert(
                    install_result == 0,
                    "Installer command failed.",
                )
                _assert(
                    (workspace["workspace"] / "shell.qml").is_file(),
                    "Installer did not prepare the test workspace.",
                )

                with patch.object(
                    updater_command,
                    "run_preflight",
                    wraps=updater_command.run_preflight,
                ):
                    update_result = updater_command.run(
                        UpdateOptions(
                            workspace=workspace_name,
                            config_path=config_path,
                            build=False,
                        )
                    )

                _assert(
                    update_result == 0,
                    "Updater command failed against the local fixture.",
                )

                with patch.object(
                    plugin_command,
                    "load_config",
                    return_value=config,
                ):
                    plugin_result = plugin_command.run(
                        PluginOptions(
                            action="list",
                            workspace=workspace_name,
                            config_path=config_path,
                        )
                    )

                _assert(
                    plugin_result == 0,
                    "Plugin list command failed.",
                )

                with patch.object(
                    workspace_command,
                    "load_config",
                    return_value=config,
                ):
                    workspace_result = workspace_command.run(["list"])

                _assert(
                    workspace_result == 0,
                    "Workspace list command failed.",
                )

                if include_build:
                    if (
                        shutil.which("cmake") is None
                        or shutil.which("ninja") is None
                    ):
                        raise TestingError(
                            "Build test requested, but CMake or Ninja is missing."
                        )

                    with patch.object(
                        build_command,
                        "load_config",
                        return_value=config,
                    ):
                        build_result = build_command.run(
                            workspace_name,
                            config_path=config_path,
                            build_type="Release",
                            clean=False,
                        )

                    _assert(build_result == 0, "Build command failed.")

                fake_qs_directory = root / "fake-bin"
                _create_fake_qs(fake_qs_directory)

                with patch.dict(
                    os.environ,
                    {
                        "PATH": (
                            str(fake_qs_directory)
                            + os.pathsep
                            + os.environ.get("PATH", "")
                        )
                    },
                ):
                    start_result = start_command.run(
                        workspace_name,
                        config_path=config_path,
                    )

                    _assert(
                        start_result == 0,
                        "Start command could not launch the fake qs process.",
                    )

                    stop_result = stop_command.run(
                        workspace_name,
                        config_path=config_path,
                    )

                    _assert(
                        stop_result == 0,
                        "Stop command could not stop the fake qs process.",
                    )

                with patch.object(
                    cli_command,
                    "load_config",
                    return_value=config,
                ):
                    with patch.object(
                        Path,
                        "home",
                        return_value=fake_home,
                    ):
                        cli_result = cli_command.run(
                            "status",
                            config_path=config_path,
                        )

                # An absent CLI installation is the expected initial state.
                _assert(
                    cli_result == 1,
                    "CLI status did not report the expected absent installation.",
                )


# ---------------------------------------------------------------------------
# Command registry smoke tests
# ---------------------------------------------------------------------------

def _test_command_registry() -> None:
    """Check that all registered non-master commands resolve correctly.

    Inputs:
        None.

    Outputs:
        None.

    Failures:
        Raises AssertionError for missing modules or entry points.

    Side effects:
        Imports command modules.
    """
    from uriel.cli import COMMANDS, _load_command

    excluded_commands = {
        "master-install",
        "master-update",
        "master-remove",
    }

    tested_commands = [
        command_name
        for command_name in sorted(COMMANDS)
        if command_name not in excluded_commands
    ]

    _assert(tested_commands, "No non-master commands are registered.")

    for command_name in tested_commands:
        entry_point = _load_command(command_name)

        _assert(
            callable(entry_point),
            f"Command {command_name!r} did not resolve to a callable.",
        )


# ---------------------------------------------------------------------------
# Public test runner
# ---------------------------------------------------------------------------

def run_engine_tests() -> bool:
    """Run isolated integration, deployment, and user-config tests.

    Inputs:
        None.

    Outputs:
        True when every engine test passes.

    Failures:
        Individual test failures are collected without stopping the suite.

    Side effects:
        Creates and removes temporary directories.
    """
    tests: list[tuple[str, Callable[[Path], None]]] = [
        ("exclusive-file-and-block", _test_exclusive_file_and_block),
        ("shared-file-ownership", _test_shared_file_ownership),
        ("regex-fallback-anchor", _test_regex_fallback),
        ("tamper-detection", _test_tamper_detection),
        ("replacement-lifecycle", _test_replacement_lifecycle),
        ("replacement-rejection", _test_replacement_rejection),
        ("overlapping-replacements", _test_overlapping_replacements),
        (
            "external-replacement-modification",
            _test_external_replacement_modification,
        ),
        ("deployment-lifecycle", _test_deployment_lifecycle),
        ("user-config-lifecycle", _test_user_config_lifecycle),
    ]

    results: list[TestResult] = []

    for name, test_function in tests:
        def execute(
            selected_test: Callable[[Path], None] = test_function,
            test_name: str = name,
        ) -> None:
            with tempfile.TemporaryDirectory(
                prefix=f"uriel-{test_name}-"
            ) as temporary_directory:
                selected_test(Path(temporary_directory))

        _run_case(results, name, execute)

    return _print_results("Uriel Core Tests", results)


def run_command_tests(*, build: bool = True) -> bool:
    """Run command registration and isolated workspace lifecycle tests.

    Inputs:
        build: Whether to execute the CMake build command.

    Outputs:
        True when every requested command test passes.

    Failures:
        Individual command failures are reported by the caller.

    Side effects:
        Creates a temporary Git repository, Uriel project, workspace,
        build cache, and fake Quickshell process.
    """
    results: list[TestResult] = []

    _run_case(
        results,
        "command-registry",
        _test_command_registry,
    )

    def execute_lifecycle() -> None:
        with tempfile.TemporaryDirectory(
            prefix="uriel-command-suite-"
        ) as temporary_directory:
            _test_command_lifecycle(
                Path(temporary_directory),
                include_build=build,
            )

    _run_case(
        results,
        "isolated-command-lifecycle",
        execute_lifecycle,
    )

    return _print_results("Uriel Command Tests", results)


def run_all_tests(*, build: bool = True) -> bool:
    """Run the complete non-master Uriel test suite.

    Inputs:
        build: Whether to include the isolated CMake build test.

    Outputs:
        True when every requested test passes.

    Failures:
        Individual failures are reported. Later tests still execute.

    Side effects:
        Executes isolated filesystem, Git, command, and optional CMake tests.
        Does not invoke master deployment commands or modify the live shell.
    """
    print("=== Uriel Full Test Suite ===")
    print("Master deployment commands are excluded.")
    print("All test repositories and workspaces are temporary.")

    engine_passed = run_engine_tests()
    commands_passed = run_command_tests(build=build)

    overall_passed = engine_passed and commands_passed

    print("\n=== Final Test Result ===")

    if overall_passed:
        print("All requested tests passed.")
    else:
        print("One or more tests failed. Review the reports above.")

    return overall_passed


def _build_parser() -> argparse.ArgumentParser:
    """Construct the standalone testing parser.

    Inputs:
        None.

    Outputs:
        Configured ArgumentParser.

    Side effects:
        None.
    """
    parser = argparse.ArgumentParser(
        prog="uriel test",
        description=(
            "Run isolated Uriel core and command lifecycle tests. "
            "Master deployment commands are never executed."
        ),
    )

    parser.add_argument(
        "--skip-build",
        action="store_true",
        help="Skip the isolated CMake build test.",
    )

    parser.add_argument(
        "--engine-only",
        action="store_true",
        help="Run only isolated core tests.",
    )

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Parse test options and execute the selected test suite.

    Inputs:
        argv: Optional command-line argument sequence.

    Outputs:
        Process-style exit code.

    Failures:
        Returns 1 when one or more tests fail.

    Side effects:
        Executes the selected isolated test suite.
    """
    parser = _build_parser()
    arguments = parser.parse_args(argv)

    if arguments.engine_only:
        return 0 if run_engine_tests() else 1

    passed = run_all_tests(build=not arguments.skip_build)
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
