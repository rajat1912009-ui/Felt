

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
    load_config,
)
from uriel.core.integration import IntegrationError
from uriel.core.paths import PathsError, resolve_paths, workspace_paths
from uriel.core.plugins import (
    PluginError,
    PluginInfo,
    disable_plugin,
    enable_plugin,
    install_plugin,
    list_plugins,
    remove_plugin,
    verify_plugin,
)


DEFAULT_BUILD_TYPE = "Release"


class PluginCommandError(RuntimeError):
    """The plugin command could not complete its requested operation."""


@dataclass(frozen=True, slots=True)
class PluginOptions:
    """
    Explicit options for one plugin lifecycle operation.

    Inputs:
        action: list, install, verify, remove, enable, or disable.
        workspace: Managed workspace identifier, or None for configured default.
        feature_id: Feature identifier, archive path, or None for bulk actions.
        config_path: Optional Uriel configuration file.
        build: Whether installation should explicitly trigger compilation.

    Failures:
        Invalid action/argument combinations raise PluginCommandError.

    Side effects:
        None. This dataclass only stores command options.
    """

    action: str
    workspace: str | None = None
    feature_id: str | None = None
    config_path: Path | None = None
    build: bool = False


def _load_plugin_context(
    options: PluginOptions,
) -> tuple[object, object, dict[str, Path]]:
    """
    Load configuration and resolve the selected workspace.

    Input:
        options: Validated plugin command options.

    Output:
        Configuration, resolved Uriel paths, and workspace path mapping.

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


def _print_plugin_list(plugins: list[PluginInfo]) -> None:
    """
    Print discovered and installed plugin metadata.

    Input:
        plugins: Plugin records returned by core.plugins.list_plugins().

    Output:
        None.

    Failures:
        None.

    Side effects:
        Writes the plugin inventory to stdout.
    """
    if not plugins:
        print("No plugins found.")
        return

    print(
        f"{'ID':<18} {'VERSION':<10} "
        f"{'STATUS':<12} {'BUILD':<6} DESCRIPTION"
    )
    print("-" * 72)

    for plugin in plugins:
        status = (
            "enabled"
            if plugin.enabled
            else "disabled"
            if plugin.installed
            else "available"
        )
        build = "C++" if plugin.requires_build else "QML"

        print(
            f"{plugin.id:<18} "
            f"{plugin.version:<10} "
            f"{status:<12} "
            f"{build:<6} "
            f"{plugin.description}"
        )


def _build_workspace(paths: dict[str, Path]) -> None:
    """
    Compile Caelestia's C++ plugins for the selected workspace.

    Input:
        paths: Canonical workspace path mapping.

    Output:
        None.

    Failures:
        Propagates BuildError with build failure context.

    Side effects:
        Creates or updates the selected workspace's external build directory.
    """
    print("\n=== Building Workspace C++ Plugins ===")

    build_directory = build_workspace(
        paths["workspace"],
        build_dir=paths["build_dir"],
        build_type=DEFAULT_BUILD_TYPE,
    )

    print(f"Build completed: {build_directory}")


def _install_one_plugin(
    feature_id: str,
    paths: dict[str, Path],
    *,
    feature_root: Path,
) -> tuple[PluginInfo, str]:
    """
    Install, re-enable, or verify one feature without unnecessary replacement.

    Input:
        feature_id: Feature identifier or supported archive path.
        paths: Canonical workspace paths.
        feature_root: Configured local feature directory.

    Output:
        Plugin metadata and the operation performed.

    Failures:
        Propagates PluginError and integration failures.

    Side effects:
        Installs or re-enables a feature when necessary.
        Existing enabled integrations are only verified.
    """
    existing = next(
        (
            plugin
            for plugin in list_plugins(
                paths,
                feature_root=feature_root,
            )
            if plugin.id == feature_id
        ),
        None,
    )

    if existing is not None and existing.installed:
        if existing.enabled:
            verify_plugin(
                existing.id,
                paths,
                feature_root=feature_root,
            )
            return existing, "Verified"

        enabled_plugin = enable_plugin(
            existing.id,
            paths,
            feature_root=feature_root,
        )
        verify_plugin(
            enabled_plugin.id,
            paths,
            feature_root=feature_root,
        )
        return enabled_plugin, "Enabled"

    installed_plugin = install_plugin(
        feature_id,
        paths,
        feature_root=feature_root,
    )
    verify_plugin(
        installed_plugin.id,
        paths,
        feature_root=feature_root,
    )

    return installed_plugin, "Installed"


def _install_all_plugins(
    paths: dict[str, Path],
    *,
    feature_root: Path,
    force_build: bool,
) -> None:
    """
    Install or verify all eligible discovered features.

    Input:
        paths: Canonical workspace paths.
        feature_root: Configured local feature directory.
        force_build: Explicit request to compile after applying features.

    Output:
        None.

    Failures:
        Propagates PluginError, integration failures, and BuildError.

    Side effects:
        Installs eligible features and may compile the workspace.
    """
    plugins = list_plugins(
        paths,
        feature_root=feature_root,
    )

    if not plugins:
        print("No plugins found to apply.")
        return

    needs_build = force_build

    print("\n=== Applying Plugins ===")

    for plugin in plugins:
        if plugin.installed and not plugin.enabled:
            print(f"  -> Skipping disabled plugin: {plugin.id}")
            continue

        result, action = _install_one_plugin(
            plugin.id,
            paths,
            feature_root=feature_root,
        )

        print(
            f"  -> {action}: "
            f"{result.id} ({result.version})"
        )

        needs_build = needs_build or result.requires_build

    if not needs_build:
        return

    if force_build:
        _build_workspace(paths)
    else:
        print(
            "\nOne or more plugins require compilation. "
            "Run `uriel build` when ready."
        )


def _remove_all_plugins(
    paths: dict[str, Path],
    *,
    feature_root: Path,
) -> None:
    """
    Remove all installed features in reverse identifier order.

    Input:
        paths: Canonical workspace paths.
        feature_root: Configured local feature directory.

    Output:
        None.

    Failures:
        Propagates PluginError and integration failures.

    Side effects:
        Removes installed feature contributions and updates plugin state.
    """
    installed = [
        plugin
        for plugin in list_plugins(
            paths,
            feature_root=feature_root,
        )
        if plugin.installed
    ]

    if not installed:
        print("No installed plugins to remove.")
        return

    print("\n=== Removing Plugins ===")

    for plugin in reversed(installed):
        remove_plugin(
            plugin.id,
            paths,
            feature_root=feature_root,
        )
        print(f"  -> Removed: {plugin.id} (user config preserved)")


def _validate_options(options: PluginOptions) -> None:
    """
    Validate plugin command arguments before resolving paths.

    Input:
        options: Requested plugin operation.

    Output:
        None.

    Failures:
        Raises PluginCommandError for invalid combinations.

    Side effects:
        None.
    """
    valid_actions = {
        "list",
        "install",
        "verify",
        "remove",
        "enable",
        "disable",
    }

    if options.action not in valid_actions:
        raise PluginCommandError(
            f"Unknown plugin action: {options.action}"
        )

    if options.action in {"verify", "enable", "disable"}:
        if not options.feature_id:
            raise PluginCommandError(
                f"`plugin {options.action}` requires a feature identifier."
            )

    if options.action == "list" and options.feature_id is not None:
        raise PluginCommandError(
            "`plugin list` does not accept a feature identifier."
        )

    if options.action == "remove" and options.build:
        raise PluginCommandError(
            "`plugin remove` does not support --build."
        )

    if options.action not in {"install", "remove"}:
        if options.feature_id is None and options.action != "list":
            raise PluginCommandError(
                f"`plugin {options.action}` requires a feature identifier."
            )


def run(options: PluginOptions) -> int:
    """
    Execute one plugin lifecycle operation.

    Input:
        options: Explicit plugin command options.

    Output:
        Process-style exit code: 0 for success, 1 for failure.

    Failures:
        Expected configuration, path, plugin, integration, and build errors
        are reported to stderr.

    Side effects:
        Delegates feature lifecycle and build operations to the core.
    """
    try:
        _validate_options(options)
        _, resolved_paths, paths = _load_plugin_context(options)
        feature_root = resolved_paths.features

        if options.action == "list":
            _print_plugin_list(
                list_plugins(
                    paths,
                    feature_root=feature_root,
                )
            )
            return 0

        if options.action == "install":
            if options.feature_id is None:
                _install_all_plugins(
                    paths,
                    feature_root=feature_root,
                    force_build=options.build,
                )
                return 0

            plugin, action = _install_one_plugin(
                options.feature_id,
                paths,
                feature_root=feature_root,
            )

            print(
                f"{action} plugin: "
                f"{plugin.id} ({plugin.version})"
            )

            if plugin.requires_build:
                if options.build:
                    _build_workspace(paths)
                else:
                    print(
                        "This plugin requires compilation. "
                        "Run `uriel build` when ready."
                    )

            return 0

        if options.action == "verify":
            verify_plugin(
                options.feature_id,
                paths,
                feature_root=feature_root,
            )
            print(f"Plugin verified: {options.feature_id}")
            return 0

        if options.action == "remove":
            if options.feature_id is None:
                _remove_all_plugins(
                    paths,
                    feature_root=feature_root,
                )
            else:
                remove_plugin(
                    options.feature_id,
                    paths,
                    feature_root=feature_root,
                )
                print(
                    f"Removed plugin: {options.feature_id} "
                    "(user config preserved)"
                )
            return 0

        if options.action == "enable":
            plugin = enable_plugin(
                options.feature_id,
                paths,
                feature_root=feature_root,
            )
            print(f"Enabled plugin: {plugin.id}")
            return 0

        disable_plugin(
            options.feature_id,
            paths,
            feature_root=feature_root,
        )
        print(
            f"Disabled plugin: {options.feature_id} "
            "(user config preserved)"
        )
        return 0

    except (
        PluginCommandError,
        ConfigError,
        PathsError,
        PluginError,
        IntegrationError,
        BuildError,
        OSError,
    ) as exc:
        print(f"\nPlugin command failed: {exc}", file=sys.stderr)
        return 1


def _build_parser() -> argparse.ArgumentParser:
    """
    Construct the standalone plugin command parser.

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
        prog="uriel plugin",
        description="Manage Uriel features and plugins.",
    )

    subparsers = parser.add_subparsers(
        dest="action",
        required=True,
    )

    list_parser = subparsers.add_parser(
        "list",
        help="List available and installed plugins.",
    )

    actions = {
        "install": "Install or verify one plugin, or all discovered plugins.",
        "verify": "Verify an installed plugin.",
        "remove": "Remove one plugin, or all installed plugins.",
        "enable": "Enable a disabled plugin.",
        "disable": "Disable an installed plugin.",
    }

    for action, description in actions.items():
        command_parser = subparsers.add_parser(
            action,
            help=description,
        )

        if action in {"install", "remove"}:
            command_parser.add_argument(
                "feature_id",
                nargs="?",
                help=(
                    "Feature identifier. Omit to apply all discovered "
                    "features or remove all installed features."
                ),
            )
        else:
            command_parser.add_argument(
                "feature_id",
                help="Feature identifier.",
            )

        if action == "install":
            command_parser.add_argument(
                "--build",
                action="store_true",
                help="Compile C++ plugins after installation.",
            )

    for command_parser in (list_parser, *[
        subparsers.choices[action]
        for action in actions
    ]):
        command_parser.add_argument(
            "-w",
            "--workspace",
            help="Managed workspace name. Defaults to configured workspace.",
        )
        command_parser.add_argument(
            "--config",
            dest="config_path",
            type=Path,
            help="Use an alternate Uriel TOML configuration file.",
        )

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """
    Parse standalone arguments and execute the plugin command.

    Input:
        argv: Optional argument sequence. None uses sys.argv.

    Output:
        Process-style exit code.

    Failures:
        argparse reports malformed arguments and exits normally.

    Side effects:
        Executes the selected plugin lifecycle operation.
    """
    parser = _build_parser()
    arguments = parser.parse_args(argv)

    return run(
        PluginOptions(
            action=arguments.action,
            workspace=arguments.workspace,
            feature_id=getattr(arguments, "feature_id", None),
            config_path=arguments.config_path,
            build=getattr(arguments, "build", False),
        )
    )


if __name__ == "__main__":
    raise SystemExit(main())
