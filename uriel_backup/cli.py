
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from uriel.core.builder import BuildError, build_workspace
from uriel.core.integration import IntegrationError
from uriel.core.plugins import (
    PluginError,
    disable_plugin,
    enable_plugin,
    install_plugin,
    list_plugins,
    remove_plugin,
    verify_plugin,
)
from uriel.core.preflight import run_preflight
from uriel.core.sources import DEFAULT_SOURCES, workspace_paths
from uriel.core.testing import run_engine_tests, run_live_workspace_test
from uriel.core.upstream import (
    UpstreamError,
    acquire_upstream,
    update_upstream,
    verify_existing_source,
)
from uriel.core.workspace import (
    WorkspaceError,
    prepare_workspace,
    rebuild_workspace,
)


class CLIError(RuntimeError):
    """A CLI command could not be completed safely."""


# ---------------------------------------------------------------------------
# Path & Output Helpers
# ---------------------------------------------------------------------------

def _workspaces_root() -> Path:
    return (
        workspace_paths(DEFAULT_SOURCES.default_workspace_name)["workspace"].parent.parent
    ).resolve()


def _resolve_workspace_target(
    raw: str | None,
    *,
    upstream_dir: Path | None = None,
    allow_create_dir: bool = False,
) -> tuple[str, dict[str, Path]]:
    """
    Resolve a named workspace (e.g. 'default', 'shimeji-lab') or a path
    pointing to either `<ws_root>`, `<ws_root>/caelestia`, or `shell.qml`
    into `(workspace_label, paths_dict)`.
    """
    ws_root_base = _workspaces_root()

    if not raw or raw == DEFAULT_SOURCES.default_workspace_name:
        name = DEFAULT_SOURCES.default_workspace_name
        return name, workspace_paths(name, upstream_dir=upstream_dir)

    candidate = Path(raw).expanduser()
    # Treat plain names (no path separators and not an existing relative path)
    # as named workspaces inside tests/workspaces/.
    if "/" not in raw and "\\" not in raw and not candidate.exists():
        return raw, workspace_paths(raw, upstream_dir=upstream_dir)

    resolved = candidate.resolve()
    if resolved.is_file() and resolved.name == "shell.qml":
        caelestia_dir = resolved.parent
    elif resolved.name == "caelestia":
        caelestia_dir = resolved
    elif (resolved / "caelestia").is_dir() or (resolved / "shell.qml").is_file():
        caelestia_dir = resolved if (resolved / "shell.qml").is_file() else (resolved / "caelestia")
    else:
        if allow_create_dir:
            caelestia_dir = resolved if resolved.name == "caelestia" else (resolved / "caelestia")
        else:
            caelestia_dir = resolved if (resolved / "shell.qml").is_file() else (resolved / "caelestia")

    ws_container = caelestia_dir.parent
    paths = workspace_paths(ws_container.name, upstream_dir=upstream_dir)
    paths["root"] = ws_container
    paths["workspace"] = caelestia_dir
    return ws_container.name, paths


def _print_preflight(report: Any) -> None:
    print("\n=== Uriel Preflight ===\n")
    print(f"Operating system: {report.os_name} (Supported: {'Yes' if report.supported_os else 'No'})")
    print("Tools: " + ", ".join(f"{k}={'OK' if v else 'MISSING'}" for k, v in report.tools.items()))

    if report.missing_runtime:
        print(f"Missing runtime packages: {', '.join(report.missing_runtime)}")
    if report.missing_build:
        print(f"Missing build packages:   {', '.join(report.missing_build)}")
    for error in report.errors:
        print(f"  ERROR: {error}")


def _print_manifest(manifest: dict[str, Any]) -> None:
    files = manifest.get("files", {})
    print(f"  Repository:   {manifest.get('repository', 'Unknown')}")
    print(f"  Commit:       {manifest.get('commit', 'Unknown')}")
    print(f"  Files hashed: {len(files) if isinstance(files, (list, dict)) else 0}")


def _apply_or_update_plugin(
    fid: str,
    paths: dict[str, Path],
    *,
    existing: Any | None = None,
) -> tuple[Any, bool]:
    """Install a plugin, or remove and reinstall it in place if already enabled."""
    if existing is None:
        existing = next((p for p in list_plugins(paths) if p.id == fid), None)

    updated = False
    if existing is not None and existing.installed:
        if existing.enabled:
            remove_plugin(fid, paths)
        updated = True

    info = install_plugin(fid, paths)
    verify_plugin(fid, paths)
    return info, updated


def _install_all_plugins(
    paths: dict[str, Path],
    *,
    force_build: bool = False,
    auto_build: bool = True,
) -> None:
    """Install or update all discovered plugins into `paths['workspace']`."""
    plugins = list_plugins(paths)
    if not plugins:
        print("No plugins found to apply.")
        return

    needs_build = force_build
    print("\n=== Applying Plugins ===")
    for p in plugins:
        if p.installed and not p.enabled:
            print(f"  -> Skipping disabled plugin: {p.id}")
            continue
        info, updated = _apply_or_update_plugin(p.id, paths, existing=p)
        verb = "Updated" if updated else "Applied"
        print(f"  -> {verb} & verified: {info.id} ({info.version})")
        if info.requires_build:
            needs_build = True

    if needs_build:
        if auto_build or force_build:
            print("\n=== Building Workspace C++ Plugins ===")
            build_dir = build_workspace(paths["workspace"])
            print(f"Build completed: {build_dir}")
        else:
            print("\nNote: One or more plugins modify C++ sources. Run `uriel build` to recompile.")


def _remove_all_plugins(paths: dict[str, Path]) -> None:
    """Remove all installed plugins from `paths['workspace']`."""
    installed = [p for p in list_plugins(paths) if p.installed]
    if not installed:
        print("No installed plugins to remove.")
        return

    print("\n=== Removing Plugins ===")
    for p in reversed(installed):
        remove_plugin(p.id, paths)
        print(f"  -> Removed: {p.id} (user config preserved)")

# ---------------------------------------------------------------------------
# Command Handlers
# ---------------------------------------------------------------------------

def cmd_install(args: argparse.Namespace) -> int:
    target_raw = args.target or args.workspace
    _, paths = _resolve_workspace_target(
        target_raw,
        upstream_dir=args.upstream_dir,
        allow_create_dir=True,
    )
    paths["root"].mkdir(parents=True, exist_ok=True)

    report = run_preflight()
    _print_preflight(report)
    if not report.can_continue:
        print("\nPreflight failed. Nothing was installed.")
        return 1

    print("\n=== Acquiring / Verifying Pristine Upstream ===")
    manifest = acquire_upstream(paths["upstream"], paths["upstream_manifest"])
    _print_manifest(manifest)

    print("\n=== Preparing Workspace ===")
    created = prepare_workspace(paths)
    if created:
        print(f"Created fresh workspace: {paths['workspace']}")
    else:
        print(f"Preserved existing workspace: {paths['workspace']}")

    _install_all_plugins(paths, force_build=args.build)

    print("\n=== Uriel Setup Complete ===")
    print(f"Pristine:  {paths['upstream']}")
    print(f"Workspace: {paths['workspace']}")
    print(f"State:     {paths['state']}")
    return 0


def cmd_workspace_remove(args: argparse.Namespace) -> int:
    target_raw = args.target or args.workspace
    _, paths = _resolve_workspace_target(target_raw)
    ws_container = paths["root"].resolve()
    workspaces_base = _workspaces_root()

    if ws_container == workspaces_base or workspaces_base not in ws_container.parents:
        raise CLIError(f"Refusing to remove path outside managed workspaces: {ws_container}")

    if not ws_container.exists():
        print(f"Workspace does not exist: {ws_container}")
        return 0

    if not args.yes:
        reply = input(f"Remove workspace '{ws_container}'? [y/N]: ").strip().lower()
        if reply not in ("y", "yes"):
            print("Aborted.")
            return 1

    shutil.rmtree(ws_container)
    print(f"Removed workspace: {ws_container}")
    return 0

def cmd_start(args: argparse.Namespace) -> int:
    target_raw = args.target or args.workspace
    _, paths = _resolve_workspace_target(target_raw)
    ws_dir = paths["workspace"]
    shell_qml = ws_dir / "shell.qml"
    build_qml = ws_dir / "build" / "qml"

    if not shell_qml.is_file():
        raise CLIError(f"shell.qml not found in workspace: {shell_qml}")

    env = os.environ.copy()
    existing = env.get("QML2_IMPORT_PATH", "")
    if build_qml.is_dir():
        env["QML2_IMPORT_PATH"] = f"{build_qml}:{existing}" if existing else str(build_qml)

    qs_args = list(args.qs_args)
    if qs_args and qs_args[0] == "--":
        qs_args = qs_args[1:]

    # Match `qstest`: `qs -n -p "$ws_dir/shell.qml"` (pass extra flags like -vv after workspace if needed)
    cmd = ["qs", "-n", "-p", str(shell_qml), *qs_args]
    proc = subprocess.run(cmd, cwd=str(ws_dir), env=env)
    return proc.returncode

def cmd_stop(args: argparse.Namespace) -> int:
    import subprocess

    if args.all:
        res = subprocess.run(["pkill", "-x", "qs"])
        print("Stopped all Quickshell instances." if res.returncode == 0 else "No running Quickshell instances found.")
        return 0

    paths = workspace_paths(args.workspace)
    target = str(paths["workspace"] / "shell.qml")
    res = subprocess.run(["pkill", "-f", target])
    if res.returncode == 0:
        print(f"Stopped workspace '{args.workspace}'.")
    else:
        print(f"Workspace '{args.workspace}' is not running.")
    return 0


def cmd_upstream_verify(args: argparse.Namespace) -> int:
    _, paths = _resolve_workspace_target(args.workspace, upstream_dir=args.upstream_dir)
    manifest = verify_existing_source(paths["upstream"], paths["upstream_manifest"])
    print("Upstream integrity verified:")
    _print_manifest(manifest)
    return 0


def cmd_upstream_update(args: argparse.Namespace) -> int:
    _, paths = _resolve_workspace_target(args.workspace, upstream_dir=args.upstream_dir)
    manifest, changed = update_upstream(paths["upstream"], paths["upstream_manifest"])
    if not changed:
        print(f"Upstream is already up to date ({manifest['commit'][:12]}).")
        return 0

    print(f"Upstream updated to {manifest['commit'][:12]}.")

    enabled = [p.id for p in list_plugins(paths) if p.installed and p.enabled]
    print(f"Rebuilding workspace and replaying {len(enabled)} enabled plugin(s)...")

    def replay(staging_workspace: Path) -> None:
        staging_paths = dict(paths, workspace=staging_workspace)
        for fid in enabled:
            print(f"  -> Re-applying {fid}...")
            install_plugin(fid, staging_paths)
            verify_plugin(fid, staging_paths)

    rebuild_workspace(paths, replay)
    print("Workspace migrated and verified cleanly.")
    return 0


def cmd_plugin_list(args: argparse.Namespace) -> int:
    _, paths = _resolve_workspace_target(args.workspace)
    plugins = list_plugins(paths)
    if not plugins:
        print("No plugins found.")
        return 0

    print(f"{'ID':<18} {'VERSION':<10} {'STATUS':<12} {'BUILD':<6} {'DESCRIPTION'}")
    print("-" * 72)
    for p in plugins:
        status = "enabled" if p.enabled else ("disabled" if p.installed else "available")
        bld = "C++" if p.requires_build else "QML"
        print(f"{p.id:<18} {p.version:<10} {status:<12} {bld:<6} {p.description}")
    return 0


def cmd_plugin_action(args: argparse.Namespace) -> int:
    _, paths = _resolve_workspace_target(args.workspace)
    fid = args.name
    action = args.plugin_command

    if action == "install":
        if fid is None:
            _install_all_plugins(paths, force_build=args.build, auto_build=False)
            return 0

        info, updated = _apply_or_update_plugin(fid, paths)
        verb = "Updated" if updated else "Applied"
        print(f"{verb} plugin: {info.id} ({info.version})")

        if info.requires_build:
            if args.build:
                build_workspace(paths["workspace"])
                print("C++ plugins rebuilt successfully.")
            else:
                print("Note: This plugin modifies C++ sources. Run `uriel build` to recompile.")

    elif action == "verify":
        verify_plugin(fid, paths)
        print(f"Plugin verified: {fid}")

    elif action == "remove":
        if fid is None:
            _remove_all_plugins(paths)
            return 0

        remove_plugin(fid, paths)
        print(f"Removed plugin: {fid} (user config preserved)")

    elif action == "enable":
        info = enable_plugin(fid, paths)
        print(f"Enabled plugin: {info.id}")

    elif action == "disable":
        disable_plugin(fid, paths)
        print(f"Disabled plugin: {fid} (user config preserved)")

    else:
        raise CLIError(f"Unknown plugin action: {action}")

    return 0



def cmd_build(args: argparse.Namespace) -> int:
    _, paths = _resolve_workspace_target(args.workspace)
    build_dir = build_workspace(paths["workspace"], clean=args.clean)
    print(f"Build completed: {build_dir}")
    return 0


def cmd_doctor(args: argparse.Namespace) -> int:
    _, paths = _resolve_workspace_target(args.workspace, upstream_dir=args.upstream_dir)
    ok = True

    print("=== Uriel Doctor ===")
    report = run_preflight()
    print(f"[{'OK' if report.can_continue else 'FAIL'}] Preflight ({report.os_name})")
    ok = ok and report.can_continue

    try:
        manifest = verify_existing_source(paths["upstream"], paths["upstream_manifest"])
        print(f"[OK]   Upstream verified ({manifest['commit'][:12]})")
    except UpstreamError as exc:
        print(f"[FAIL] Upstream: {exc}")
        ok = False

    if paths["workspace"].is_dir():
        print(f"[OK]   Workspace present: {paths['workspace']}")
        installed = [p for p in list_plugins(paths) if p.installed and p.enabled]
        for p in installed:
            try:
                verify_plugin(p.id, paths)
                print(f"[OK]   Plugin '{p.id}' verified")
            except (PluginError, IntegrationError) as exc:
                print(f"[FAIL] Plugin '{p.id}': {exc}")
                ok = False
    else:
        print(f"[FAIL] Workspace missing: {paths['workspace']}")
        ok = False

    return 0 if ok else 1


def cmd_test(args: argparse.Namespace) -> int:
    if not run_engine_tests():
        return 1

    if not args.unit_only:
        run_live_workspace_test(
            args.workspace,
            feature_id=args.feature,
            keep_installed=args.keep,
        )
    return 0


# ---------------------------------------------------------------------------
# Parser Registry
# ---------------------------------------------------------------------------

def _add_ws_arg(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "-w",
        "--workspace",
        default=DEFAULT_SOURCES.default_workspace_name,
        help="Named workspace inside tests/workspaces/ (default: 'default')",
    )


def _register_install_cmd(sub: Any) -> None:
    p = sub.add_parser("install", help="Bootstrap upstream, workspace, and plugins")
    p.add_argument("target", nargs="?", default=None, help="Workspace name or path")
    _add_ws_arg(p)
    p.add_argument("--upstream-dir", type=Path, default=None, help="Custom pristine upstream path")
    p.add_argument("--build", action="store_true", help="Force C++ build after installing plugins")
    p.set_defaults(handler=cmd_install)


def _register_workspace_cmd(sub: Any) -> None:
    p_ws = sub.add_parser("workspace", help="Manage created workspaces")
    ws_sub = p_ws.add_subparsers(dest="workspace_command", required=True)

    p_rm = ws_sub.add_parser("remove", aliases=["rm"], help="Remove an existing workspace")
    p_rm.add_argument("target", nargs="?", default=None, help="Workspace name or path to remove")
    _add_ws_arg(p_rm)
    p_rm.add_argument("-y", "--yes", action="store_true", help="Skip confirmation prompt")
    p_rm.set_defaults(handler=cmd_workspace_remove)


def _register_start_cmd(sub: Any) -> None:
    p = sub.add_parser("start", help="Launch a workspace with Quickshell")
    p.add_argument("target", nargs="?", default=None, help="Workspace name or path (default: 'default')")
    _add_ws_arg(p)
    p.add_argument("qs_args", nargs=argparse.REMAINDER, help="Extra arguments forwarded to qs")
    p.set_defaults(handler=cmd_start)


def _register_stop_cmd(sub: argparse._SubParsersAction) -> None:
    p_stop = sub.add_parser("stop", help="Stop a running Uriel workspace")
    p_stop.add_argument(
        "workspace",
        nargs="?",
        default="default",
        help="Workspace name or path (default: default)",
    )
    p_stop.add_argument(
        "--all",
        action="store_true",
        help="Stop all running Quickshell instances",
    )
    p_stop.set_defaults(handler=cmd_stop)

def _register_upstream_cmd(sub: Any) -> None:
    p_up = sub.add_parser("upstream", help="Manage pristine Caelestia upstream")
    up_sub = p_up.add_subparsers(dest="upstream_command", required=True)
    for name, fn, help_txt in (
        ("verify", cmd_upstream_verify, "Verify pristine upstream integrity"),
        ("update", cmd_upstream_update, "Update upstream and safely rebuild workspace"),
    ):
        p = up_sub.add_parser(name, help=help_txt)
        _add_ws_arg(p)
        p.add_argument("--upstream-dir", type=Path, default=None, help="Custom pristine upstream path")
        p.set_defaults(handler=fn)


def _register_plugin_cmd(sub: Any) -> None:
    p_plug = sub.add_parser("plugin", aliases=["feature"], help="Manage Uriel plugins")
    plug_sub = p_plug.add_subparsers(dest="plugin_command", required=True)

    p_list = plug_sub.add_parser("list", help="List available and installed plugins")
    _add_ws_arg(p_list)
    p_list.set_defaults(handler=cmd_plugin_list)

    help_map = {
        "install": "Install or update one plugin, or all discovered plugins if no name is given",
        "remove": "Remove one plugin, or all installed plugins if no name is given",
    }

    for act in ("install", "verify", "remove", "enable", "disable"):
        p = plug_sub.add_parser(act, help=help_map.get(act, f"{act.capitalize()} a plugin"))
        if act in ("install", "remove"):
            p.add_argument(
                "name",
                nargs="?",
                default=None,
                help=(
                    "Plugin identifier (omit to install/update all discovered plugins)"
                    if act == "install"
                    else "Plugin identifier (omit to remove all installed plugins)"
                ),
            )
            if act == "install":
                p.add_argument(
                    "--build",
                    action="store_true",
                    help="Automatically rebuild C++ plugins if required",
                )
        else:
            p.add_argument("name", help="Plugin identifier (e.g. shimeji)")
        _add_ws_arg(p)
        p.set_defaults(handler=cmd_plugin_action)

def _register_misc_cmds(sub: Any) -> None:
    p_build = sub.add_parser("build", help="Compile Caelestia C++ plugins in workspace")
    _add_ws_arg(p_build)
    p_build.add_argument("--clean", action="store_true", help="Wipe build directory before configuring")
    p_build.set_defaults(handler=cmd_build)

    p_doc = sub.add_parser("doctor", help="Run full diagnostics on workspace, upstream, and plugins")
    _add_ws_arg(p_doc)
    p_doc.add_argument("--upstream-dir", type=Path, default=None, help="Custom pristine upstream path")
    p_doc.set_defaults(handler=cmd_doctor)

    p_test = sub.add_parser("test", help="Run Uriel engine self-tests and live workspace checks")
    _add_ws_arg(p_test)
    p_test.add_argument("--unit-only", action="store_true", help="Run only fast offline engine tests")
    p_test.add_argument("--feature", default=None, help="Install, verify, and remove a feature in the test workspace")
    p_test.add_argument("--keep", action="store_true", help="Keep the tested feature installed instead of removing it")
    p_test.set_defaults(handler=cmd_test)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="uriel",
        description="Caelestia extension and migration manager",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    _register_install_cmd(sub)
    _register_workspace_cmd(sub)
    _register_start_cmd(sub)
    _register_stop_cmd(sub)
    _register_upstream_cmd(sub)
    _register_plugin_cmd(sub)
    _register_misc_cmds(sub)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        return args.handler(args)
    except (CLIError, IntegrationError, UpstreamError, WorkspaceError, PluginError, BuildError) as exc:
        print(f"\nUriel error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nInterrupted.", file=sys.stderr)
        return 130
    except Exception as exc:
        print(f"\nUnexpected error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
