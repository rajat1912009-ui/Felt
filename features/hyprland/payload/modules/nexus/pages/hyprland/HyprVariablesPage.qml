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

    title: qsTr("Variables")
    isSubPage: true

    property string newKey: ""
    property string newValue: ""
    property string expandedGroup: "Apps"
    property bool addingVariable: false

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
            text: qsTr("Configuration variables")
        }

        StyledText {
            Layout.fillWidth: true
            text: qsTr("Variables from variables.lua and hypr-vars.lua are grouped by their section comments. Expand only the areas you want to inspect. Caelestia overrides take priority over Hyprland defaults.")
            color: Colours.palette.m3onSurfaceVariant
            font: Tokens.font.label.small
            wrapMode: Text.WordWrap
        }

        Repeater {
            model: HyprConfigManager.variableGroups

            delegate: ColumnLayout {
                required property var modelData
                Layout.fillWidth: true
                spacing: Tokens.spacing.extraSmall / 2

                Rectangle {
                    Layout.fillWidth: true
                    implicitHeight: headerRow.implicitHeight + Tokens.padding.medium * 2
                    radius: Tokens.rounding.medium
                    color: Colours.tPalette.m3surfaceContainer

                    RowLayout {
                        id: headerRow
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
                            text: qsTr("%1 variables").arg(modelData.items.length)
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
                    id: variableRows
                    Layout.fillWidth: true
                    active: root.expandedGroup === modelData.name
                    visible: active
                    property var entries: modelData.items

                    sourceComponent: Component {
                        ColumnLayout {
                            width: variableRows.width
                            spacing: Tokens.spacing.extraSmall / 2

                            Repeater {
                                model: variableRows.entries

                                delegate: Rectangle {
                                    required property var modelData
                                    Layout.fillWidth: true
                                    implicitHeight: Math.max(valueField.visible ? valueField.implicitHeight : valueLabel.implicitHeight, titleColumn.implicitHeight) + Tokens.padding.medium * 2
                                    radius: Tokens.rounding.medium
                                    color: Colours.palette.m3surfaceContainerHigh

                                    RowLayout {
                                        anchors.fill: parent
                                        anchors.margins: Tokens.padding.medium
                                        spacing: Tokens.spacing.small

                                        ColumnLayout {
                                            id: titleColumn
                                            Layout.fillWidth: true
                                            spacing: 2

                                            StyledText {
                                                Layout.fillWidth: true
                                                text: modelData.key
                                                color: Colours.palette.m3onSurface
                                                font: Tokens.font.body.small
                                                elide: Text.ElideRight
                                            }

                                            StyledText {
                                                Layout.fillWidth: true
                                                text: modelData.source + (modelData.overridden ? qsTr(" · override") : qsTr(" · default")) + (modelData.duplicateCount ? qsTr(" · %1 duplicate(s)").arg(modelData.duplicateCount) : "")
                                                color: Colours.palette.m3onSurfaceVariant
                                                font: Tokens.font.label.small
                                                elide: Text.ElideMiddle
                                            }
                                        }

                                        StyledTextField {
                                            id: valueField
                                            Layout.preferredWidth: Math.min(250, root.width * 0.38)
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
                                            id: valueLabel
                                            visible: !modelData.editable
                                            Layout.maximumWidth: root.width * 0.38
                                            text: modelData.displayValue
                                            color: Colours.palette.m3onSurface
                                            font: Tokens.font.label.small
                                            elide: Text.ElideMiddle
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
                        }
                    }
                }
            }
        }

        StyledText {
            Layout.fillWidth: true
            visible: HyprConfigManager.variableGroups.length === 0 && HyprConfigManager.loaded
            text: qsTr("No returned Lua-table variables were discovered.")
            color: Colours.palette.m3onSurfaceVariant
            font: Tokens.font.label.small
        }

        SectionHeader {
            text: qsTr("Add a custom variable")
        }

        Rectangle {
            Layout.fillWidth: true
            implicitHeight: addColumn.implicitHeight + Tokens.padding.large * 2
            radius: Tokens.rounding.large
            color: Colours.tPalette.m3surfaceContainer

            ColumnLayout {
                id: addColumn
                anchors.fill: parent
                anchors.margins: Tokens.padding.large
                spacing: Tokens.spacing.small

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
