

from __future__ import annotations

from pathlib import Path

from uriel.core.integration import IntegrationContext

FEATURE_ROOT = Path(__file__).resolve().parents[1]
PAYLOAD_ROOT = FEATURE_ROOT / "payload"

CALENDAR_PATH = "modules/dashboard/dash/Calendar.qml"
ENTRIES_PATH = "modules/dashboard/dash/CalendarEntries.qml"
PASTAFARIAN_PATH = "modules/dashboard/dash/PastafarianCalendar.qml"

REQUIRED_UPSTREAM_ANCHORS = (
    "property date currentDate: screenState.dashboardDate",
    "MonthGrid {\n                id: grid",
    "MaterialShape {\n                id: todayIndicator",
)


def _read_payload(relative_path: str) -> str:
    """Read a required QML payload file.

    Input: payload-relative path as a string.
    Output: UTF-8 source text.
    Failure: raises FileNotFoundError for a missing payload.
    Side effects: filesystem read only.
    """
    path = PAYLOAD_ROOT / relative_path
    if not path.is_file():
        raise FileNotFoundError(f"Dashboard calendar payload is missing: {path}")
    return path.read_text(encoding="utf-8")


def validate(workspace: Path) -> None:
    """Validate the upstream calendar and all required payload files.

    Input: selected Caelestia workspace path.
    Output: None.
    Failure: raises RuntimeError or FileNotFoundError before staging.
    Side effects: filesystem reads only.
    """
    upstream_path = workspace / CALENDAR_PATH
    if not upstream_path.is_file():
        raise RuntimeError(f"Upstream calendar is missing: {upstream_path}")

    upstream_text = upstream_path.read_text(encoding="utf-8")

    for anchor in REQUIRED_UPSTREAM_ANCHORS:
        if upstream_text.count(anchor) != 1:
            raise RuntimeError(
                "Unsupported upstream calendar structure. "
                f"Expected exactly one occurrence of: {anchor!r}"
            )

    _read_payload(CALENDAR_PATH)
    _read_payload(ENTRIES_PATH)
    _read_payload(PASTAFARIAN_PATH)


def stage(ctx: IntegrationContext, workspace: Path) -> None:
    """Stage calendar files and the reversible upstream calendar replacement.

    Input: active IntegrationContext and selected workspace.
    Output: None.
    Failure: propagates IntegrationContext errors.
    Side effects: queues ledger-tracked files and a reversible text replacement.
    """
    upstream_path = workspace / CALENDAR_PATH
    upstream_text = upstream_path.read_text(encoding="utf-8")

    calendar_text = _read_payload(CALENDAR_PATH)

    ctx.add_file(PAYLOAD_ROOT / ENTRIES_PATH, ENTRIES_PATH)
    ctx.add_file(PAYLOAD_ROOT / PASTAFARIAN_PATH, PASTAFARIAN_PATH)

    ctx.replace_text(
        CALENDAR_PATH,
        key="dashboard.calendar-ui",
        before=upstream_text,
        after=calendar_text,
    )
