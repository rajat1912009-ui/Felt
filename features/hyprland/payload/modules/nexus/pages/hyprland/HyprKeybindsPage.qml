pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Layouts
import Caelestia.Config
import qs.components
import qs.components.controls
import qs.modules.nexus.common
import qs.services

PageBase {
    id: root

    title: qsTr("Keybinds")
    isSubPage: true

    property string editingId: ""
    property string bindName: ""
    property string bindKey: ""
    property string bindCommand: ""
    property string expandedGroup: "Apps"
    property bool pendingSave: false

    function edit(item) {
        editingId = item.id;
        bindName = item.name;
        bindKey = item.key;
        bindCommand = item.command;
        nameField.text = item.name;
        keyField.text = item.key;
        commandField.text = item.command;
    }

    function clearForm() {
        editingId = "";
        bindName = "";
        bindKey = "";
        bindCommand = "";
        nameField.text = "";
        keyField.text = "";
        commandField.text = "";
    }

    function toggleGroup(name) {
        expandedGroup = expandedGroup === name ? "" : name;
    }

    ColumnLayout {
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.top: parent.top
        width: root.cappedWidth
        spacing: Tokens.spacing.extraSmall / 2

        SectionHeader {
            first: true
            text: qsTr("Discovered keybinds")
        }

        StyledText {
            Layout.fillWidth: true
            text: qsTr("Bindings are grouped by their Lua section comments. Static calls are listed when their shortcut can be resolved without running Lua; bindings expanded by helper functions or loops may not appear yet. Existing hand-written bindings remain available in User configuration.")
            color: Colours.palette.m3outline
            font: Tokens.font.label.small
            wrapMode: Text.WordWrap
        }

        Repeater {
            model: HyprConfigManager.keybindGroups

            delegate: ColumnLayout {
                required property var modelData
                Layout.fillWidth: true
                spacing: Tokens.spacing.extraSmall / 2

                Rectangle {
                    Layout.fillWidth: true
                    implicitHeight: groupHeader.implicitHeight + Tokens.padding.medium * 2
                    radius: Tokens.rounding.medium
                    color: Colours.tPalette.m3surfaceContainer

                    RowLayout {
                        id: groupHeader
                        anchors.fill: parent
                        anchors.leftMargin: Tokens.padding.largeIncreased
                        anchors.rightMargin: Tokens.padding.largeIncreased
                        spacing: Tokens.spacing.small

                        StyledText {
                            Layout.fillWidth: true
                            text: modelData.name
                            color: Colours.palette.m3onSurface
                            font: Tokens.font.title.small
                        }

                        StyledText {
                            text: qsTr("%1 binds").arg(modelData.items.length)
                            color: Colours.palette.m3onSurfaceVariant
                            font: Tokens.font.label.small
                        }

                        MaterialIcon {
                            text: root.expandedGroup === modelData.name ? "expand_less" : "expand_more"
                            color: Colours.palette.m3onSurfaceVariant
                            fontStyle: Tokens.font.icon.medium
                        }
                    }

                    MouseArea {
                        anchors.fill: parent
                        cursorShape: Qt.PointingHandCursor
                        onClicked: root.toggleGroup(modelData.name)
                    }
                }

                Loader {
                    id: bindRows
                    Layout.fillWidth: true
                    active: root.expandedGroup === modelData.name
                    visible: active
                    property var entries: modelData.items

                    sourceComponent: Component {
                        ColumnLayout {
                            width: bindRows.width
                            spacing: Tokens.spacing.extraSmall / 2

                            Repeater {
                                model: bindRows.entries

                                delegate: Rectangle {
                                    required property var modelData
                                    Layout.fillWidth: true
                                    implicitHeight: bindRow.implicitHeight + Tokens.padding.medium * 2
                                    radius: Tokens.rounding.medium
                                    color: Colours.palette.m3surfaceContainerHigh

                                    RowLayout {
                                        id: bindRow
                                        anchors.fill: parent
                                        anchors.margins: Tokens.padding.medium
                                        spacing: Tokens.spacing.small

                                        ColumnLayout {
                                            Layout.fillWidth: true
                                            spacing: 2

                                            StyledText {
                                                Layout.fillWidth: true
                                                text: modelData.name === modelData.key ? modelData.command : modelData.name
                                                color: Colours.palette.m3onSurface
                                                font: Tokens.font.body.small
                                                elide: Text.ElideRight
                                            }

                                            StyledText {
                                                Layout.fillWidth: true
                                                text: modelData.key
                                                color: Colours.palette.m3onSurface
                                                font: Tokens.font.label.medium
                                                elide: Text.ElideRight
                                            }

                                            StyledText {
                                                Layout.fillWidth: true
                                                text: (modelData.name === modelData.key ? "" : modelData.command + "  ·  ") + modelData.source + ":" + modelData.line
                                                color: Colours.palette.m3onSurfaceVariant
                                                font: Tokens.font.label.small
                                                elide: Text.ElideMiddle
                                            }
                                        }

                                        IconButton {
                                            visible: modelData.managed
                                            enabled: HyprConfigManager.loaded && !HyprConfigManager.busy
                                            icon: "edit"
                                            type: IconButton.Text
                                            onClicked: root.edit(modelData)
                                        }

                                        IconButton {
                                            visible: modelData.managed
                                            enabled: HyprConfigManager.loaded && !HyprConfigManager.busy
                                            icon: "delete"
                                            type: IconButton.Text
                                            onClicked: HyprConfigManager.deleteKeybind(modelData.id)
                                        }

                                        MaterialIcon {
                                            visible: !modelData.managed
                                            text: "lock"
                                            color: Colours.palette.m3onSurfaceVariant
                                            fontStyle: Tokens.font.icon.small
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }

        StyledText {
            Layout.fillWidth: true
            visible: HyprConfigManager.keybindGroups.length === 0 && HyprConfigManager.loaded
            text: qsTr("No static bind() or hl.bind() calls were discovered.")
            color: Colours.palette.m3outline
            font: Tokens.font.label.small
        }

        SectionHeader {
            text: root.editingId ? qsTr("Edit keybind") : qsTr("Create a keybind")
        }

        Rectangle {
            Layout.fillWidth: true
            implicitHeight: formColumn.implicitHeight + Tokens.padding.large * 2
            radius: Tokens.rounding.large
            color: Colours.tPalette.m3surfaceContainer

            ColumnLayout {
                id: formColumn
                anchors.fill: parent
                anchors.margins: Tokens.padding.large
                spacing: Tokens.spacing.small

                StyledTextField {
                    id: nameField
                    Layout.fillWidth: true
                    enabled: HyprConfigManager.loaded && !HyprConfigManager.busy
                    placeholderText: qsTr("Name, e.g. Open terminal")
                    text: root.bindName
                    onTextEdited: root.bindName = text
                }

                StyledTextField {
                    id: keyField
                    Layout.fillWidth: true
                    enabled: HyprConfigManager.loaded && !HyprConfigManager.busy
                    placeholderText: qsTr("Shortcut, e.g. SUPER + ALT + M")
                    text: root.bindKey
                    onTextEdited: root.bindKey = text
                }

                StyledTextField {
                    id: commandField
                    Layout.fillWidth: true
                    enabled: HyprConfigManager.loaded && !HyprConfigManager.busy
                    placeholderText: qsTr("Terminal command or executable path")
                    text: root.bindCommand
                    onTextEdited: root.bindCommand = text
                }

                StyledText {
                    Layout.fillWidth: true
                    text: qsTr("The shortcut is written to ~/.config/caelestia/hypr-binds.lua. A require(\"hypr-binds\") loader is added to hypr-user.lua when needed. The name is a Nexus label, not part of Hyprland's bind syntax.")
                    color: Colours.palette.m3onSurfaceVariant
                    font: Tokens.font.label.small
                    wrapMode: Text.WordWrap
                }

                RowLayout {
                    Layout.fillWidth: true
                    Item { Layout.fillWidth: true }
                    TextButton {
                        visible: root.editingId.length > 0
                        enabled: HyprConfigManager.loaded && !HyprConfigManager.busy
                        type: TextButton.Tonal
                        text: qsTr("Cancel")
                        onClicked: root.clearForm()
                    }
                    TextButton {
                        enabled: HyprConfigManager.loaded && !HyprConfigManager.busy && root.bindName.trim().length > 0 && root.bindKey.trim().length > 0 && root.bindCommand.trim().length > 0
                        text: root.editingId ? qsTr("Save changes") : qsTr("Add keybind")
                        onClicked: {
                            const queued = HyprConfigManager.saveKeybind(root.bindName, root.bindKey, root.bindCommand, root.editingId);
                            if (queued)
                                root.pendingSave = true;
                        }
                    }
                }
            }
        }

        RowLayout {
            Layout.fillWidth: true
            Item { Layout.fillWidth: true }
            TextButton {
                type: TextButton.Text
                enabled: HyprConfigManager.loaded && !HyprConfigManager.busy
                text: qsTr("Refresh")
                onClicked: HyprConfigManager.refresh()
            }
            TextButton {
                type: TextButton.Tonal
                enabled: HyprConfigManager.loaded && !HyprConfigManager.busy
                text: qsTr("Reload Hyprland")
                onClicked: HyprConfigManager.reloadHyprland()
            }
        }

        Connections {
            target: HyprConfigManager
            function onLastMessageChanged() {
                if (!root.pendingSave || !(HyprConfigManager.lastMessage.startsWith("Keybind created.") || HyprConfigManager.lastMessage.startsWith("Keybind updated.")))
                    return;
                root.pendingSave = false;
                root.expandedGroup = "Custom keybinds";
                root.clearForm();
            }
            function onLastErrorChanged() {
                if (root.pendingSave && HyprConfigManager.lastError.length > 0)
                    root.pendingSave = false;
            }
        }

        StyledText {
            Layout.fillWidth: true
            visible: HyprConfigManager.lastError.length > 0
            text: HyprConfigManager.lastError
            color: Colours.palette.m3error
            font: Tokens.font.label.small
            wrapMode: Text.WordWrap
        }

        StyledText {
            Layout.fillWidth: true
            visible: HyprConfigManager.lastMessage.length > 0 && !HyprConfigManager.lastError.length
            text: HyprConfigManager.lastMessage
            color: Colours.palette.m3primary
            font: Tokens.font.label.small
            wrapMode: Text.WordWrap
        }
    }
}
