
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path


class BuildError(RuntimeError):
    """CMake/Ninja compilation of Caelestia C++ plugins failed."""


def build_workspace(
    workspace: Path,
    *,
    build_type: str = "RelWithDebInfo",
    clean: bool = False,
) -> Path:
    """
    Configure and compile Caelestia's C++ plugins inside `workspace/build`.
    Returns the path to the build directory.
    """
    workspace = workspace.expanduser().resolve()
    if not (workspace / "CMakeLists.txt").is_file():
        raise BuildError(f"CMakeLists.txt not found in workspace: {workspace}")

    for tool in ("cmake", "ninja"):
        if shutil.which(tool) is None:
            raise BuildError(f"Required build tool not found in PATH: {tool}")

    build_dir = workspace / "build"
    if clean and build_dir.exists():
        shutil.rmtree(build_dir)

    configure_cmd = [
        "cmake",
        "-B",
        str(build_dir),
        "-G",
        "Ninja",
        f"-DCMAKE_BUILD_TYPE={build_type}",
        "-DCMAKE_EXPORT_COMPILE_COMMANDS=ON",
    ]

    if shutil.which("ccache") is not None:
        configure_cmd.extend([
            "-DCMAKE_CXX_COMPILER_LAUNCHER=ccache",
            "-DCMAKE_C_COMPILER_LAUNCHER=ccache",
        ])                             

    result = subprocess.run(configure_cmd, cwd=workspace, check=False)
    if result.returncode != 0:
        raise BuildError(f"CMake configure failed (exit {result.returncode}).")

    build_cmd = ["cmake", "--build", str(build_dir)]
    result = subprocess.run(build_cmd, cwd=workspace, check=False)
    if result.returncode != 0:
        raise BuildError(f"Ninja build failed (exit {result.returncode}).")

    return build_dir
