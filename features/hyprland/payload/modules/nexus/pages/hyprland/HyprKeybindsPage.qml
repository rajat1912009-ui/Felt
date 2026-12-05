import QtQuick
import QtQuick.Layouts
import Caelestia.Config
import qs.components
import qs.components.controls
import qs.modules.nexus.common

PageBase {
    id: root

    title: qsTr("Keybinds")
    isSubPage: true

    // These fields back the create/edit form. editingId is non-empty only for
    // Uriel-managed blocks; discovered hand-written bindings remain read-only.
    property string editingId: ""
    property string bindName: ""
    property string bindKey: ""
    property string bindCommand: ""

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
            text: qsTr("Lua bind() and hl.bind() calls are read without executing your configuration. Existing hand-written bindings are shown read-only; bindings created here can be edited or removed independently.")
            color: Colours.palette.m3outline
            font: Tokens.font.label.small
            wrapMode: Text.WordWrap
        }

        Repeater {
            model: HyprConfigManager.keybinds

            delegate: ConnectedRect {
                required property var modelData
                Layout.fillWidth: true
                implicitHeight: bindRow.implicitHeight + Tokens.padding.medium * 2

                RowLayout {
                    id: bindRow
                    anchors.fill: parent
                    anchors.margins: Tokens.padding.medium
                    spacing: Tokens.spacing.small

                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 1

                        StyledText {
                            Layout.fillWidth: true
                            text: modelData.name
                            font: Tokens.font.body.small
                            elide: Text.ElideRight
                        }

                        StyledText {
                            Layout.fillWidth: true
                            text: modelData.key + "  ·  " + modelData.command
                            color: Colours.palette.m3outline
                            font: Tokens.font.label.small
                            elide: Text.ElideMiddle
                        }

                        StyledText {
                            Layout.fillWidth: true
                            text: modelData.source + ":" + modelData.line + (modelData.managed ? qsTr(" · managed") : qsTr(" · read-only"))
                            color: Colours.palette.m3outlineVariant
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
                        color: Colours.palette.m3outlineVariant
                        fontStyle: Tokens.font.icon.small
                    }
                }
            }
        }

        StyledText {
            Layout.fillWidth: true
            visible: HyprConfigManager.keybinds.length === 0 && HyprConfigManager.loaded
            text: qsTr("No static bind() or hl.bind() calls were discovered.")
            color: Colours.palette.m3outline
            font: Tokens.font.label.small
        }

        SectionHeader {
            text: root.editingId ? qsTr("Edit keybind") : qsTr("Create keybind")
        }

        StyledTextField {
            id: nameField
            Layout.fillWidth: true
            enabled: HyprConfigManager.loaded && !HyprConfigManager.busy
            placeholderText: qsTr("Name, e.g. Sklauncher")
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
            text: qsTr("New bindings are appended to ~/.config/caelestia/hypr-binds.lua as hl.bind(key, hl.dsp.exec_cmd(command)). A require(\"hypr-binds\") loader is added to hypr-user.lua only when missing.")
            color: Colours.palette.m3outline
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
                onClicked: HyprConfigManager.saveKeybind(root.bindName, root.bindKey, root.bindCommand, root.editingId)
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

        // Keep form contents if a write fails; clear only after the complete
        // keybind/loader batch has been saved successfully.
        Connections {
            target: HyprConfigManager
            function onLastMessageChanged() {
                if (HyprConfigManager.lastMessage.startsWith("Keybind created.") || HyprConfigManager.lastMessage.startsWith("Keybind updated."))
                    root.clearForm();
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
