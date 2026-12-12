

from __future__ import annotations

from pathlib import Path

from uriel.core.integration import IntegrationContext

from .validation import (
    read_upstream_text,
    require_unique,
    validate_replacement,
)


RELATIVE_PATH = "modules/dashboard/Content.qml"

DELEGATE_ANCHOR = (
    "                        required property var modelData\n"
)

TAB_CACHE_BLOCK = """                        property bool hasLoaded: false

                        readonly property bool shouldBeLoaded: {
                            if (index === view.currentIndex)
                                return true;

                            const vx = Math.floor(view.visibleArea.xPosition * view.contentWidth);
                            const vex = Math.floor(vx + view.visibleArea.widthRatio * view.contentWidth);

                            return (vx >= x && vx <= x + implicitWidth)
                                || (vex >= x && vex <= x + implicitWidth);
                        }

                        active: hasLoaded || shouldBeLoaded

                        onShouldBeLoadedChanged: {
                            if (shouldBeLoaded)
                                hasLoaded = true;
                        }
"""

TAB_COMPLETION_BEFORE = """                        Component.onCompleted: active = Qt.binding(() => {
                            if (index === view.currentIndex)
                                return true;
                            const vx = Math.floor(view.visibleArea.xPosition * view.contentWidth);
                            const vex = Math.floor(vx + view.visibleArea.widthRatio * view.contentWidth);
                            return (vx >= x && vx <= x + implicitWidth) || (vex >= x && vex <= x + implicitWidth);
                        })
"""

TAB_COMPLETION_AFTER = """                        Component.onCompleted: {
                            if (shouldBeLoaded)
                                hasLoaded = true;
                        }
"""


def validate(workspace: Path) -> None:
    """
    Validate the upstream dashboard tab Loader interface.

    Args:
        workspace: Selected Caelestia checkout.

    Returns:
        None.

    Raises:
        RuntimeError: If the delegate anchor or original activation logic
            is missing or ambiguous.

    Side effects:
        Reads Content.qml.
    """
    source_text = read_upstream_text(workspace, RELATIVE_PATH)

    require_unique(
        source_text,
        DELEGATE_ANCHOR,
        "Dashboard tab cache insertion anchor",
    )

    validate_replacement(
        source_text,
        TAB_COMPLETION_BEFORE,
        TAB_COMPLETION_AFTER,
        "Dashboard tab Loader activation",
    )


def stage(context: IntegrationContext, workspace: Path) -> None:
    """
    Stage lazy loading with persistent per-tab caching.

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
        key="dashboard.tab-cache-state",
        anchor=DELEGATE_ANCHOR,
        body=TAB_CACHE_BLOCK,
        position="after",
        comment="//",
    )

    context.replace_text(
        RELATIVE_PATH,
        key="dashboard.tab-loader-cache",
        before=TAB_COMPLETION_BEFORE,
        after=TAB_COMPLETION_AFTER,
    )
