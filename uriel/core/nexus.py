from __future__ import annotations

from pathlib import Path
from uriel.core.integration import IntegrationContext

TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"
BG_PAGE_TEMPLATE = TEMPLATES_DIR / "BackgroundPage.qml"
BG_STACK_TEMPLATE = TEMPLATES_DIR / "BackgroundStack.qml"

BG_PAGE_REL = "modules/nexus/pages/background/BackgroundPage.qml"
BG_STACK_REL = "modules/nexus/pages/background/BackgroundStack.qml"

_SHELL_FEATURE_ID = "nexus_background"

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


def _ensure_background_shell(workspace: Path, *, state_home: Path | None = None) -> None:
    """Install the shared Background elements tab shell once under its own ledger entry."""
    comp_reg = (workspace / "modules/nexus/PageCompRegistry.qml").read_text(encoding="utf-8")
    if "BackgroundStack {}" in comp_reg:
        return

    shell_ctx = IntegrationContext(workspace, _SHELL_FEATURE_ID, state_home=state_home)
    shell_ctx.ensure_shared_file(BG_PAGE_TEMPLATE, BG_PAGE_REL)
    shell_ctx.ensure_shared_file(BG_STACK_TEMPLATE, BG_STACK_REL)

    page_reg = (workspace / "modules/nexus/PageRegistry.qml").read_text(encoding="utf-8")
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
    """Remove the internal 'nexus-background' shell once no plugins use it."""
    ctx = IntegrationContext(workspace, _SHELL_FEATURE_ID, state_home=state_home)
    with ctx._lock():
        ctx._recover_locked()
        ledger, _ = ctx._read_ledger()
        contribs = ledger["contributions"]

    if not any(c["feature"] == _SHELL_FEATURE_ID for c in contribs):
        return False

    still_used = any(
        c["feature"] != _SHELL_FEATURE_ID
        and c["path"] in {BG_PAGE_REL, BG_STACK_REL}
        for c in contribs
    )
    if still_used:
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
    """Register a plugin's subpage and NavRow as independent sibling blocks."""
    _ensure_background_shell(workspace, state_home=getattr(ctx, "state_home", None))

    ctx.ensure_shared_file(BG_PAGE_TEMPLATE, BG_PAGE_REL)
    ctx.ensure_shared_file(BG_STACK_TEMPLATE, BG_STACK_REL)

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

    if qml_import:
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
            f'            icon: "{icon}"\n'
            f"            text: {title}\n"
            f"            subtext: {subtext}\n"
            f"            onClicked: root.nState.openSubPage(root.rowIndex({row_id}) + 1)\n"
            "        }\n"
        ),
        position="before",
        comment="//",
    )
