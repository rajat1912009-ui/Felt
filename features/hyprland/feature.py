from __future__ import annotations

from pathlib import Path

from uriel.core.integration import IntegrationContext

# Hyprland is a Nexus shell-category subsystem, not a Background-elements page;
# it therefore uses the normal page registries rather than the Nexus background helper.
FEATURE_ID = "hyprland"
PAYLOAD_ROOT = Path(__file__).resolve().parent / "payload"

# Explicit payload manifest prevents an obsolete file left behind by an older
# draft from being silently copied if this feature directory is updated in place.
PAYLOAD_FILES = (
    "modules/nexus/pages/hyprland/HyprLua.js",
    "modules/nexus/pages/hyprland/HyprConfigManager.qml",
    "modules/nexus/pages/hyprland/HyprlandPage.qml",
    "modules/nexus/pages/hyprland/HyprVariablesPage.qml",
    "modules/nexus/pages/hyprland/HyprKeybindsPage.qml",
    "modules/nexus/pages/hyprland/UserConfigPage.qml",
    "modules/nexus/pages/hyprland/qmldir",
)

PLUGIN_META = {
    "name": "Hyprland Configuration Manager",
    "version": "0.4.0",
    "description": "Adds grouped, collapsible Hyprland variables and keybinds plus a guarded user configuration editor to Nexus.",
    "requires_build": False,
    # Runtime config files are read/edited only when the user opens Nexus. The
    # installer must never touch ~/.config/hypr or ~/.config/caelestia.
    "config_paths": [],
}

UPSTREAM_FILES = (
    "modules/nexus/PageRegistry.qml",
    "modules/nexus/PageCompRegistry.qml",
)

# Insert the Hyprland category beside the other Shell pages.
PAGE_REGISTRY_ANCHOR = '        {\n            label: Tr.tr("Services"),'
PAGE_REGISTRY_BLOCK = '''        {
            label: Tr.tr("Hyprland"),
            icon: "layers",
            description: Tr.tr("Window manager configuration"),
            category: "shell"
        },
'''

# Import the page module after the existing taskbar page import. The module's
# qmldir declares the singleton reader/manager and the four StackPage components.
PAGE_COMPONENT_IMPORT_ANCHOR = "import qs.modules.nexus.pages.panels.taskbar\n"
PAGE_COMPONENT_IMPORT = "import qs.modules.nexus.pages.hyprland\n"

# The Hyprland stack is inserted before Services, matching Midnight's Shell
# category order without replacing or rewriting any upstream registry content.
PAGE_COMPONENT_STACK_ANCHOR = "        Component {\n            // Services\n            StackPage {\n"
PAGE_COMPONENT_BLOCK = '''        Component {
            // Hyprland
            StackPage {
                Component { HyprlandPage {} }
                Component { HyprVariablesPage {} }
                Component { HyprKeybindsPage {} }
                Component { UserConfigPage {} }
            }
        },
'''


def _payload_files() -> tuple[str, ...]:
    """Return only the reviewed payload manifest, never stale directory extras."""
    if not PAYLOAD_ROOT.is_dir():
        return ()
    return tuple(rel for rel in PAYLOAD_FILES if (PAYLOAD_ROOT / rel).is_file())


def _validate_upstream(workspace: Path) -> None:
    """Fail before staging changes if an upstream registry shape has moved."""
    missing = [rel for rel in UPSTREAM_FILES if not (workspace / rel).is_file()]
    if missing:
        raise RuntimeError("Missing upstream files:\n" + "\n".join(f"  {rel}" for rel in missing))

    registry = (workspace / "modules/nexus/PageRegistry.qml").read_text(encoding="utf-8")
    if registry.count(PAGE_REGISTRY_ANCHOR) != 1:
        raise RuntimeError("Expected exactly one Services entry in PageRegistry.qml")

    components = (workspace / "modules/nexus/PageCompRegistry.qml").read_text(encoding="utf-8")
    if components.count(PAGE_COMPONENT_IMPORT_ANCHOR) != 1:
        raise RuntimeError("Expected exactly one taskbar page import anchor in PageCompRegistry.qml")
    if components.count(PAGE_COMPONENT_STACK_ANCHOR) != 1:
        raise RuntimeError("Expected exactly one Services stack anchor in PageCompRegistry.qml")

    target_dir = workspace / "modules/nexus/pages/hyprland"
    if target_dir.exists():
        raise RuntimeError(
            "modules/nexus/pages/hyprland already exists; refusing to overwrite an existing page module"
        )


def install(workspace: Path, *, state_home: Path | None = None) -> bool:
    """Install the isolated Nexus page module and its two registry contributions."""
    workspace = workspace.resolve()
    if not workspace.is_dir():
        raise FileNotFoundError(f"Workspace does not exist: {workspace}")

    payload_files = _payload_files()
    required_payload = set(PAYLOAD_FILES)
    missing_payload = sorted(required_payload.difference(payload_files))
    if missing_payload:
        print(f"[{FEATURE_ID}] Incomplete payload:\n" + "\n".join(f"  {path}" for path in missing_payload))
        return False

    _validate_upstream(workspace)

    ctx = IntegrationContext(workspace, FEATURE_ID, state_home=state_home)
    for rel in payload_files:
        ctx.add_file(PAYLOAD_ROOT / rel, rel)

    ctx.add_block(
        "modules/nexus/PageRegistry.qml",
        key="hyprland.page-registry",
        anchor=PAGE_REGISTRY_ANCHOR,
        body=PAGE_REGISTRY_BLOCK,
        position="before",
        comment="//",
    )
    ctx.add_block(
        "modules/nexus/PageCompRegistry.qml",
        key="hyprland.page-import",
        anchor=PAGE_COMPONENT_IMPORT_ANCHOR,
        body=PAGE_COMPONENT_IMPORT,
        position="after",
        comment="//",
    )
    ctx.add_block(
        "modules/nexus/PageCompRegistry.qml",
        key="hyprland.page-stack",
        anchor=PAGE_COMPONENT_STACK_ANCHOR,
        body=PAGE_COMPONENT_BLOCK,
        position="before",
        comment="//",
    )

    # All payload files and registry blocks are committed by Felt's transaction.
    ctx.install()
    print(f"[{FEATURE_ID}] Installed successfully.")
    return True


def verify(workspace: Path, *, state_home: Path | None = None) -> None:
    IntegrationContext(workspace.resolve(), FEATURE_ID, state_home=state_home).verify()


def remove(workspace: Path, *, state_home: Path | None = None) -> None:
    IntegrationContext(workspace.resolve(), FEATURE_ID, state_home=state_home).remove()


uninstall = remove
