pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Caelestia.Config
import Caelestia.I18n
import qs.components
import qs.components.controls
import qs.services
import qs.modules.nexus.common

PageBase {
    id: root

    title: Tr.tr("CLI Configuration")

    property bool rawMode: false
    readonly property CliConfigStore store: CliConfigStore {}

    ColumnLayout {
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.top: parent.top
        width: root.cappedWidth
        spacing: Tokens.spacing.extraSmall / 2

        // Top control bar
        ConnectedRect {
            Layout.fillWidth: true
            first: true
            last: true
            implicitHeight: headerCol.implicitHeight + Tokens.padding.large * 2

            ColumnLayout {
                id: headerCol
                anchors.fill: parent
                anchors.margins: Tokens.padding.large
                spacing: Tokens.spacing.small

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Tokens.spacing.small

                    StyledText {
                        Layout.fillWidth: true
                        text: root.store.configPath
                        elide: Text.ElideMiddle
                        color: Colours.palette.m3onSurfaceVariant
                        font: Tokens.font.body.small
                    }

                    StyledText {
                        text: root.store.dirty ? Tr.tr("Unsaved") : root.store.statusText
                        color: root.store.dirty ? Colours.palette.m3tertiary : Colours.palette.m3onSurfaceVariant
                        font: Tokens.font.label.medium
                    }
                }

                StyledText {
                    Layout.fillWidth: true
                    visible: root.store.errorText.length > 0
                    text: root.store.errorText
                    wrapMode: Text.WordWrap
                    color: Colours.palette.m3error
                    font: Tokens.font.body.small
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Tokens.spacing.small

                    TextButton {
                        text: Tr.tr("Visual")
                        type: !root.rawMode ? TextButton.Filled : TextButton.Tonal
                        onClicked: root.rawMode = false
                    }

                    TextButton {
                        text: Tr.tr("Raw JSON")
                        type: root.rawMode ? TextButton.Filled : TextButton.Tonal
                        onClicked: {
                            root.rawMode = true;
                            rawEditor.text = JSON.stringify(root.store.doc, null, 4);
                        }
                    }

                    Item { Layout.fillWidth: true }

                    TextButton {
                        text: Tr.tr("Reload")
                        type: TextButton.Text
                        enabled: root.store.loaded && !root.store.saving
                        onClicked: root.store.reload()
                    }

                    TextButton {
                        text: Tr.tr("Save")
                        type: TextButton.Filled
                        enabled: root.store.loaded && root.store.dirty && !root.store.saving
                        onClicked: root.store.save()
                    }
                }
            }
        }

        // Visual mode
        CliPresetsSection {
            visible: !root.rawMode
            store: root.store
        }

        SectionHeader {
            visible: !root.rawMode
            text: Tr.tr("All keys")
        }

        JsonNodeCard {
            Layout.fillWidth: true
            visible: !root.rawMode && root.store.loaded
            value: root.store.doc
            depth: 0
            isRoot: true
            onValueEdited: nextVal => root.store.commit(nextVal, "")
        }

        // Raw JSON mode
        SectionHeader {
            visible: root.rawMode
            text: Tr.tr("Raw JSON")
        }

        ConnectedRect {
            Layout.fillWidth: true
            visible: root.rawMode
            first: true
            last: true
            implicitHeight: rawCol.implicitHeight + Tokens.padding.medium * 2

            ColumnLayout {
                id: rawCol
                anchors.fill: parent
                anchors.margins: Tokens.padding.medium
                spacing: Tokens.spacing.small

                TextArea {
                    id: rawEditor
                    Layout.fillWidth: true
                    Layout.preferredHeight: 420
                    font: Tokens.font.body.small
                    color: Colours.palette.m3onSurface
                    placeholderTextColor: Colours.palette.m3onSurfaceVariant
                    selectionColor: Qt.alpha(Colours.palette.m3primary, 0.4)
                    selectedTextColor: Colours.palette.m3onSurface
                    wrapMode: TextEdit.NoWrap
                    selectByMouse: true
                    padding: Tokens.padding.medium
                    placeholderText: "{}"

                    background: StyledRect {
                        color: Colours.palette.m3surfaceContainerHigh
                        radius: Tokens.rounding.medium
                        border.width: 1
                        border.color: Colours.palette.m3outlineVariant
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    Item { Layout.fillWidth: true }
                    TextButton {
                        text: Tr.tr("Apply JSON")
                        type: TextButton.Filled
                        enabled: root.store.loaded && !root.store.saving
                        onClicked: root.store.applyRawJson(rawEditor.text)
                    }
                }
            }
        }
    }
}
