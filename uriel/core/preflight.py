

from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path


RUNTIME_PACKAGES = (
    "quickshell-git",
    "glibc",
    "gcc-libs",
    "ddcutil",
    "brightnessctl",
    "libcava",
    "networkmanager",
    "lm_sensors",
    "aubio",
    "libpipewire",
    "libqalculate",
    "power-profiles-daemon",
    "ttf-material-symbols-variable",
    "ttf-rubik-vf",
    "ttf-cascadia-code-nerd",
    "qt6-base",
    "qt6-declarative",
    "qt6-imageformats",
    "qt6-multimedia",
    "qt6-m3shapes-git",
    "swappy",
    "fish",
    "bash",
)

BUILD_PACKAGES = (
    "cmake",
    "ninja",
    "qt6-shadertools",
    "caelestia-lib",
)

AUR_PACKAGES = frozenset({
    "quickshell-git",
    "qt6-m3shapes-git",
    "caelestia-lib",
})

# Prefer yay. Keep paru as a fallback.
AUR_HELPERS = ("yay", "paru")


@dataclass
class PreflightReport:
    os_name: str = "Unknown"
    supported_os: bool = False
    tools: dict[str, bool] = field(default_factory=dict)
    missing_runtime: list[str] = field(default_factory=list)
    missing_build: list[str] = field(default_factory=list)
    session: dict[str, str] = field(default_factory=dict)
    running_processes: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def can_continue(self) -> bool:
        return self.tools.get("git", False) and not self.errors


def read_os_release() -> dict[str, str]:
    """Read Linux distribution metadata.

    Inputs:
        None.

    Outputs:
        Mapping of os-release keys to values.

    Failures:
        Returns an empty mapping when the file cannot be read.

    Side effects:
        Reads /etc/os-release.
    """
    try:
        lines = Path("/etc/os-release").read_text(
            encoding="utf-8"
        ).splitlines()
    except OSError:
        return {}

    result: dict[str, str] = {}

    for line in lines:
        if "=" not in line:
            continue

        key, value = line.split("=", 1)
        result[key] = value.strip().strip('"').strip("'")

    return result


def get_installed_packages() -> set[str]:
    """Return installed pacman package names.

    Inputs:
        None.

    Outputs:
        Set of installed package names.

    Failures:
        Raises RuntimeError when pacman cannot query installed packages.

    Side effects:
        Executes pacman -Qq.
    """
    try:
        result = subprocess.run(
            ["pacman", "-Qq"],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError as exc:
        raise RuntimeError(
            f"Could not execute pacman package query: {exc}"
        ) from exc

    if result.returncode != 0:
        raise RuntimeError(
            "pacman package query failed: "
            + (result.stderr.strip() or "unknown error")
        )

    return set(result.stdout.splitlines())


def get_running_processes() -> list[str]:
    """Find relevant running processes.

    Inputs:
        None.

    Outputs:
        Sorted unique process names.

    Failures:
        Inaccessible process entries are ignored.

    Side effects:
        Reads process metadata under /proc.
    """
    wanted = {"quickshell", "qs", "hyprland", "caelestia"}
    found: set[str] = set()

    for comm in Path("/proc").glob("[0-9]*/comm"):
        try:
            process_name = comm.read_text(
                encoding="utf-8"
            ).strip().lower()
        except OSError:
            continue

        if process_name in wanted:
            found.add(process_name)

    return sorted(found)


def _prompt_for_installation(
    repository_packages: list[str],
    aur_packages: list[str],
) -> bool:
    """Ask permission to install missing dependencies.

    Inputs:
        repository_packages: Missing official repository packages.
        aur_packages: Missing AUR packages.

    Outputs:
        True when installation is approved.

    Failures:
        EOF and keyboard interruption safely decline installation.

    Side effects:
        Reads terminal input.
    """
    print("\nMissing dependencies detected.")

    if repository_packages:
        print("\nOfficial repository packages:")
        for package_name in repository_packages:
            print(f"  - {package_name}")

    if aur_packages:
        print("\nAUR packages:")
        for package_name in aur_packages:
            print(f"  - {package_name}")

    while True:
        try:
            answer = input(
                "\nInstall missing dependencies? [y/N]: "
            ).strip().lower()
        except (EOFError, KeyboardInterrupt):
            print("\nDependency installation cancelled.")
            return False

        if answer in {"y", "yes"}:
            return True

        if answer in {"", "n", "no"}:
            return False

        print("Enter y or n.")


def _install_missing_packages(
    packages: list[str],
) -> tuple[bool, str | None]:
    """Install missing official and AUR packages.

    Inputs:
        packages: Package names requiring installation.

    Outputs:
        Tuple containing success status and an optional error message.

    Failures:
        Returns failure when required package managers are unavailable,
        an installation fails, or a command cannot execute.

    Side effects:
        Runs sudo pacman or an AUR helper.
        AUR helpers execute as the current user.
    """
    if not packages:
        return True, None

    aur_packages = sorted(
        package_name
        for package_name in packages
        if package_name in AUR_PACKAGES
    )
    repository_packages = sorted(
        package_name
        for package_name in packages
        if package_name not in AUR_PACKAGES
    )

    aur_helper = next(
        (
            helper
            for helper in AUR_HELPERS
            if shutil.which(helper) is not None
        ),
        None,
    )

    if repository_packages and shutil.which("sudo") is None:
        return False, "sudo is required to install repository packages."

    if aur_packages and aur_helper is None:
        return False, (
            "AUR packages are missing, but neither yay nor paru "
            "is installed."
        )

    if repository_packages:
        print("\nInstalling official repository packages...")

        try:
            result = subprocess.run(
                [
                    "sudo",
                    "pacman",
                    "-S",
                    "--needed",
                    *repository_packages,
                ],
                check=False,
            )
        except OSError as exc:
            return False, f"Could not execute pacman: {exc}"

        if result.returncode != 0:
            return False, (
                "Official repository package installation failed "
                f"(exit {result.returncode})."
            )

    if aur_packages:
        print(f"\nInstalling AUR packages using {aur_helper}...")

        try:
            result = subprocess.run(
                [
                    aur_helper,
                    "-S",
                    "--needed",
                    *aur_packages,
                ],
                check=False,
            )
        except OSError as exc:
            return False, f"Could not execute {aur_helper}: {exc}"

        if result.returncode != 0:
            return False, (
                f"AUR package installation failed "
                f"(exit {result.returncode})."
            )

    return True, None


def _install_dependencies(
    report: PreflightReport,
    *,
    include_build: bool,
) -> None:
    """Prompt for and install selected missing dependencies.

    Inputs:
        report: Existing preflight report.
        include_build: Whether build dependencies are required.

    Outputs:
        None. Updates the supplied report.

    Failures:
        Records declined installation, package-manager failures,
        and dependencies that remain missing.

    Side effects:
        May install system packages and query pacman afterward.
    """
    selected_packages = list(report.missing_runtime)

    if include_build:
        selected_packages.extend(report.missing_build)

    selected_packages = sorted(set(selected_packages))

    if not selected_packages:
        return

    aur_packages = sorted(
        package_name
        for package_name in selected_packages
        if package_name in AUR_PACKAGES
    )
    repository_packages = sorted(
        package_name
        for package_name in selected_packages
        if package_name not in AUR_PACKAGES
    )

    if not _prompt_for_installation(
        repository_packages,
        aur_packages,
    ):
        report.errors.append(
            "Required dependency installation was declined."
        )
        return

    installed, error_message = _install_missing_packages(
        selected_packages
    )

    if not installed:
        report.errors.append(
            error_message or "Dependency installation failed."
        )
        return

    try:
        installed_packages = get_installed_packages()
    except RuntimeError as exc:
        report.errors.append(str(exc))
        return

    report.missing_runtime = sorted(
        set(RUNTIME_PACKAGES) - installed_packages
    )
    report.missing_build = sorted(
        set(BUILD_PACKAGES) - installed_packages
    )

    remaining = list(report.missing_runtime)

    if include_build:
        remaining.extend(report.missing_build)

    if remaining:
        report.errors.append(
            "Some dependencies remain missing after installation: "
            + ", ".join(sorted(set(remaining)))
        )


def run_preflight(
    *,
    install_missing: bool = True,
    include_build: bool = False,
) -> PreflightReport:
    """Collect environment information and optionally install dependencies.

    Inputs:
        install_missing: Whether to prompt for missing dependency installation.
        include_build: Whether build dependencies are required.

    Outputs:
        Completed PreflightReport.

    Failures:
        Package-query and installation failures are recorded in report.errors.
        Read-only mode never changes the system.

    Side effects:
        Reads OS and process metadata.
        Queries pacman.
        Optionally installs missing dependencies.
    """
    report = PreflightReport()

    os_info = read_os_release()
    os_id = os_info.get("ID", "").lower()
    os_like = os_info.get("ID_LIKE", "").lower().split()

    report.os_name = os_info.get("PRETTY_NAME", os_id or "Unknown")
    report.supported_os = os_id == "arch" or "arch" in os_like

    report.tools = {
        "git": shutil.which("git") is not None,
        "pacman": shutil.which("pacman") is not None,
        "cmake": shutil.which("cmake") is not None,
        "ninja": shutil.which("ninja") is not None,
    }

    if not report.tools["git"]:
        report.errors.append(
            "Git is required to acquire upstream source."
        )

    if install_missing and not report.supported_os:
        report.errors.append(
            "Automatic dependency installation is supported only on Arch Linux."
        )

    if report.tools["pacman"]:
        try:
            installed_packages = get_installed_packages()
        except RuntimeError as exc:
            report.errors.append(str(exc))
        else:
            report.missing_runtime = sorted(
                set(RUNTIME_PACKAGES) - installed_packages
            )
            report.missing_build = sorted(
                set(BUILD_PACKAGES) - installed_packages
            )

            if install_missing and report.supported_os:
                _install_dependencies(
                    report,
                    include_build=include_build,
                )

    elif install_missing:
        report.errors.append(
            "pacman is unavailable; dependencies cannot be installed."
        )

    report.session = {
        "login_shell": os.environ.get("SHELL", "Unknown"),
        "parent_process": "Unknown",
        "session_type": os.environ.get("XDG_SESSION_TYPE", "Unknown"),
        "desktop": os.environ.get("XDG_CURRENT_DESKTOP", "Unknown"),
        "wayland_display": os.environ.get("WAYLAND_DISPLAY", "Not set"),
        "hyprland_session": os.environ.get(
            "HYPRLAND_INSTANCE_SIGNATURE",
            "Not detected",
        ),
    }

    try:
        parent_process = Path(f"/proc/{os.getppid()}/comm")
        report.session["parent_process"] = parent_process.read_text(
            encoding="utf-8"
        ).strip()
    except OSError:
        pass

    report.running_processes = get_running_processes()

    return report
