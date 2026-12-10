
from __future__ import annotations

from pathlib import Path

from uriel.core.integration import IntegrationContext


FEATURE_ID = "cliconfig"
PAYLOAD_ROOT = Path(__file__).resolve().parent / "payload"

PLUGIN_META = {
    "name": "CLI Configuration",
    "version": "0.1.0",
    "description": "Edit Caelestia CLI configuration from Nexus.",
    "requires_build": False,
    "config_paths": [],
}

UPSTREAM_FILES = (
    "modules/nexus/PageRegistry.qml",
    "modules/nexus/PageCompRegistry.qml",
)

PAGE_REGISTRY = "modules/nexus/PageRegistry.qml"
PAGE_COMP_REGISTRY = "modules/nexus/PageCompRegistry.qml"

IMPORT_ANCHOR = "import qs.modules.nexus.pages.apps\n"
SHELL_ANCHOR = "        // Shell\n"

REQUIRED_PAYLOAD_FILES = (
    "modules/nexus/pages/cli/CliConfigPage.qml",
    "modules/nexus/pages/cli/ConfigStore.qml",
    "modules/nexus/pages/cli/JsonObjectEditor.qml",
    "modules/nexus/pages/cli/JsonArrayEditor.qml",
    "modules/nexus/pages/cli/JsonValueEditor.qml",
)


def _payload_files() -> tuple[str, ...]:
    """Return payload file paths relative to PAYLOAD_ROOT.

    Inputs: None.
    Output: Sorted tuple of POSIX-relative paths.
    Failure: Returns an empty tuple if the payload directory is missing.
    Side effects: None.
    """
    if not PAYLOAD_ROOT.is_dir():
        return ()

    return tuple(
        path.relative_to(PAYLOAD_ROOT).as_posix()
        for path in sorted(PAYLOAD_ROOT.rglob("*"))
        if path.is_file()
    )


def _validate_payload(payload_files: tuple[str, ...]) -> None:
    """Reject incomplete feature payloads before queuing workspace changes.

    Inputs: Tuple of relative payload paths.
    Output: None.
    Failure: Raises RuntimeError listing missing required files.
    Side effects: None.
    """
    missing = sorted(set(REQUIRED_PAYLOAD_FILES) - set(payload_files))

    if missing:
        raise RuntimeError(
            f"[{FEATURE_ID}] Incomplete payload. Missing files:\n"
            + "\n".join(f"  {path}" for path in missing)
        )


def _validate_upstream(workspace: Path) -> None:
    """Validate upstream files and all insertion anchors.

    Inputs: Existing Caelestia workspace path.
    Output: None.
    Failure: Raises RuntimeError if files or unique anchors are missing.
    Side effects: Reads upstream files only.
    """
    missing = [
        relative_path
        for relative_path in UPSTREAM_FILES
        if not (workspace / relative_path).is_file()
    ]

    if missing:
        raise RuntimeError(
            f"[{FEATURE_ID}] Missing upstream files:\n"
            + "\n".join(f"  {path}" for path in missing)
        )

    page_registry_text = (workspace / PAGE_REGISTRY).read_text(
        encoding="utf-8"
    )
    page_comp_registry_text = (workspace / PAGE_COMP_REGISTRY).read_text(
        encoding="utf-8"
    )

    anchors = (
        (page_registry_text, SHELL_ANCHOR, PAGE_REGISTRY),
        (page_comp_registry_text, SHELL_ANCHOR, PAGE_COMP_REGISTRY),
        (page_comp_registry_text, IMPORT_ANCHOR, PAGE_COMP_REGISTRY),
    )

    for source_text, anchor, relative_path in anchors:
        if source_text.count(anchor) != 1:
            raise RuntimeError(
                f"[{FEATURE_ID}] Expected exactly one anchor "
                f"{anchor.strip()!r} in {relative_path}."
            )


def install(
    workspace: Path,
    *,
    state_home: Path | None = None,
) -> bool:
    """Install the CLI Configuration Nexus page.

    Inputs: Caelestia workspace path and optional ledger state directory.
    Output: True after successful installation; False for an empty payload.
    Failure: Raises for an invalid workspace, incomplete payload, or changed
             upstream interfaces.
    Side effects: Adds payload files and ledger-managed QML blocks atomically.
    """
    workspace = workspace.resolve()

    if not workspace.is_dir():
        raise FileNotFoundError(
            f"[{FEATURE_ID}] Workspace does not exist: {workspace}"
        )

    payload_files = _payload_files()

    if not payload_files:
        print(f"[{FEATURE_ID}] Payload is empty. Nothing installed.")
        return False

    _validate_payload(payload_files)
    _validate_upstream(workspace)

    ctx = IntegrationContext(
        workspace,
        FEATURE_ID,
        state_home=state_home,
    )

    for relative_path in payload_files:
        ctx.add_file(
            PAYLOAD_ROOT / relative_path,
            relative_path,
        )

    ctx.add_block(
        PAGE_COMP_REGISTRY,
        key=f"{FEATURE_ID}.qml-import",
        anchor=IMPORT_ANCHOR,
        body="import qs.modules.nexus.pages.cli\n",
        position="after",
        comment="//",
    )

    ctx.add_block(
        PAGE_REGISTRY,
        key=f"{FEATURE_ID}.page-entry",
        anchor=SHELL_ANCHOR,
        body=(
            '        {\n'
            '            label: Tr.tr("CLI Configuration"),\n'
            '            icon: "terminal",\n'
            '            description: Tr.tr("Edit CLI configuration"),\n'
            '            category: "system"\n'
            '        },\n\n'
        ),
        position="before",
        comment="//",
    )

    ctx.add_block(
        PAGE_COMP_REGISTRY,
        key=f"{FEATURE_ID}.page-component",
        anchor=SHELL_ANCHOR,
        body=(
            "        Component {\n"
            "            StackPage {\n"
            "                Component {\n"
            "                    CliConfigPage {}\n"
            "                }\n"
            "            }\n"
            "        },\n\n"
        ),
        position="before",
        comment="//",
    )

    ctx.install()

    print(f"[{FEATURE_ID}] Installed successfully.")
    return True


def verify(
    workspace: Path,
    *,
    state_home: Path | None = None,
) -> None:
    """Verify this feature's ledger-tracked workspace contributions.

    Inputs: Caelestia workspace path and optional ledger state directory.
    Output: None.
    Failure: Raises if tracked files or blocks are missing or modified.
    Side effects: Reads workspace and ledger state.
    """
    IntegrationContext(
        workspace.resolve(),
        FEATURE_ID,
        state_home=state_home,
    ).verify()


def remove(
    workspace: Path,
    *,
    state_home: Path | None = None,
) -> None:
    """Remove this feature's ledger-tracked workspace contributions.

    Inputs: Caelestia workspace path and optional ledger state directory.
    Output: None.
    Failure: Raises if tracked contributions were externally modified.
    Side effects: Reverts this feature's files and QML blocks only.
    """
    IntegrationContext(
        workspace.resolve(),
        FEATURE_ID,
        state_home=state_home,
    ).remove()


uninstall = remove

