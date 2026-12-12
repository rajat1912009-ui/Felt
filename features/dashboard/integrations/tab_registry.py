

from __future__ import annotations

from pathlib import Path

from uriel.core.integration import IntegrationContext

from .validation import (
    read_upstream_text,
    require_unique,
)


RELATIVE_PATH = "modules/dashboard/Content.qml"


EXTENSION_PROPERTY_ANCHOR = (
    "    required property FileDialog facePicker\n"
)

TAB_LIST_ANCHOR = (
    "        return allTabs.filter(tab => tab.enabled);\n"
)

COMPONENT_ANCHOR = (
    "            Behavior on contentX {\n"
)


EXTENSION_PROPERTY_BLOCK = """    readonly property var extensionTabs: [
        // Register additional dashboard tab descriptors here.
        //
        // Each descriptor must provide:
        // component: a Component declared in the Flickable below.
        // iconName: Material Symbols icon name.
        // text: translated tab label.
        // enabled: boolean controlling whether the tab is registered.
    ]
"""


TAB_LIST_BLOCK = """        root.extensionTabs.forEach(tab => allTabs.push(tab));
"""


EXTENSION_COMPONENTS_BLOCK = """            // Declare additional dashboard tab Components here.
"""


def validate(workspace: Path) -> None:
    """
    Validate the upstream dashboard tab-registration interface.

    Args:
        workspace: Selected Caelestia checkout.

    Returns:
        None.

    Raises:
        RuntimeError: If required anchors are missing, ambiguous, or the
            extension interface already exists upstream.

    Side effects:
        Reads modules/dashboard/Content.qml.
    """
    source_text = read_upstream_text(
        workspace,
        RELATIVE_PATH,
    )

    anchors = (
        (
            EXTENSION_PROPERTY_ANCHOR,
            "Dashboard extension property anchor",
        ),
        (
            TAB_LIST_ANCHOR,
            "Dashboard tab-list insertion anchor",
        ),
        (
            COMPONENT_ANCHOR,
            "Dashboard component insertion anchor",
        ),
    )

    for anchor, description in anchors:
        require_unique(
            source_text,
            anchor,
            description,
        )

    if "readonly property var extensionTabs:" in source_text:
        raise RuntimeError(
            "Dashboard extension registry already exists upstream. "
            "Review the upstream implementation before installing."
        )

    if "root.extensionTabs.forEach(tab => allTabs.push(tab));" in source_text:
        raise RuntimeError(
            "Dashboard extension registration statement already exists."
        )


def stage(context: IntegrationContext, workspace: Path) -> None:
    """
    Stage the dashboard tab-registration extension points.

    Args:
        context: Active dashboard IntegrationContext transaction.
        workspace: Selected Caelestia checkout. Already validated.

    Returns:
        None.

    Raises:
        IntegrationError: If the integration engine rejects a managed block.

    Side effects:
        Queues three independently managed blocks in Content.qml.
    """
    context.add_block(
        RELATIVE_PATH,
        key="dashboard.tab-extension-property",
        anchor=EXTENSION_PROPERTY_ANCHOR,
        body=EXTENSION_PROPERTY_BLOCK,
        position="after",
        comment="//",
    )

    context.add_block(
        RELATIVE_PATH,
        key="dashboard.tab-extension-list",
        anchor=TAB_LIST_ANCHOR,
        body=TAB_LIST_BLOCK,
        position="before",
        comment="//",
    )

    context.add_block(
        RELATIVE_PATH,
        key="dashboard.tab-extension-components",
        anchor=COMPONENT_ANCHOR,
        body=EXTENSION_COMPONENTS_BLOCK,
        position="before",
        comment="//",
    )
