import QtQuick
import QtQuick.Layouts
import Caelestia.Config
import qs.components
import qs.components.controls
import qs.modules.nexus.common

PageBase {
    id: root

    title: qsTr("Variables")
    isSubPage: true

    // The add form stores strings until Save. HyprLua.encodeLuaValue decides
    // whether the text is a string, number, boolean, nil, table, or raw expression.
    property string newKey: ""
    property string newValue: ""
    // Tracks only the add-form submission; inline edits must not clear a draft
    // the user may be typing into the custom-variable fields.
    property bool addingVariable: false

    ColumnLayout {
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.top: parent.top
        width: root.cappedWidth
        spacing: Tokens.spacing.extraSmall / 2

        SectionHeader {
            first: true
            text: qsTr("Discovered variables")
        }

        StyledText {
            Layout.fillWidth: true
            text: qsTr("Variables are discovered from returned Lua tables throughout ~/.config/hypr and ~/.config/caelestia. hypr-vars.lua has the highest priority; variables.lua is treated as the defaults layer.")
            color: Colours.palette.m3outline
            font: Tokens.font.label.small
            wrapMode: Text.WordWrap
        }

        Repeater {
            model: HyprConfigManager.variables

            delegate: ConnectedRect {
                required property var modelData
                Layout.fillWidth: true
                implicitHeight: variableRow.implicitHeight + Tokens.padding.medium * 2

                RowLayout {
                    id: variableRow
                    anchors.fill: parent
                    anchors.margins: Tokens.padding.medium
                    spacing: Tokens.spacing.small

                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 1

                        StyledText {
                            Layout.fillWidth: true
                            text: modelData.key
                            font: Tokens.font.body.small
                            elide: Text.ElideRight
                        }

                        StyledText {
                            Layout.fillWidth: true
                            text: modelData.source + (modelData.overridden ? qsTr(" · effective override") : qsTr(" · discovered")) + (modelData.duplicateCount ? qsTr(" · %1 other definition(s)").arg(modelData.duplicateCount) : "")
                            color: Colours.palette.m3outline
                            font: Tokens.font.label.small
                            elide: Text.ElideMiddle
                        }
                    }

                    StyledTextField {
                        Layout.preferredWidth: 230
                        visible: modelData.editable
                        enabled: HyprConfigManager.loaded && !HyprConfigManager.busy
                        text: modelData.displayValue
                        placeholderText: qsTr("Value or =Lua expression")
                        onEditingFinished: {
                            if (text !== modelData.displayValue)
                                HyprConfigManager.saveVariable(modelData.key, text);
                        }
                    }

                    StyledText {
                        visible: !modelData.editable
                        text: modelData.displayValue
                        color: Colours.palette.m3outline
                        font: Tokens.font.label.small
                    }

                    IconButton {
                        visible: modelData.overridden && modelData.editable
                        enabled: HyprConfigManager.loaded && !HyprConfigManager.busy
                        icon: "restart_alt"
                        type: IconButton.Text
                        onClicked: HyprConfigManager.resetVariable(modelData.key)
                    }
                }
            }
        }

        StyledText {
            Layout.fillWidth: true
            visible: HyprConfigManager.variables.length === 0 && HyprConfigManager.loaded
            text: qsTr("No returned Lua-table variables were discovered in the scanned configuration files.")
            color: Colours.palette.m3outline
            font: Tokens.font.label.small
            wrapMode: Text.WordWrap
        }

        SectionHeader {
            text: qsTr("Add a custom variable")
        }

        StyledTextField {
            id: newKeyField
            Layout.fillWidth: true
            enabled: HyprConfigManager.loaded && !HyprConfigManager.busy
            placeholderText: qsTr("Variable name, e.g. cursorSize")
            text: root.newKey
            onTextEdited: root.newKey = text
        }

        StyledTextField {
            id: newValueField
            Layout.fillWidth: true
            enabled: HyprConfigManager.loaded && !HyprConfigManager.busy
            placeholderText: qsTr("Value, e.g. 32, false, or =scheme.primary")
            text: root.newValue
            onTextEdited: root.newValue = text
        }

        RowLayout {
            Layout.fillWidth: true
            Item { Layout.fillWidth: true }
            TextButton {
                enabled: HyprConfigManager.loaded && !HyprConfigManager.busy && root.newKey.trim().length > 0 && root.newValue.trim().length > 0
                text: qsTr("Add variable")
                onClicked: {
                    if (HyprConfigManager.saveVariable(root.newKey, root.newValue))
                        root.addingVariable = true;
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

        // Clear the add form only after FileView confirms the save. A failed
        // asynchronous write therefore leaves the user's draft available.
        Connections {
            target: HyprConfigManager
            function onLastMessageChanged() {
                if (!root.addingVariable || HyprConfigManager.lastMessage !== "Variable saved. Reload Hyprland to apply it.")
                    return;
                root.addingVariable = false;
                root.newKey = "";
                root.newValue = "";
                newKeyField.text = "";
                newValueField.text = "";
            }
            function onLastErrorChanged() {
                if (root.addingVariable && HyprConfigManager.lastError.length > 0)
                    root.addingVariable = false;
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
