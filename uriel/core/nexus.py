from __future__ import annotations

import json
import re

from pathlib import Path

from uriel.core.integration import IntegrationContext


TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"

BG_PAGE_TEMPLATE = TEMPLATES_DIR / "BackgroundPage.qml"
BG_STACK_TEMPLATE = TEMPLATES_DIR / "BackgroundStack.qml"

BG_PAGE_REL = "modules/nexus/pages/background/BackgroundPage.qml"
BG_STACK_REL = "modules/nexus/pages/background/BackgroundStack.qml"

_SHELL_FEATURE_ID = "nexus_background"

_FEATURE_ID_PATTERN = re.compile(r"^[A-Za-z0-9_]+$")
_COMPONENT_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

_WALLSTYLE_ANCHOR = (
    '        {\n'
    '            label: Tr.tr("Wallpaper & style"),\n'
    '            icon: "palette",\n'
    '            description: Tr.tr("Wallpaper, fonts, colours"),\n'
    '            category: "appearance"\n'
    '        },\n'
)

_COMP_IMPORT_ANCHOR = "import qs.modules.nexus.pages.wallandstyle\n"

_CONNECTIVITY_ANCHOR = (
    "        // Connectivity\n"
    "        Component {\n"
    "            // Network"
)

_SUBPAGE_ANCHOR = "    // @uriel:background-subpages\n"
_BG_IMPORT_ANCHOR = "// @uriel:background-imports\n"
_BG_ROWS_ANCHOR = "        // @uriel:background-rows\n"


class NexusError(ValueError):
    """A Nexus registration request is invalid."""


def _validate_registration(
    *,
    feature_id: str,
    component: str,
    icon: str,
) -> str:
    """
    Validate values used to generate QML identifiers and string literals.

    Inputs:
        feature_id: Feature identifier.
        component: QML component type name.
        icon: Material Symbols icon name.

    Returns:
        A safely quoted QML string literal for the icon.

    Failures:
        Raises NexusError for invalid identifiers or an empty icon.

    Side effects:
        None.
    """
    if not isinstance(feature_id, str) or not _FEATURE_ID_PATTERN.fullmatch(
        feature_id
    ):
        raise NexusError(
            f"Feature ID cannot be used in a QML identifier: {feature_id!r}. "
            "Use only letters, digits, and underscores."
        )

    if not isinstance(component, str) or not _COMPONENT_PATTERN.fullmatch(
        component
    ):
        raise NexusError(
            f"Invalid QML component name: {component!r}"
        )

    if not isinstance(icon, str) or not icon.strip():
        raise NexusError("Nexus icon name cannot be empty.")

    return json.dumps(icon, ensure_ascii=False)


def _ensure_background_shell(
    workspace: Path,
    *,
    state_home: Path | None = None,
) -> None:
    """
    Ensure the shared Background elements category and component exist.

    Inputs:
        workspace: Caelestia source workspace.
        state_home: Optional Uriel state directory.

    Output:
        None.

    Failures:
        Propagates filesystem and integration errors.

    Side effects:
        May install shared QML templates and registry contributions
        under the nexus_background ledger entry.
    """
    comp_reg_path = workspace / "modules/nexus/PageCompRegistry.qml"
    page_reg_path = workspace / "modules/nexus/PageRegistry.qml"

    comp_reg = comp_reg_path.read_text(encoding="utf-8")

    if "BackgroundStack {}" in comp_reg:
        return

    shell_ctx = IntegrationContext(
        workspace,
        _SHELL_FEATURE_ID,
        state_home=state_home,
    )

    shell_ctx.ensure_shared_file(
        BG_PAGE_TEMPLATE,
        BG_PAGE_REL,
    )

    shell_ctx.ensure_shared_file(
        BG_STACK_TEMPLATE,
        BG_STACK_REL,
    )

    page_reg = page_reg_path.read_text(encoding="utf-8")

    if 'Tr.tr("Background elements")' not in page_reg:
        shell_ctx.add_block(
            "modules/nexus/PageRegistry.qml",
            key="nexus.bg-category",
            anchor=_WALLSTYLE_ANCHOR,
            body=(
                '        {\n'
                '            label: Tr.tr("Background elements"),\n'
                '            icon: "pets",\n'
                '            description: Tr.tr("Desktop pets and other background additions"),\n'
                '            category: "appearance"\n'
                '        },\n'
            ),
            position="after",
            comment="//",
        )

    if "import qs.modules.nexus.pages.background" not in comp_reg:
        shell_ctx.add_block(
            "modules/nexus/PageCompRegistry.qml",
            key="nexus.bg-import",
            anchor=_COMP_IMPORT_ANCHOR,
            body="import qs.modules.nexus.pages.background\n",
            position="after",
            comment="//",
        )

    shell_ctx.add_block(
        "modules/nexus/PageCompRegistry.qml",
        key="nexus.bg-stack",
        anchor=_CONNECTIVITY_ANCHOR,
        body=(
            "        Component {\n"
            "            // Background elements\n"
            "            BackgroundStack {}\n"
            "        },\n"
        ),
        position="before",
        comment="//",
    )

    shell_ctx.install()


def cleanup_background_shell_if_unused(
    workspace: Path,
    *,
    state_home: Path | None = None,
) -> bool:
    """
    Remove the shared Background shell when no feature uses its templates.

    Inputs:
        workspace: Caelestia source workspace.
        state_home: Optional Uriel state directory.

    Returns:
        True if the internal shell was removed, otherwise False.

    Failures:
        Propagates ledger and integration errors.

    Side effects:
        May remove the nexus_background ledger contributions and
        unreferenced shared QML files.
    """
    ctx = IntegrationContext(
        workspace,
        _SHELL_FEATURE_ID,
        state_home=state_home,
    )

    with ctx._lock():
        ctx._recover_locked()
        ledger, _ = ctx._read_ledger()
        contributions = ledger["contributions"]

    shell_installed = any(
        contribution["feature"] == _SHELL_FEATURE_ID
        for contribution in contributions
    )

    if not shell_installed:
        return False

    shared_paths = {
        BG_PAGE_REL,
        BG_STACK_REL,
    }

    shell_still_used = any(
        contribution["feature"] != _SHELL_FEATURE_ID
        and contribution["path"] in shared_paths
        for contribution in contributions
    )

    if shell_still_used:
        return False

    ctx.remove()
    return True


def register_background_page(
    ctx: IntegrationContext,
    workspace: Path,
    *,
    feature_id: str,
    component: str,
    icon: str,
    title: str,
    subtext: str,
    qml_import: str | None = None,
) -> None:
    """
    Register a feature's subpage and navigation row in Nexus.

    Inputs:
        ctx: Feature's IntegrationContext.
        workspace: Caelestia source workspace.
        feature_id: Feature identifier.
        component: QML component type for the subpage.
        icon: Material Symbols icon name.
        title: QML expression used for NavRow.text.
        subtext: QML expression used for NavRow.subtext.
        qml_import: Optional QML import statement.

    Output:
        None.

    Failures:
        Raises NexusError for invalid generated identifiers or values.
        Propagates filesystem and integration errors.

    Side effects:
        Ensures the shared Background shell exists and queues shared
        files and feature-specific blocks in the supplied context.
    """
    icon_literal = _validate_registration(
        feature_id=feature_id,
        component=component,
        icon=icon,
    )

    if not isinstance(title, str) or not title.strip():
        raise NexusError("Nexus page title expression cannot be empty.")

    if not isinstance(subtext, str) or not subtext.strip():
        raise NexusError("Nexus page subtext expression cannot be empty.")

    if qml_import is not None:
        if (
            not isinstance(qml_import, str)
            or not qml_import.startswith("import ")
            or "\n" in qml_import
            or "\r" in qml_import
        ):
            raise NexusError(
                f"Invalid QML import statement: {qml_import!r}"
            )

    state_home = ctx.state_home

    _ensure_background_shell(
        workspace,
        state_home=state_home,
    )

    ctx.ensure_shared_file(
        BG_PAGE_TEMPLATE,
        BG_PAGE_REL,
    )

    ctx.ensure_shared_file(
        BG_STACK_TEMPLATE,
        BG_STACK_REL,
    )

    ctx.add_block(
        BG_STACK_REL,
        key=f"{feature_id}.bg-subpage",
        anchor=_SUBPAGE_ANCHOR,
        body=(
            "    Component {\n"
            f"        {component} {{}}\n"
            "    }\n"
        ),
        position="before",
        comment="//",
    )

    if qml_import is not None:
        ctx.add_block(
            BG_PAGE_REL,
            key=f"{feature_id}.bg-page-import",
            anchor=_BG_IMPORT_ANCHOR,
            body=f"{qml_import}\n",
            position="before",
            comment="//",
        )

    row_id = f"navRow_{feature_id}"

    ctx.add_block(
        BG_PAGE_REL,
        key=f"{feature_id}.bg-page-row",
        anchor=_BG_ROWS_ANCHOR,
        body=(
            "        NavRow {\n"
            f"            id: {row_id}\n"
            f"            first: root.rowIndex({row_id}) === 0\n"
            f"            last: root.rowIndex({row_id}) === rows.children.length - 1\n"
            f"            icon: {icon_literal}\n"
            f"            text: {title}\n"
            f"            subtext: {subtext}\n"
            f"            onClicked: root.nState.openSubPage(root.rowIndex({row_id}) + 1)\n"
            "        }\n"
        ),
        position="before",
        comment="//",
    )
