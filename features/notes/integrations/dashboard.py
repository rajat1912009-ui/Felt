"""Dashboard tab registration and keyboard-focus integration for Notes."""

from __future__ import annotations

from pathlib import Path

from uriel.core.integration import IntegrationContext

CONTENT_PATH = "modules/dashboard/Content.qml"
WINDOW_PATH = "modules/drawers/ContentWindow.qml"

TAB_ARRAY_END_ANCHOR = "        ];\n"
COMPONENT_ANCHOR = "            onDragEnded: {\n"
KEYBOARD_FOCUS_BEFORE = (
    "    WlrLayershell.keyboardFocus: screenState.launcher || screenState.session "
    "? WlrKeyboardFocus.OnDemand : WlrKeyboardFocus.None\n"
)
KEYBOARD_FOCUS_AFTER = (
    "    WlrLayershell.keyboardFocus: screenState.launcher || screenState.session "
    "|| screenState.dashboard ? WlrKeyboardFocus.OnDemand : WlrKeyboardFocus.None\n"
)

TAB_ENTRY_BLOCK = '''        allTabs.push({
            component: notesComponent,
            iconName: "sticky_note_2",
            text: Tr.tr("Notes"),
            enabled: true
        });
'''

TAB_COMPONENT_BLOCK = '''            Component {
                id: notesComponent

                NotesTab {}
            }
'''


def _read_required(workspace: Path, relative_path: str) -> str:
    """Read a required upstream file as UTF-8 text.

    Input: workspace is the selected checkout; relative_path is checkout-relative.
    Output: decoded file contents.
    Failure: raises FileNotFoundError or OSError with the affected path.
    Side effects: reads one upstream file.
    """
    source_path = workspace / relative_path
    if not source_path.is_file():
        raise FileNotFoundError(f"Notes integration requires upstream file: {source_path}")
    return source_path.read_text(encoding="utf-8")


def _require_unique(source_text: str, anchor: str, description: str) -> None:
    """Require one exact upstream insertion/replacement anchor.

    Input: source_text and anchor are strings; description identifies the interface.
    Output: None when the anchor occurs exactly once.
    Failure: raises RuntimeError when the anchor is missing or ambiguous.
    Side effects: none.
    """
    occurrences = source_text.count(anchor)
    if occurrences != 1:
        raise RuntimeError(
            f"Expected exactly one {description}; found {occurrences} occurrences."
        )


def validate(workspace: Path) -> None:
    """Validate dashboard registration and keyboard-focus interfaces.

    Input: selected Caelestia workspace path.
    Output: None.
    Failure: raises for missing files, changed anchors, or an existing Notes registration.
    Side effects: reads Content.qml and ContentWindow.qml only.
    """
    content_text = _read_required(workspace, CONTENT_PATH)
    window_text = _read_required(workspace, WINDOW_PATH)

    _require_unique(content_text, TAB_ARRAY_END_ANCHOR, "dashboard tab-array end anchor")
    _require_unique(content_text, COMPONENT_ANCHOR, "dashboard component anchor")
    _require_unique(window_text, KEYBOARD_FOCUS_BEFORE, "dashboard keyboard-focus expression")

    if "notesComponent" in content_text or "NotesTab {}" in content_text:
        raise RuntimeError("A Notes dashboard component already exists upstream.")
    if "screenState.dashboard ? WlrKeyboardFocus.OnDemand" in window_text:
        raise RuntimeError("Dashboard keyboard focus is already enabled upstream.")


def stage(context: IntegrationContext, workspace: Path) -> None:
    """Stage Notes as sibling dashboard blocks and a reversible focus replacement.

    Input: active IntegrationContext and its already-validated workspace.
    Output: None.
    Failure: propagates IntegrationContext staging errors.
    Side effects: queues two managed QML blocks and one exact text replacement.
    """
    context.add_block(
        CONTENT_PATH,
        key="notes.dashboard-tab-entry",
        anchor=TAB_ARRAY_END_ANCHOR,
        body=TAB_ENTRY_BLOCK,
        position="after",
        comment="//",
    )
    context.add_block(
        CONTENT_PATH,
        key="notes.dashboard-tab-component",
        anchor=COMPONENT_ANCHOR,
        body=TAB_COMPONENT_BLOCK,
        position="before",
        comment="//",
    )
    context.replace_text(
        WINDOW_PATH,
        key="notes.dashboard-keyboard-focus",
        before=KEYBOARD_FOCUS_BEFORE,
        after=KEYBOARD_FOCUS_AFTER,
    )
