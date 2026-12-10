
pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Caelestia.Config
import Caelestia.I18n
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

        SectionHeader {
            first: true
            text: Tr.tr("Configuration file")
        }

        Label {
            Layout.fillWidth: true
            text: store.path
            elide: Text.ElideMiddle
            wrapMode: Text.WrapAnywhere
        }

        Label {
            Layout.fillWidth: true
            text: store.statusText
            wrapMode: Text.WordWrap
        }

        Label {
            Layout.fillWidth: true
            visible: store.dirty
            text: Tr.tr("You have unsaved changes.")
            color: Colours.palette.m3tertiary
        }

        Label {
            Layout.fillWidth: true
            visible: store.errorMessage.length > 0
            text: store.errorMessage
            wrapMode: Text.WordWrap
            color: Colours.palette.m3error
        }

        Label {
            Layout.fillWidth: true
            visible: store.conflict
            text: Tr.tr("The file was modified outside this editor. Your current edits are preserved. Reloading will discard them.")
            wrapMode: Text.WordWrap
            color: Colours.palette.m3error
        }

        RowLayout {
            Layout.fillWidth: true

            Button {
                text: Tr.tr("Tree")
                enabled: !root.rawMode

                onClicked: {
                    root.rawMode = false;
                }
            }

            Button {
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

            Button {
                text: Tr.tr("Reload")
                enabled: store.loaded && !store.saving

                onClicked: {
                    store.reloadDiscardingChanges();
                }
            }

            Button {
                text: Tr.tr("Save")
                enabled: store.loaded && store.dirty && !store.saving && !store.conflict

                onClicked: {
                    store.save();
                }
            }
        }

        Rectangle {
            Layout.fillWidth: true
            Layout.preferredHeight: 1
            color: "#40808080"
        }

        JsonObjectEditor {
            Layout.fillWidth: true
            visible: !root.rawMode && store.loaded && store.errorMessage.length === 0
            value: store.document

            onValueEdited: nextValue => {
                store.updateDocument(nextValue);
            }
        }

        Label {
            Layout.fillWidth: true
            visible: !root.rawMode && store.loaded && store.errorMessage.length > 0
            text: Tr.tr("The configuration could not be parsed. Switch to Raw JSON to inspect or repair it.")
            wrapMode: Text.WordWrap
        }

        ColumnLayout {
            Layout.fillWidth: true
            visible: root.rawMode
            spacing: Tokens.spacing.small

            TextArea {
                id: rawEditor

                Layout.fillWidth: true
                Layout.preferredHeight: 420

                font.family: "monospace"
                font.pixelSize: 13
                wrapMode: TextEdit.NoWrap
                selectByMouse: true
                placeholderText: Tr.tr("Enter a JSON object...")
            }

            Button {
                text: Tr.tr("Apply JSON")
                enabled: store.loaded && !store.saving && !store.conflict

                onClicked: {
                    store.applyRaw(rawEditor.text);
                }
            }
        }

        Label {
            Layout.fillWidth: true
            text: Tr.tr("A .bak backup is created before overwriting an existing configuration. Removing this feature never deletes cli.json.")
            wrapMode: Text.WordWrap
            color: Colours.palette.m3outline
        }
    }
}

