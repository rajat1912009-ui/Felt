"""Nexus settings-page registration for the Notes feature."""

from __future__ import annotations

from pathlib import Path

from uriel.core.integration import IntegrationContext
from uriel.core.nexus import register_background_page


def validate(workspace: Path) -> None:
    """Validate that the selected workspace has a Nexus source tree.

    Input: selected Caelestia workspace path.
    Output: None.
    Failure: raises FileNotFoundError when the Nexus registry is absent.
    Side effects: checks filesystem metadata only; detailed anchors are validated
        by Uriel's register_background_page helper during staging.
    """
    required_paths = (
        workspace / "modules/nexus/PageRegistry.qml",
        workspace / "modules/nexus/PageCompRegistry.qml",
    )
    missing_paths = [path for path in required_paths if not path.is_file()]
    if missing_paths:
        rendered = "\n".join(f"  {path}" for path in missing_paths)
        raise FileNotFoundError(f"Notes requires the Nexus page registry:\n{rendered}")


def stage(context: IntegrationContext, workspace: Path) -> None:
    """Register Notes in Nexus through Uriel's shared page helper.

    Input: active IntegrationContext and selected Caelestia workspace.
    Output: None.
    Failure: propagates validation or staging errors from the Nexus helper.
    Side effects: queues shared Nexus registration blocks; it does not modify
        another feature's managed blocks.
    """
    register_background_page(
        context,
        workspace,
        feature_id="notes",
        component="NotesPage",
        icon="sticky_note_2",
        title='qsTr("Notes")',
        subtext='qsTr("Markdown notes for the dashboard")',
        qml_import=None,
    )
