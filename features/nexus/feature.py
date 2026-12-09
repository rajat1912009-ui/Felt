from __future__ import annotations

from pathlib import Path

from uriel.core.integration import IntegrationContext

FEATURE_ID = "nexus"
PAYLOAD_ROOT = Path(__file__).resolve().parent / "payload"

PLUGIN_META = {
    "name": "Nexus extensions",
    "version": "0.1.0",
    "description": "Monitor targeting, Felt plugin controls, PiP management, and Game Mode settings in Nexus.",
    "requires_build": False,
    "config_paths": ["~/.config/caelestia/felt-nexus.json"],
}

UPSTREAM_FILES = (
    "shell.qml",
    "modules/nexus/Nexus.qml",
    "modules/nexus/NexusState.qml",
    "modules/nexus/NavPane.qml",
    "modules/nexus/PageCompRegistry.qml",
    "modules/nexus/common/PageBase.qml",
    "modules/nexus/pages/ServicesPage.qml",
)

ANCHORS = {
    "shell-import": ("shell.qml", "import qs.services\n"),
    "shell-init": ("shell.qml", "        if (GlobalConfig.utilities.vpn.enabled)\n            VPN;\n"),
    "nexus-screen": ("modules/nexus/Nexus.qml", "        onClose: root.close()\n"),
    "state-screen": ("modules/nexus/NexusState.qml", "    property bool searchOpen\n"),
    "nav-selector": ("modules/nexus/NavPane.qml", "    NavLocations {\n"),
    "page-target-config": ("modules/nexus/common/PageBase.qml", "    required property NexusState nState\n"),
    "plugin-import": ("modules/nexus/PageCompRegistry.qml", "import qs.modules.nexus.pages.panels.taskbar\n"),
    "placeholder-body": (
        "modules/nexus/PageCompRegistry.qml",
        "    component PlaceholderComp: Item {\n        property NexusState nState // To avoid the warning from non-existent property\n",
    ),
    "placeholder-content": ("modules/nexus/PageCompRegistry.qml", "        ColumnLayout {\n            anchors.centerIn: parent\n"),
    "service-pages": (
        "modules/nexus/PageCompRegistry.qml",
        "                Component {\n                    NotificationsPage {}\n                }\n",
    ),
    "services-nav": ("modules/nexus/pages/ServicesPage.qml", "        // Notifications\n"),
}


def _payload_files() -> tuple[str, ...]:
    if not PAYLOAD_ROOT.is_dir():
        return ()
    return tuple(
        path.relative_to(PAYLOAD_ROOT).as_posix()
        for path in sorted(PAYLOAD_ROOT.rglob("*"))
        if path.is_file()
    )


def _validate_upstream(workspace: Path) -> None:
    missing = [rel for rel in UPSTREAM_FILES if not (workspace / rel).is_file()]
    if missing:
        raise RuntimeError("Missing upstream Nexus files:\n" + "\n".join(f"  {rel}" for rel in missing))

    for name, (rel_path, anchor) in ANCHORS.items():
        source = (workspace / rel_path).read_text(encoding="utf-8")
        if source.count(anchor) != 1:
            raise RuntimeError(f"Expected exactly one upstream anchor for {name} in {rel_path}")


def install(workspace: Path, *, state_home: Path | None = None) -> bool:
    workspace = workspace.resolve()
    if not workspace.is_dir():
        raise FileNotFoundError(f"Workspace does not exist: {workspace}")

    payload_files = _payload_files()
    if not payload_files:
        print(f"[{FEATURE_ID}] Payload is empty. Nothing installed.")
        return False

    _validate_upstream(workspace)
    ctx = IntegrationContext(workspace, FEATURE_ID, state_home=state_home)

    for rel_path in payload_files:
        ctx.add_file(PAYLOAD_ROOT / rel_path, rel_path)

    # Keep monitor targeting inside Nexus; all pages can resolve the selected screen.
    ctx.add_block(
        "modules/nexus/NexusState.qml",
        key="nexus.target-screen-state",
        anchor=ANCHORS["state-screen"][1],
        body='    property string targetScreen: ""\n',
        position="after",
    )
    ctx.add_block(
        "modules/nexus/Nexus.qml",
        key="nexus.target-screen-context",
        anchor=ANCHORS["nexus-screen"][1],
        body="    Config.screen: nState.targetScreen\n",
        position="after",
    )
    ctx.add_block(
        "modules/nexus/NavPane.qml",
        key="nexus.monitor-selector",
        anchor=ANCHORS["nav-selector"][1],
        body=(
            "    MonitorTargetSelector {\n"
            "        Layout.fillWidth: true\n"
            "        nState: root.nState\n"
            "    }\n\n"
        ),
        position="before",
    )
    ctx.add_block(
        "modules/nexus/common/PageBase.qml",
        key="nexus.target-config",
        anchor=ANCHORS["page-target-config"][1],
        body=(
            "    // GlobalConfig.forScreen() preserves upstream's per-monitor config model.\n"
            '    readonly property var targetConfig: nState.targetScreen === "" ? GlobalConfig : GlobalConfig.forScreen(nState.targetScreen)\n'
        ),
        position="after",
    )

    # The Plugins navigation entry already exists. Route only its placeholder to our page.
    ctx.add_block(
        "modules/nexus/PageCompRegistry.qml",
        key="nexus.plugins-import",
        anchor=ANCHORS["plugin-import"][1],
        body="import qs.modules.nexus.pages.plugins\n",
        position="after",
    )
    ctx.add_block(
        "modules/nexus/PageCompRegistry.qml",
        key="nexus.plugins-placeholder-loader",
        anchor=ANCHORS["placeholder-body"][1],
        body=(
            "        id: placeholderRoot\n"
            '        readonly property bool isPluginsPage: (PageRegistry.pages[placeholderRoot.nState?.currentPageIdx ?? -1]?.icon ?? "") === "extension"\n'
            "        Loader {\n"
            "            anchors.fill: parent\n"
            "            active: placeholderRoot.isPluginsPage\n"
            "            sourceComponent: Component {\n"
            "                PluginsPage {\n"
            "                    nState: placeholderRoot.nState\n"
            "                }\n"
            "            }\n"
            "        }\n"
        ),
        position="after",
    )
    ctx.add_block(
        "modules/nexus/PageCompRegistry.qml",
        key="nexus.plugins-placeholder-visibility",
        anchor=ANCHORS["placeholder-content"][1],
        body="            visible: !placeholderRoot.isPluginsPage\n",
        position="after",
    )

    # Service page indices remain stable: Notifications=1, Game Mode=2, PiP=3.
    ctx.add_block(
        "modules/nexus/PageCompRegistry.qml",
        key="nexus.service-pages",
        anchor=ANCHORS["service-pages"][1],
        body=(
            "                Component {\n                    GameModePage {}\n                }\n"
            "                Component {\n                    PipPage {}\n                }\n"
        ),
        position="after",
    )
    ctx.add_block(
        "modules/nexus/pages/ServicesPage.qml",
        key="nexus.services-navigation",
        anchor=ANCHORS["services-nav"][1],
        body=(
            "        // Additional upstream-backed services.\n"
            "        SectionHeader {\n"
            "            first: true\n"
            '            text: Tr.tr("Window management")\n'
            "        }\n\n"
            "        NavRow {\n"
            "            first: true\n"
            '            icon: "sports_esports"\n'
            '            text: Tr.tr("Game mode")\n'
            '            subtext: Tr.tr("Configure Hyprland overrides applied during Game Mode")\n'
            "            onClicked: root.nState.openSubPage(2)\n"
            "        }\n"
            "        NavRow {\n"
            "            last: true\n"
            '            icon: "picture_in_picture"\n'
            '            text: Tr.tr("Picture in Picture")\n'
            '            subtext: Tr.tr("Automatic positioning and monitor following")\n'
            "            onClicked: root.nState.openSubPage(3)\n"
            "        }\n\n"
        ),
        position="before",
    )
    ctx.add_block(
        "shell.qml",
        key="nexus.pip-import",
        anchor=ANCHORS["shell-import"][1],
        body="import qs.modules.nexus.pip\n",
        position="after",
    )
    ctx.add_block(
        "shell.qml",
        key="nexus.pip-manager-init",
        anchor=ANCHORS["shell-init"][1],
        body="        PipManager;\n",
        position="after",
    )

    ctx.install()
    print(f"[{FEATURE_ID}] Installed successfully.")
    return True


def verify(workspace: Path, *, state_home: Path | None = None) -> None:
    IntegrationContext(workspace.resolve(), FEATURE_ID, state_home=state_home).verify()


def remove(workspace: Path, *, state_home: Path | None = None) -> None:
    IntegrationContext(workspace.resolve(), FEATURE_ID, state_home=state_home).remove()


uninstall = remove
