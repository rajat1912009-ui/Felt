pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Caelestia.Config
import qs.components
import qs.components.controls
import qs.services

Item {
    id: root

    required property var config
    property bool opened: false
    signal closeRequested()
    signal retryModelsRequested()

    visible: opened
    z: 1000

    Rectangle {
        anchors.fill: parent
        z: 0
        color: "#99000000"

        MouseArea {
            anchors.fill: parent
            onClicked: root.closeRequested()
        }
    }

    StyledRect {
        id: panel

        z: 1
        anchors.centerIn: parent
        width: Math.max(0, Math.min(root.width - 24, 460))
        height: Math.max(0, Math.min(root.height - 24, 620))
        radius: Tokens.rounding.large
        color: Colours.tPalette.m3surfaceContainer

        ColumnLayout {
            anchors.fill: parent
            anchors.margins: Tokens.padding.medium
            spacing: Tokens.spacing.small

            RowLayout {
                Layout.fillWidth: true
                spacing: Tokens.spacing.small

                StyledText {
                    Layout.fillWidth: true
                    text: qsTr("AI settings")
                    font: Tokens.font.title.medium
                    color: Colours.palette.m3onSurface
                }

                IconButton {
                    icon: "refresh"
                    onClicked: root.retryModelsRequested()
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
                    width: Math.max(0, panel.width - Tokens.padding.medium * 2)
                    spacing: Tokens.spacing.small

                    StyledText {
                        Layout.fillWidth: true
                        text: qsTr("AI assistant")
                        font: Tokens.font.title.small
                        color: Colours.palette.m3onSurface
                    }

                    RowLayout {
                        Layout.fillWidth: true

                        StyledText {
                            Layout.fillWidth: true
                            text: qsTr("Enable AI assistant")
                            color: Colours.palette.m3onSurface
                            font: Tokens.font.body.medium
                        }

                        StyledSwitch {
                            checked: root.config.enabled
                            onToggled: root.config.enabled = checked
                        }
                    }

                    StyledText {
                        Layout.fillWidth: true
                        text: qsTr("Backends")
                        font: Tokens.font.title.small
                        color: Colours.palette.m3onSurface
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        StyledText {
                            Layout.fillWidth: true
                            text: qsTr("Local Ollama")
                            color: Colours.palette.m3onSurface
                        }
                        StyledSwitch {
                            disabled: !root.config.enabled
                            checked: root.config.enableOllama
                            onToggled: root.config.enableOllama = checked
                        }
                    }

                    StyledTextField {
                        Layout.fillWidth: true
                        enabled: root.config.enabled && root.config.enableOllama
                        placeholderText: qsTr("Ollama URL")
                        text: root.config.ollamaUrl
                        onEditingFinished: root.config.ollamaUrl = text.trim()
                    }

                    StyledTextField {
                        Layout.fillWidth: true
                        enabled: root.config.enabled && root.config.enableOllama
                        placeholderText: qsTr("Ollama model (optional)")
                        text: root.config.defaultOllamaModel
                        onEditingFinished: root.config.defaultOllamaModel = text.trim()
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        StyledText {
                            Layout.fillWidth: true
                            text: qsTr("OpenRouter (hosted)")
                            color: Colours.palette.m3onSurface
                        }
                        StyledSwitch {
                            disabled: !root.config.enabled
                            checked: root.config.enableOpenRouter
                            onToggled: root.config.enableOpenRouter = checked
                        }
                    }

                    StyledTextField {
                        Layout.fillWidth: true
                        enabled: root.config.enabled && root.config.enableOpenRouter
                        placeholderText: qsTr("OpenRouter API URL")
                        text: root.config.openRouterUrl
                        onEditingFinished: root.config.openRouterUrl = text.trim()
                    }

                    StyledTextField {
                        Layout.fillWidth: true
                        enabled: root.config.enabled && root.config.enableOpenRouter
                        placeholderText: qsTr("OpenRouter API key")
                        echoMode: TextInput.Password
                        text: root.config.openRouterApiKey
                        onEditingFinished: root.config.openRouterApiKey = text.trim()
                    }

                    StyledTextField {
                        Layout.fillWidth: true
                        enabled: root.config.enabled && root.config.enableOpenRouter
                        placeholderText: qsTr("OpenRouter model")
                        text: root.config.openRouterModel
                        onEditingFinished: root.config.openRouterModel = text.trim()
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        StyledText {
                            Layout.fillWidth: true
                            text: qsTr("OpenClaw")
                            color: Colours.palette.m3onSurface
                        }
                        StyledSwitch {
                            disabled: !root.config.enabled
                            checked: root.config.enableOpenClaw
                            onToggled: root.config.enableOpenClaw = checked
                        }
                    }

                    StyledTextField {
                        Layout.fillWidth: true
                        enabled: root.config.enabled && root.config.enableOpenClaw
                        placeholderText: qsTr("OpenClaw API URL")
                        text: root.config.openClawUrl
                        onEditingFinished: root.config.openClawUrl = text.trim()
                    }

                    StyledTextField {
                        Layout.fillWidth: true
                        enabled: root.config.enabled && root.config.enableOpenClaw
                        placeholderText: qsTr("OpenClaw token")
                        echoMode: TextInput.Password
                        text: root.config.openClawToken
                        onEditingFinished: root.config.openClawToken = text.trim()
                    }

                    StyledTextField {
                        Layout.fillWidth: true
                        enabled: root.config.enabled && root.config.enableOpenClaw
                        placeholderText: qsTr("OpenClaw model")
                        text: root.config.openClawModel
                        onEditingFinished: root.config.openClawModel = text.trim()
                    }

                    StyledText {
                        Layout.fillWidth: true
                        text: qsTr("System prompt")
                        font: Tokens.font.title.small
                        color: Colours.palette.m3onSurface
                    }

                    TextArea {
                        Layout.fillWidth: true
                        Layout.preferredHeight: 170
                        enabled: root.config.enabled
                        placeholderText: qsTr("Instructions sent before every conversation")
                        text: root.config.systemPrompt
                        color: Colours.palette.m3onSurface
                        placeholderTextColor: Colours.palette.m3outline
                        selectionColor: Colours.palette.m3primary
                        selectedTextColor: Colours.palette.m3onPrimary
                        font: Tokens.font.body.small
                        wrapMode: TextEdit.Wrap
                        selectByMouse: true
                        background: StyledRect {
                            radius: Tokens.rounding.medium
                            color: Colours.tPalette.m3surfaceContainerHigh
                            border.width: 1
                            border.color: Colours.palette.m3outlineVariant
                        }
                        onTextChanged: root.config.systemPrompt = text
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        StyledText {
                            Layout.fillWidth: true
                            text: qsTr("Enable agent tools")
                            color: Colours.palette.m3onSurface
                        }
                        StyledSwitch {
                            disabled: !root.config.enabled
                            checked: root.config.enableCelestialMode
                            onToggled: root.config.enableCelestialMode = checked
                        }
                    }

                    StyledText {
                        Layout.fillWidth: true
                        text: qsTr("Tools can launch applications, run Caelestia commands, query weather, and set timers. Tool calls are executed automatically when enabled.")
                        wrapMode: Text.Wrap
                        color: Colours.palette.m3outline
                        font: Tokens.font.body.small
                    }
                }
            }
        }
    }
}
