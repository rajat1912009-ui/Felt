from __future__ import annotations

import argparse
import sys

from pathlib import Path
from typing import Sequence

from uriel.core.builder import BuildError, build_workspace
from uriel.core.config import (
    DEFAULT_CONFIG_PATH,
    ConfigError,
    load_config,
)
from uriel.core.paths import PathsError, resolve_paths, workspace_paths


DEFAULT_BUILD_TYPE = "Release"


def run(
    workspace: str | None = None,
    *,
    config_path: Path | None = None,
    build_type: str = DEFAULT_BUILD_TYPE,
    clean: bool = False,
) -> int:
    """
    Build one managed Caelestia workspace.

    Inputs:
        workspace: Managed workspace name, or None for the configured default.
        config_path: Optional alternate Uriel TOML configuration path.
        build_type: CMake build configuration.
        clean: Whether to remove this workspace's build directory first.

    Output:
        Process-style exit code.

    Failures:
        Returns 1 for configuration, path, or build failures.

    Side effects:
        Compiles the selected workspace into its separate build directory.
    """
    try:
        config = load_config(config_path or DEFAULT_CONFIG_PATH)

        resolved = resolve_paths(
            config,
            config_path=config_path or DEFAULT_CONFIG_PATH,
        )

        paths = workspace_paths(workspace, paths=resolved)

        build_directory = build_workspace(
            paths["workspace"],
            build_dir=paths["build_dir"],
            build_type=build_type,
            clean=clean,
        )

    except (ConfigError, PathsError, BuildError) as exc:
        print(f"\nBuild failed: {exc}", file=sys.stderr)
        return 1

    print(f"Build completed: {build_directory}")
    return 0


def _build_parser() -> argparse.ArgumentParser:
    """Construct the standalone build command parser."""
    parser = argparse.ArgumentParser(
        prog="uriel build",
        description="Compile Caelestia C++ QML plugins for a workspace.",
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
        "--clean",
        action="store_true",
        help="Remove this workspace's build directory before compiling.",
    )

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Parse arguments and execute the build command."""
    parser = _build_parser()
    arguments = parser.parse_args(argv)

    return run(
        arguments.workspace,
        config_path=arguments.config_path,
        build_type=arguments.build_type,
        clean=arguments.clean,
    )


if __name__ == "__main__":
    raise SystemExit(main())
