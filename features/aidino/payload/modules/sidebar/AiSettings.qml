pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Caelestia.Config
import qs.components
import qs.components.controls

Item {
    id: root

    required property var config
    property bool opened: false
    signal closeRequested()

    visible: opened
    z: 1000

    Rectangle {
        anchors.fill: parent
        color: "#99000000"

        MouseArea {
            anchors.fill: parent
            onClicked: root.closeRequested()
        }
    }

    StyledRect {
        id: panel

        anchors.centerIn: parent
        width: Math.min(root.width - 24, 460)
        height: Math.min(root.height - 24, 620)
        radius: Tokens.rounding.large
        color: Colours.tPalette.m3surfaceContainer

        ColumnLayout {
            anchors.fill: parent
            anchors.margins: Tokens.padding.medium
            spacing: Tokens.spacing.small

            RowLayout {
                Layout.fillWidth: true

                StyledText {
                    Layout.fillWidth: true
                    text: qsTr("AI settings")
                    font: Tokens.font.title.medium
                    color: Colours.palette.m3onSurface
                }

                IconButton {
                    icon: "close"
                    onClicked: root.closeRequested()
                }
            }

            ScrollView {
                Layout.fillWidth: true
                Layout.fillHeight: true
                clip: true

                ColumnLayout {
                    width: panel.width - Tokens.padding.medium * 2
                    spacing: Tokens.spacing.small

                    Label {
                        text: qsTr("Backends")
                        font.bold: true
                    }

                    CheckBox {
                        Layout.fillWidth: true
                        text: qsTr("Local Ollama")
                        checked: root.config.enableOllama
                        onToggled: root.config.enableOllama = checked
                    }

                    TextField {
                        Layout.fillWidth: true
                        placeholderText: qsTr("Ollama URL")
                        text: root.config.ollamaUrl
                        onEditingFinished: root.config.ollamaUrl = text.trim()
                    }

                    TextField {
                        Layout.fillWidth: true
                        placeholderText: qsTr("Ollama model (leave empty for first detected model)")
                        text: root.config.defaultOllamaModel
                        onEditingFinished: root.config.defaultOllamaModel = text.trim()
                    }

                    CheckBox {
                        Layout.fillWidth: true
                        text: qsTr("OpenRouter (hosted)")
                        checked: root.config.enableOpenRouter
                        onToggled: root.config.enableOpenRouter = checked
                    }

                    TextField {
                        Layout.fillWidth: true
                        placeholderText: qsTr("OpenRouter API URL")
                        text: root.config.openRouterUrl
                        onEditingFinished: root.config.openRouterUrl = text.trim()
                    }

                    TextField {
                        Layout.fillWidth: true
                        placeholderText: qsTr("OpenRouter API key")
                        echoMode: TextInput.Password
                        text: root.config.openRouterApiKey
                        onEditingFinished: root.config.openRouterApiKey = text.trim()
                    }

                    TextField {
                        Layout.fillWidth: true
                        placeholderText: qsTr("OpenRouter model")
                        text: root.config.openRouterModel
                        onEditingFinished: root.config.openRouterModel = text.trim()
                    }

                    CheckBox {
                        Layout.fillWidth: true
                        text: qsTr("OpenClaw")
                        checked: root.config.enableOpenClaw
                        onToggled: root.config.enableOpenClaw = checked
                    }

                    TextField {
                        Layout.fillWidth: true
                        placeholderText: qsTr("OpenClaw API URL")
                        text: root.config.openClawUrl
                        onEditingFinished: root.config.openClawUrl = text.trim()
                    }

                    TextField {
                        Layout.fillWidth: true
                        placeholderText: qsTr("OpenClaw token")
                        echoMode: TextInput.Password
                        text: root.config.openClawToken
                        onEditingFinished: root.config.openClawToken = text.trim()
                    }

                    TextField {
                        Layout.fillWidth: true
                        placeholderText: qsTr("OpenClaw model")
                        text: root.config.openClawModel
                        onEditingFinished: root.config.openClawModel = text.trim()
                    }

                    Label {
                        text: qsTr("System prompt")
                        font.bold: true
                    }

                    TextArea {
                        Layout.fillWidth: true
                        Layout.preferredHeight: 170
                        placeholderText: qsTr("Instructions sent before every conversation")
                        text: root.config.systemPrompt
                        wrapMode: TextEdit.Wrap
                        selectByMouse: true
                        onTextChanged: root.config.systemPrompt = text
                    }

                    CheckBox {
                        Layout.fillWidth: true
                        text: qsTr("Enable agent tools")
                        checked: root.config.enableCelestialMode
                        onToggled: root.config.enableCelestialMode = checked
                    }

                    Label {
                        Layout.fillWidth: true
                        text: qsTr("Tools can launch applications, run Caelestia commands, query weather, and set timers. Tool calls are executed automatically when enabled.")
                        wrapMode: Text.Wrap
                        color: Colours.palette.m3outline
                    }
                }
            }
        }
    }
}
