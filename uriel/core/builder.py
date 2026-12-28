

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path


class BuildError(RuntimeError):
    """CMake/Ninja configuration, compilation, or installation failed."""

def build_workspace(
    workspace: Path,
    *,
    build_dir: Path,
    build_type: str = "Release",
    clean: bool = False,
) -> Path:
    """
    Build and install Caelestia's C++ QML plugins into a workspace-local cache.

    Inputs:
        workspace: Caelestia source checkout.
        build_dir: Per-workspace Uriel build/cache directory.
        build_type: CMake build configuration.
        clean: Remove the existing build directory before configuring.

    Returns:
        The configured build directory.

    Raises:
        BuildError: If source files, tools, paths, or any CMake step fail.

    Side effects:
        Creates or removes build_dir and installs compiled QML modules
        under build_dir/qml. Does not modify the source checkout.
    """
    workspace_input = workspace.expanduser()
    build_dir_input = build_dir.expanduser()

    if workspace_input.is_symlink():
        raise BuildError(
            f"Refusing to use a symlink as the source workspace: "
            f"{workspace_input}"
        )

    if build_dir_input.is_symlink():
        raise BuildError(
            f"Refusing to use a symlink as the build directory: "
            f"{build_dir_input}"
        )

    try:
        workspace = workspace_input.resolve(strict=True)
        build_dir = build_dir_input.resolve(strict=False)
    except (OSError, RuntimeError) as exc:
        raise BuildError(f"Could not resolve build paths: {exc}") from exc

    if not workspace.is_dir():
        raise BuildError(
            f"Source workspace is not a directory: {workspace}"
        )

    if build_dir.exists() and not build_dir.is_dir():
        raise BuildError(
            f"Build path exists but is not a directory: {build_dir}"
        )

    if not (workspace / "CMakeLists.txt").is_file():
        raise BuildError(
            f"CMakeLists.txt not found in workspace: {workspace}"
        )

    if (
        build_dir == workspace
        or build_dir in workspace.parents
        or workspace in build_dir.parents
    ):
        raise BuildError(
            f"Build directory must be separate from the source workspace: "
            f"{build_dir}"
        )

    if not build_type or not build_type.strip():
        raise BuildError("Build type cannot be empty.")

    missing_tools = [
        tool
        for tool in ("cmake", "ninja")
        if shutil.which(tool) is None
    ]

    if missing_tools:
        raise BuildError(
            "Required build tools not found in PATH: "
            + ", ".join(missing_tools)
        )

    if clean and build_dir.exists():
        try:
            shutil.rmtree(build_dir)
        except OSError as exc:
            raise BuildError(
                f"Could not clean build directory {build_dir}: {exc}"
            ) from exc

    qml_dir = build_dir / "qml"

    try:
        build_dir.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise BuildError(
            f"Could not create build directory parent "
            f"{build_dir.parent}: {exc}"
        ) from exc

    configure_cmd = [
        "cmake",
        "-S",
        str(workspace),
        "-B",
        str(build_dir),
        "-G",
        "Ninja",
        f"-DCMAKE_BUILD_TYPE={build_type}",
        "-DCMAKE_INSTALL_PREFIX=/",
        "-DCMAKE_EXPORT_COMPILE_COMMANDS=ON",
        "-DENABLE_MODULES=plugin",
        f"-DINSTALL_QMLDIR={qml_dir}",
    ]

    if shutil.which("ccache") is not None:
        configure_cmd.extend([
            "-DCMAKE_CXX_COMPILER_LAUNCHER=ccache",
            "-DCMAKE_C_COMPILER_LAUNCHER=ccache",
        ])

    commands = [
        (
            "CMake configuration",
            configure_cmd,
        ),
        (
            "Caelestia plugin build",
            ["cmake", "--build", str(build_dir)],
        ),
        (
            "CMake installation",
            ["cmake", "--install", str(build_dir)],
        ),
    ]

    for description, command in commands:
        try:
            result = subprocess.run(
                command,
                cwd=workspace,
                check=False,
            )
        except OSError as exc:
            raise BuildError(
                f"Could not start {description}: {exc}"
            ) from exc

        if result.returncode != 0:
            raise BuildError(
                f"{description} failed (exit {result.returncode})."
            )

    if not qml_dir.is_dir():
        raise BuildError(
            f"Build completed but the QML install directory is missing: "
            f"{qml_dir}"
        )

    return build_dir
