from __future__ import annotations

from pathlib import Path

from uriel.core.integration import IntegrationContext

from .integrations import dashboard, nexus

FEATURE_ID = "notes"
FEATURE_ROOT = Path(__file__).resolve().parent
PAYLOAD_ROOT = FEATURE_ROOT / "payload"

PLUGIN_META = {
    "name": "Notes",
    "version": "0.1.1",
    "description": "Markdown notes in the Caelestia dashboard with a Nexus information page.",
    "requires_build": False,
    "config_paths": [],
}

INTEGRATIONS = (dashboard, nexus)


def _payload_files() -> tuple[str, ...]:
    """Enumerate feature payload files in stable relative-path order.

    Input: none; PAYLOAD_ROOT is the feature's local payload directory.
    Output: tuple of POSIX paths relative to PAYLOAD_ROOT.
    Failure: returns an empty tuple when the payload directory is absent.
    Side effects: reads filesystem metadata only.
    """
    if not PAYLOAD_ROOT.is_dir():
        return ()
    return tuple(
        path.relative_to(PAYLOAD_ROOT).as_posix()
        for path in sorted(PAYLOAD_ROOT.rglob("*"))
        if path.is_file()
    )


def install(workspace: Path, *, state_home: Path | None = None) -> bool:
    """Install Notes payload and integrations as one ledger-managed transaction.

    Input: workspace is the selected Caelestia checkout; state_home optionally
        selects Uriel's ledger directory.
    Output: True after a successful commit, False when the payload is incomplete.
    Failure: raises for invalid workspace, missing payload, incompatible upstream,
        or IntegrationContext errors before/while committing.
    Side effects: adds exclusive QML payload files and reversible dashboard/Nexus
        registrations to the selected workspace. User note files are not touched.
    """
    workspace = workspace.resolve()
    if not workspace.is_dir():
        raise FileNotFoundError(f"Workspace does not exist: {workspace}")

    payload_files = _payload_files()
    if not payload_files:
        print(f"[{FEATURE_ID}] Payload is empty. Nothing installed.")
        return False

    for integration in INTEGRATIONS:
        integration.validate(workspace)

    context = IntegrationContext(
        workspace,
        FEATURE_ID,
        state_home=state_home,
    )

    for relative_path in payload_files:
        context.add_file(PAYLOAD_ROOT / relative_path, relative_path)

    for integration in INTEGRATIONS:
        integration.stage(context, workspace)

    context.install()
    print(f"[{FEATURE_ID}] Installed successfully.")
    return True


def verify(workspace: Path, *, state_home: Path | None = None) -> None:
    """Verify Notes-owned files and registrations.

    Input: workspace path and optional Uriel ledger directory.
    Output: None.
    Failure: raises when any Notes-owned contribution is missing or modified.
    Side effects: reads workspace and ledger state only.
    """
    IntegrationContext(
        workspace.resolve(),
        FEATURE_ID,
        state_home=state_home,
    ).verify()


def remove(workspace: Path, *, state_home: Path | None = None) -> None:
    """Remove Notes integrations while preserving the user's Markdown notes.

    Input: workspace path and optional Uriel ledger directory.
    Output: None.
    Failure: raises when an owned contribution was externally modified.
    Side effects: reverts Notes-owned workspace contributions; never removes
        Paths.state/notes or the legacy notes_tab.json file.
    """
    IntegrationContext(
        workspace.resolve(),
        FEATURE_ID,
        state_home=state_home,
    ).remove()


uninstall = remove
