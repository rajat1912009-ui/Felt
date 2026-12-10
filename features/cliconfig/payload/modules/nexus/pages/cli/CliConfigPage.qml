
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

    ConfigStore {
        id: store

        onRawTextChanged: {
            if (root.rawMode)
                rawEditor.text = store.rawText;
        }
    }

    ColumnLayout {
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.top: parent.top
        width: root.cappedWidth
        spacing: Tokens.spacing.medium

        StyledRect {
            Layout.fillWidth: true

            radius: Tokens.rounding.medium
            color: Colours.palette.m3surfaceContainer

            implicitHeight: contentColumn.implicitHeight
                + Tokens.padding.medium * 2

            ColumnLayout {
                id: contentColumn

                anchors.fill: parent
                anchors.margins: Tokens.padding.medium
                spacing: Tokens.spacing.medium

                SectionHeader {
                    first: true
                    text: Tr.tr("Configuration file")
                }

                StyledText {
                    Layout.fillWidth: true
                    text: store.path
                    elide: Text.ElideMiddle
                    wrapMode: Text.WrapAnywhere
                    color: Colours.palette.m3onSurfaceVariant
                }

                StyledText {
                    Layout.fillWidth: true
                    text: store.statusText
                    wrapMode: Text.WordWrap
                }

                StyledText {
                    Layout.fillWidth: true
                    visible: store.dirty
                    text: Tr.tr("You have unsaved changes.")
                    color: Colours.palette.m3tertiary
                }

                StyledText {
                    Layout.fillWidth: true
                    visible: store.errorMessage.length > 0
                    text: store.errorMessage
                    wrapMode: Text.WordWrap
                    color: Colours.palette.m3error
                }

                StyledText {
                    Layout.fillWidth: true
                    visible: store.conflict
                    text: Tr.tr("The file was modified outside this editor. Your current edits are preserved. Reloading will discard them.")
                    wrapMode: Text.WordWrap
                    color: Colours.palette.m3error
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Tokens.spacing.small

                    TextButton {
                        text: Tr.tr("Tree")
                        enabled: !root.rawMode

                        onClicked: root.rawMode = false
                    }

                    TextButton {
                        text: Tr.tr("Raw JSON")
                        enabled: root.rawMode

                        onClicked: {
                            root.rawMode = true;
                            rawEditor.text = store.dirty || !store.exists
                                ? JSON.stringify(store.document, null, 4)
                                : store.rawText;
                        }
                    }

                    Item {
                        Layout.fillWidth: true
                    }

                    TextButton {
                        text: Tr.tr("Reload")
                        enabled: store.loaded && !store.saving

                        onClicked: store.reloadDiscardingChanges()
                    }

                    TextButton {
                        text: Tr.tr("Save")
                        enabled: store.loaded
                            && store.dirty
                            && !store.saving
                            && !store.conflict

                        onClicked: store.save()
                    }
                }

                StyledRect {
                    Layout.fillWidth: true
                    Layout.preferredHeight: 1
                    color: Colours.palette.m3outlineVariant
                }

                JsonObjectEditor {
                    Layout.fillWidth: true
                    visible: !root.rawMode
                        && store.loaded
                        && store.errorMessage.length === 0

                    value: store.document

                    onValueEdited: nextValue => {
                        store.updateDocument(nextValue);
                    }
                }

                StyledText {
                    Layout.fillWidth: true
                    visible: !root.rawMode
                        && store.loaded
                        && store.errorMessage.length > 0

                    text: Tr.tr("The configuration could not be parsed. Switch to Raw JSON to inspect or repair it.")
                    wrapMode: Text.WordWrap
                    color: Colours.palette.m3error
                }

                ColumnLayout {
                    Layout.fillWidth: true
                    visible: root.rawMode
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
                        placeholderText: Tr.tr("Enter a JSON object...")

                        background: StyledRect {
                            color: Colours.palette.m3surfaceContainer
                            radius: Tokens.rounding.medium
                        }
                    }

                    TextButton {
                        text: Tr.tr("Apply JSON")
                        enabled: store.loaded
                            && !store.saving
                            && !store.conflict

                        onClicked: store.applyRaw(rawEditor.text)
                    }
                }

                StyledText {
                    Layout.fillWidth: true
                    text: Tr.tr("A .bak backup is created before overwriting an existing configuration. Removing this feature never deletes cli.json.")
                    wrapMode: Text.WordWrap
                    color: Colours.palette.m3outline
                }
            }
        }
    }
}

