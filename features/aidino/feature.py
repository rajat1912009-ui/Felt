from __future__ import annotations

from pathlib import Path

from uriel.core.integration import IntegrationContext

FEATURE_ID = "aidino"
PAYLOAD_ROOT = Path(__file__).resolve().parent / "payload"

PLUGIN_META = {
    "name": "AI Assistant and Dino",
    "version": "0.1.1",
    "description": "Adds an opt-in AI assistant and the Dino game to the sidebar.",
    "requires_build": False,
    "config_paths": [],
}

# Exact upstream interfaces used by this package. Validate every anchor before
# queuing any changes so an upstream mismatch cannot leave a partial install.
ANCHORS = {
    "modules/sidebar/Content.qml": (
        "    required property ScreenState screenState\n",
        "        StyledRect {\n            Layout.fillWidth: true\n            Layout.fillHeight: true\n",
        "            NotifDock {\n                objectName: \"sidebarNotifications\"\n",
        "                props: root.props\n                screenState: root.screenState\n            }\n",
    ),
    "modules/sidebar/NotifDock.qml": (
        "    readonly property int notifCount: Notifs.list.reduce((acc, n) => n.closed ? acc : acc + 1, 0)\n",
        "        StyledFlickable {\n",
        "            opacity: root.notifCount > 0 ? 0 : 1\n",
        "    Timer {\n        id: clearTimer\n",
    ),
    "modules/sidebar/Wrapper.qml": (
        "    property real offsetScale: shouldBeActive ? 0 : 1\n",
        "    Loader {\n        id: content\n",
        "            screenState: root.screenState\n",
    ),
}


def _payload_files() -> tuple[Path, ...]:
    if not PAYLOAD_ROOT.is_dir():
        return ()
    return tuple(path for path in sorted(PAYLOAD_ROOT.rglob("*")) if path.is_file())


def _validate_upstream(workspace: Path) -> None:
    for rel_path, anchors in ANCHORS.items():
        upstream_file = workspace / rel_path
        if not upstream_file.is_file():
            raise FileNotFoundError(f"Missing upstream file required by {FEATURE_ID}: {rel_path}")

        source = upstream_file.read_text(encoding="utf-8")
        for anchor in anchors:
            occurrences = source.count(anchor)
            if occurrences != 1:
                raise RuntimeError(
                    f"Expected exactly one {rel_path} anchor, found {occurrences}: {anchor!r}"
                )


def install(workspace: Path, *, state_home: Path | None = None) -> bool:
    workspace = workspace.resolve()
    if not workspace.is_dir():
        raise FileNotFoundError(f"Workspace does not exist: {workspace}")

    payload_files = _payload_files()
    if not payload_files:
        print(f"[{FEATURE_ID}] Payload is empty; nothing installed.")
        return False

    _validate_upstream(workspace)
    ctx = IntegrationContext(workspace, FEATURE_ID, state_home=state_home)

    for source in payload_files:
        relative_path = source.relative_to(PAYLOAD_ROOT).as_posix()
        ctx.add_file(source, relative_path)

    # Sidebar tabs: retain upstream notifications and add the AI assistant.
    ctx.add_block(
        "modules/sidebar/Content.qml",
        key=f"{FEATURE_ID}.content-stream-state",
        anchor="    required property ScreenState screenState\n",
        body="    property bool sidebarStreaming: false\n",
        position="after",
    )
    ctx.add_block(
        "modules/sidebar/Content.qml",
        key=f"{FEATURE_ID}.content-tabs",
        anchor="        StyledRect {\n            Layout.fillWidth: true\n            Layout.fillHeight: true\n",
        body=(
            "        StyledRect {\n"
            "            id: sidebarTabs\n"
            "            property int currentIndex: 0\n"
            "            Layout.fillWidth: true\n"
            "            implicitHeight: 42\n"
            "            radius: Tokens.rounding.medium\n"
            "            color: Colours.tPalette.m3surfaceContainerLow\n\n"
            "            RowLayout {\n"
            "                anchors.fill: parent\n"
            "                anchors.margins: Tokens.padding.extraSmall\n"
            "                spacing: Tokens.spacing.extraSmall\n\n"
            "                StyledRect {\n"
            "                    Layout.fillWidth: true\n"
            "                    Layout.fillHeight: true\n"
            "                    radius: Tokens.rounding.small\n"
            "                    color: sidebarTabs.currentIndex === 0 ? Colours.palette.m3secondaryContainer : \"transparent\"\n"
            "                    StateLayer {\n"
            "                        radius: parent.radius\n"
            "                        onClicked: sidebarTabs.currentIndex = 0\n"
            "                    }\n"
            "                    StyledText {\n"
            "                        anchors.centerIn: parent\n"
            "                        text: qsTr(\"Notifications\")\n"
            "                        color: sidebarTabs.currentIndex === 0 ? Colours.palette.m3onSecondaryContainer : Colours.palette.m3onSurfaceVariant\n"
            "                        font: Tokens.font.label.large\n"
            "                    }\n"
            "                }\n\n"
            "                StyledRect {\n"
            "                    Layout.fillWidth: true\n"
            "                    Layout.fillHeight: true\n"
            "                    radius: Tokens.rounding.small\n"
            "                    color: sidebarTabs.currentIndex === 1 ? Colours.palette.m3secondaryContainer : \"transparent\"\n"
            "                    StateLayer {\n"
            "                        radius: parent.radius\n"
            "                        onClicked: sidebarTabs.currentIndex = 1\n"
            "                    }\n"
            "                    StyledText {\n"
            "                        anchors.centerIn: parent\n"
            "                        text: qsTr(\"AI Assistant\")\n"
            "                        color: sidebarTabs.currentIndex === 1 ? Colours.palette.m3onSecondaryContainer : Colours.palette.m3onSurfaceVariant\n"
            "                        font: Tokens.font.label.large\n"
            "                    }\n"
            "                }\n"
            "            }\n"
            "        }\n\n"
        ),
        position="before",
    )
    ctx.add_block(
        "modules/sidebar/Content.qml",
        key=f"{FEATURE_ID}.content-notifications-visibility",
        anchor="            NotifDock {\n                objectName: \"sidebarNotifications\"\n",
        body="                visible: sidebarTabs.currentIndex === 0\n",
        position="after",
    )
    ctx.add_block(
        "modules/sidebar/Content.qml",
        key=f"{FEATURE_ID}.content-ai-panel",
        anchor="                props: root.props\n                screenState: root.screenState\n            }\n",
        body=(
            "\n            AiAssistant {\n"
            "                id: aiAssistant\n"
            "                anchors.fill: parent\n"
            "                visible: sidebarTabs.currentIndex === 1\n"
            "            }\n\n"
            "            Connections {\n"
            "                target: aiAssistant\n"
            "                function onIsStreamingChanged() {\n"
            "                    root.sidebarStreaming = aiAssistant.isStreaming;\n"
            "                }\n"
            "            }\n"
        ),
        position="after",
    )

    # Dino starts from the existing empty-notification state. It does not
    # replace or modify the notification list itself.
    ctx.add_block(
        "modules/sidebar/NotifDock.qml",
        key=f"{FEATURE_ID}.dino-state",
        anchor="    readonly property int notifCount: Notifs.list.reduce((acc, n) => n.closed ? acc : acc + 1, 0)\n",
        body="    property bool gameActive: false\n",
        position="after",
    )
    ctx.add_block(
        "modules/sidebar/NotifDock.qml",
        key=f"{FEATURE_ID}.dino-launcher",
        anchor="        StyledFlickable {\n",
        body=(
            "        MouseArea {\n"
            "            anchors.fill: parent\n"
            "            z: 1\n"
            "            enabled: root.notifCount === 0 && !root.gameActive\n"
            "            cursorShape: Qt.PointingHandCursor\n"
            "            onClicked: root.gameActive = true\n"
            "        }\n\n"
        ),
        position="before",
    )
    ctx.add_block(
        "modules/sidebar/NotifDock.qml",
        key=f"{FEATURE_ID}.dino-overlay",
        anchor="    Timer {\n        id: clearTimer\n",
        body=(
            "    Loader {\n"
            "        anchors.fill: clipRect\n"
            "        z: 2\n"
            "        active: root.gameActive\n"
            "        sourceComponent: DinoGame {\n"
            "            onExit: root.gameActive = false\n"
            "        }\n"
            "    }\n\n"
        ),
        position="before",
    )

    ctx.add_block(
        "modules/sidebar/NotifDock.qml",
        key=f"{FEATURE_ID}.dino-empty-state-visibility",
        anchor="            opacity: root.notifCount > 0 ? 0 : 1\n",
        body="            visible: !root.gameActive\n",
        position="after",
    )

    # Keep the assistant component alive if the sidebar is closed mid-stream.
    ctx.add_block(
        "modules/sidebar/Wrapper.qml",
        key=f"{FEATURE_ID}.wrapper-stream-state",
        anchor="    property real offsetScale: shouldBeActive ? 0 : 1\n",
        body="    property bool isStreaming: false\n",
        position="after",
    )
    ctx.add_block(
        "modules/sidebar/Wrapper.qml",
        key=f"{FEATURE_ID}.wrapper-loader-binding",
        anchor="    Loader {\n        id: content\n",
        body=(
            "    Binding {\n"
            "        target: content\n"
            "        property: \"active\"\n"
            "        value: root.shouldBeActive || root.visible || root.isStreaming\n"
            "    }\n\n"
        ),
        position="before",
    )
    ctx.add_block(
        "modules/sidebar/Wrapper.qml",
        key=f"{FEATURE_ID}.wrapper-stream-binding",
        anchor="            screenState: root.screenState\n",
        body="            onSidebarStreamingChanged: root.isStreaming = sidebarStreaming\n",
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
