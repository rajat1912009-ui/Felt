from dataclasses import dataclass, field
from pathlib import Path
import os
import shutil
import subprocess


RUNTIME_PACKAGES = [
    "caelestia-cli",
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
]

BUILD_PACKAGES = [
    "cmake",
    "ninja",
    "qt6-shadertools",
]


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
        return (
            self.supported_os
            and self.tools.get("git", False)
            and self.tools.get("pacman", False)
            and not self.errors
        )


def read_os_release() -> dict[str, str]:
    result = {}

    try:
        for line in Path("/etc/os-release").read_text().splitlines():
            if "=" not in line:
                continue

            key, value = line.split("=", 1)
            result[key] = value.strip().strip('"')
    except OSError:
        pass

    return result


def get_installed_packages() -> set[str]:
    result = subprocess.run(
        ["pacman", "-Qq"],
        capture_output=True,
        text=True,
        check=False,
    )

    if result.returncode != 0:
        return set()

    return set(result.stdout.splitlines())


def get_running_processes() -> list[str]:
    wanted = {"quickshell", "qs", "hyprland", "caelestia"}
    found = set()

    for comm in Path("/proc").glob("[0-9]*/comm"):
        try:
            name = comm.read_text().strip().lower()
            if name in wanted:
                found.add(name)
        except (OSError, PermissionError):
            continue

    return sorted(found)


def run_preflight() -> PreflightReport:
    report = PreflightReport()

    os_info = read_os_release()
    os_id = os_info.get("ID", "").lower()
    os_like = os_info.get("ID_LIKE", "").lower().split()

    report.os_name = os_info.get("PRETTY_NAME", os_id or "Unknown")
    report.supported_os = os_id == "arch" or "arch" in os_like

    if not report.supported_os:
        report.errors.append(
            "Uriel currently supports Arch Linux and Arch-based distributions."
        )

    report.tools = {
        "git": shutil.which("git") is not None,
        "pacman": shutil.which("pacman") is not None,
        "cmake": shutil.which("cmake") is not None,
        "ninja": shutil.which("ninja") is not None,
    }

    if not report.tools["git"]:
        report.errors.append("Git is required to acquire upstream source.")

    if report.supported_os and not report.tools["pacman"]:
        report.errors.append("pacman is required for package verification.")

    installed = (
        get_installed_packages()
        if report.tools["pacman"]
        else set()
    )

    report.missing_runtime = sorted(
        set(RUNTIME_PACKAGES) - installed
    )

    report.missing_build = sorted(
        set(BUILD_PACKAGES) - installed
    )

    report.session = {
        "login_shell": os.environ.get("SHELL", "Unknown"),
        "parent_process": "Unknown",
        "session_type": os.environ.get("XDG_SESSION_TYPE", "Unknown"),
        "desktop": os.environ.get("XDG_CURRENT_DESKTOP", "Unknown"),
        "wayland_display": os.environ.get("WAYLAND_DISPLAY", "Not set"),
        "hyprland_session": os.environ.get(
            "HYPRLAND_INSTANCE_SIGNATURE", "Not detected"
        ),
    }

    try:
        parent = Path(f"/proc/{os.getppid()}/comm")
        report.session["parent_process"] = parent.read_text().strip()
    except OSError:
        pass

    report.running_processes = get_running_processes()

    return report
