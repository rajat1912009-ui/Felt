pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Layouts
import Quickshell.Io
import Caelestia.Config
import Caelestia.I18n
import qs.components
import qs.components.controls
import qs.services
import qs.modules.nexus.common

PageBase {
    id: root

    title: Tr.tr("Plugins")

    property var plugins: []
    property string errorText: ""
    property bool loading: false

    function refresh(): void {
        if (pluginReader.running)
            return;
        root.loading = true;
        pluginReader.running = true;
    }

    // Uriel's existing CLI table is parsed by its fixed status/build columns.
    // Removed and C++ plugins are omitted: this page controls installed QML plugins only.
    function parsePluginList(output: string): void {
        const rows = [];
        const lines = output.split("\n");
        for (let i = 0; i < lines.length; i++) {
            const match = lines[i].match(/^(\S+)\s+(\S+)\s+(enabled|disabled|available)\s+(QML|C\+\+)\s*(.*)$/);
            // Only installed plugins belong in this control surface. A CLI removal
            // changes the status back to "available", so the next refresh drops it.
            if (!match || match[3] === "available" || match[4] !== "QML")
                continue;
            rows.push({ id: match[1], version: match[2], status: match[3], description: match[5] });
        }
        root.plugins = rows;
        root.errorText = "";
        root.loading = false;
    }

    Component.onCompleted: root.refresh()

    ColumnLayout {
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.top: parent.top
        width: root.cappedWidth
        spacing: Tokens.spacing.extraSmall / 2

        Process {
            id: pluginReader
            command: ["uriel", "plugin", "list", "-w", "default"]
            stdout: StdioCollector {
                onStreamFinished: root.parsePluginList(text)
            }
            stderr: StdioCollector {
                onStreamFinished: {
                    if (text.trim().length > 0)
                        root.errorText = text.trim();
                }
            }
            onExited: code => {
                root.loading = false;
                if (code !== 0 && root.errorText.length === 0)
                    root.errorText = Tr.tr("Uriel could not read the plugin list.");
            }
        }

        Process {
            id: pluginAction
            onExited: code => {
                if (code !== 0)
                    root.errorText = Tr.tr("The plugin operation failed. Check the Uriel terminal output.");
                refreshTimer.restart();
            }
        }

        Timer {
            id: refreshTimer
            interval: 350
            onTriggered: root.refresh()
        }

        Timer {
            interval: 15000
            repeat: true
            running: root.visible
            onTriggered: root.refresh()
        }

        SectionHeader {
            first: true
            text: Tr.tr("Felt plugins")
        }

        RowButton {
            first: true
            last: true
            icon: "refresh"
            text: Tr.tr("Refresh plugin list")
            subtext: root.loading ? Tr.tr("Reading Uriel plugin inventory") : Tr.tr("Automatically refreshes while this page is open")
            onClicked: root.refresh()
        }

        StyledText {
            Layout.fillWidth: true
            visible: root.errorText.length > 0
            text: root.errorText
            color: Colours.palette.m3error
            wrapMode: Text.Wrap
            font: Tokens.font.body.small
        }

        Repeater {
            model: root.plugins
            delegate: ToggleRow {
                required property var modelData
                required property int index
                first: index === 0
                last: index === root.plugins.length - 1
                text: modelData.id
                subtext: `${modelData.version} · ${modelData.description || Tr.tr("No description")}`
                checked: modelData.status === "enabled"
                onToggled: checked => {
                    const action = checked ? "enable" : "disable";
                    pluginAction.command = ["uriel", "plugin", action, modelData.id, "-w", "default"];
                    pluginAction.running = true;
                }
            }
        }

        StyledText {
            Layout.fillWidth: true
            visible: !root.loading && root.plugins.length === 0 && root.errorText.length === 0
            text: Tr.tr("No QML plugins found.")
            color: Colours.palette.m3onSurfaceVariant
            font: Tokens.font.body.small
        }
    }
}
