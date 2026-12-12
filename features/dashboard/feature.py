

from __future__ import annotations

from pathlib import Path

from uriel.core.integration import IntegrationContext

from .integrations import calendar, tab_cache, tab_registry, wrapper_cache

FEATURE_ID = "dashboard"

PLUGIN_META = {
    "name": "Dashboard Enhancements",
    "version": "0.3.0",
    "description": "Dashboard caching, extensible tabs, and an enhanced calendar",
    "requires_build": False,
    "config_paths": [],
}

INTEGRATIONS = (
    wrapper_cache,
    tab_cache,
    tab_registry,
    calendar,
)


def install(workspace: Path, *, state_home: Path | None = None) -> bool:
    """Install all dashboard integrations transactionally.

    Input: workspace path and optional Uriel state directory.
    Output: True after a successful installation.
    Failure: raises for missing workspace, invalid upstream structure, or integration errors.
    Side effects: stages and commits ledger-tracked QML changes.
    """
    workspace = workspace.resolve()

    if not workspace.is_dir():
        raise FileNotFoundError(f"Workspace does not exist: {workspace}")

    for integration in INTEGRATIONS:
        integration.validate(workspace)

    ctx = IntegrationContext(
        workspace,
        FEATURE_ID,
        state_home=state_home,
    )

    for integration in INTEGRATIONS:
        integration.stage(ctx, workspace)

    ctx.install()
    print(f"[{FEATURE_ID}] Installed successfully.")
    return True


def verify(workspace: Path, *, state_home: Path | None = None) -> None:
    """Verify all dashboard-owned changes.

    Input: workspace path and optional Uriel state directory.
    Output: None.
    Failure: raises if a tracked contribution is missing or modified.
    Side effects: filesystem reads only.
    """
    IntegrationContext(
        workspace.resolve(),
        FEATURE_ID,
        state_home=state_home,
    ).verify()


def remove(workspace: Path, *, state_home: Path | None = None) -> None:
    """Remove dashboard-owned changes without deleting user calendar entries.

    Input: workspace path and optional Uriel state directory.
    Output: None.
    Failure: raises if a tracked contribution was externally modified.
    Side effects: reverts ledger-tracked workspace changes.
    """
    IntegrationContext(
        workspace.resolve(),
        FEATURE_ID,
        state_home=state_home,
    ).remove()


uninstall = remove
