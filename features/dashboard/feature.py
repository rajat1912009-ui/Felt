

from __future__ import annotations

from pathlib import Path

from uriel.core.integration import IntegrationContext

from .integrations import (
    tab_cache,
    tab_registry,
    wrapper_cache,
)


FEATURE_ID = "dashboard"
PAYLOAD_ROOT = Path(__file__).resolve().parent / "payload"

PLUGIN_META = {
    "name": "Dashboard",
    "version": "0.2.0",
    "description": "Dashboard lifecycle, tab caching, and extensible tab registration",
    "requires_build": False,
    "config_paths": [],
}

INTEGRATIONS = (
    wrapper_cache,
    tab_cache,
    tab_registry,
)


def install(workspace: Path, *, state_home: Path | None = None) -> bool:
    """
    Install all dashboard integrations as one transaction.

    Args:
        workspace: Path to the selected Caelestia checkout.
        state_home: Optional path to Uriel's integration state directory.

    Returns:
        True when installation succeeds.

    Raises:
        FileNotFoundError: If the workspace does not exist.
        RuntimeError: If an upstream interface or anchor is missing,
            ambiguous, or incompatible.

    Side effects:
        Stages and commits ledger-managed QML modifications.
    """
    workspace = workspace.resolve()

    if not workspace.is_dir():
        raise FileNotFoundError(
            f"Workspace does not exist: {workspace}"
        )

    # Validate every integration before staging any changes.
    for integration in INTEGRATIONS:
        integration.validate_upstream(workspace)

    context = IntegrationContext(
        workspace,
        FEATURE_ID,
        state_home=state_home,
    )

    for integration in INTEGRATIONS:
        integration.stage(context)

    context.install()

    print(f"[{FEATURE_ID}] Installed successfully.")
    return True


def verify(workspace: Path, *, state_home: Path | None = None) -> None:
    """
    Verify all ledger-managed dashboard contributions.

    Args:
        workspace: Path to the selected Caelestia checkout.
        state_home: Optional Uriel state directory.

    Returns:
        None.

    Raises:
        IntegrationError: If a managed contribution is missing or modified.

    Side effects:
        Reads integration state and workspace files.
    """
    IntegrationContext(
        workspace.resolve(),
        FEATURE_ID,
        state_home=state_home,
    ).verify()


def remove(workspace: Path, *, state_home: Path | None = None) -> None:
    """
    Revert dashboard contributions without modifying user configuration.

    Args:
        workspace: Path to the selected Caelestia checkout.
        state_home: Optional Uriel state directory.

    Returns:
        None.

    Raises:
        IntegrationError: If managed contributions cannot be safely reverted.

    Side effects:
        Removes ledger-owned blocks and restores replaced upstream fragments.
    """
    IntegrationContext(
        workspace.resolve(),
        FEATURE_ID,
        state_home=state_home,
    ).remove()


uninstall = remove
