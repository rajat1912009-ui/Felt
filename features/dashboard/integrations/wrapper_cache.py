

from __future__ import annotations

from pathlib import Path

from uriel.core.integration import IntegrationContext

from .validation import (
    read_upstream_text,
    require_unique,
    validate_replacement,
)


RELATIVE_PATH = "modules/dashboard/Wrapper.qml"

PROPERTY_ANCHOR = (
    "    readonly property bool shouldBeActive: "
    "screenState.dashboard && Config.dashboard.enabled\n"
)

LOADER_ACTIVE_BEFORE = (
    "        active: root.shouldBeActive || root.visible\n"
)

LOADER_ACTIVE_AFTER = (
    "        active: root.hasOpened || root.shouldBeActive || root.visible\n"
)

CACHE_STATE_BLOCK = """    property bool hasOpened: false

    onShouldBeActiveChanged: {
        if (shouldBeActive)
            hasOpened = true;
    }

    Component.onCompleted: {
        if (shouldBeActive)
            hasOpened = true;
    }
"""


def validate(workspace: Path) -> None:
    """
    Validate the upstream Wrapper.qml interface.

    Args:
        workspace: Selected Caelestia checkout.

    Returns:
        None.

    Raises:
        RuntimeError: If the expected property or Loader expression is
            missing or ambiguous.

    Side effects:
        Reads Wrapper.qml.
    """
    source_text = read_upstream_text(workspace, RELATIVE_PATH)

    require_unique(
        source_text,
        PROPERTY_ANCHOR,
        "Dashboard wrapper cache insertion anchor",
    )

    validate_replacement(
        source_text,
        LOADER_ACTIVE_BEFORE,
        LOADER_ACTIVE_AFTER,
        "Dashboard wrapper Loader activation",
    )


def stage(context: IntegrationContext, workspace: Path) -> None:
    """
    Stage dashboard-level lazy caching.

    Args:
        context: Active dashboard IntegrationContext transaction.
        workspace: Selected Caelestia checkout. Already validated.

    Returns:
        None.

    Raises:
        IntegrationError: If the integration engine rejects the block
            or replacement.

    Side effects:
        Queues one managed block and one exact replacement.
    """
    context.add_block(
        RELATIVE_PATH,
        key="dashboard.wrapper-cache-state",
        anchor=PROPERTY_ANCHOR,
        body=CACHE_STATE_BLOCK,
        position="after",
        comment="//",
    )

    context.replace_text(
        RELATIVE_PATH,
        key="dashboard.wrapper-loader-cache",
        before=LOADER_ACTIVE_BEFORE,
        after=LOADER_ACTIVE_AFTER,
    )
