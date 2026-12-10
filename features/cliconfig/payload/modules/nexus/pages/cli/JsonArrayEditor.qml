

pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Caelestia.Config
import Caelestia.I18n
import qs.components
import qs.components.controls
import qs.services

ColumnLayout {
    id: root

    property var value: []

    signal valueEdited(var nextValue)

    function createDefaultValue(typeName: string): var {
        switch (typeName) {
        case "number": return 0;
        case "boolean": return false;
        case "object": return ({});
        case "array": return [];
        case "null": return null;
        default: return "";
        }
    }

    function replaceAt(index: int, nextValue: var): void {
        const nextArray = root.value.slice();
        nextArray[index] = nextValue;
        valueEdited(nextArray);
    }

    function removeAt(index: int): void {
        const nextArray = root.value.slice();
        nextArray.splice(index, 1);
        valueEdited(nextArray);
    }

    function moveAt(index: int, offset: int): void {
        const destination = index + offset;

        if (destination < 0 || destination >= root.value.length)
            return;

        const nextArray = root.value.slice();
        const selectedValue = nextArray[index];

        nextArray[index] = nextArray[destination];
        nextArray[destination] = selectedValue;

        valueEdited(nextArray);
    }

    function addValue(): void {
        const nextArray = root.value.slice();
        nextArray.push(root.createDefaultValue(newValueType.currentText));
        valueEdited(nextArray);
    }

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

            Repeater {
                model: root.value

                delegate: ColumnLayout {
                    required property var modelData
                    required property int index

                    Layout.fillWidth: true
                    spacing: Tokens.spacing.small

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: Tokens.spacing.small

                        StyledText {
                            text: `#${index}`
                            color: Colours.palette.m3onSurfaceVariant
                            font: Tokens.font.label.medium
                        }

                        Item {
                            Layout.fillWidth: true
                        }

                        TextButton {
                            text: "↑"
                            enabled: index > 0
                            type: TextButton.Text

                            onClicked: root.moveAt(index, -1)
                        }

                        TextButton {
                            text: "↓"
                            enabled: index < root.value.length - 1
                            type: TextButton.Text

                            onClicked: root.moveAt(index, 1)
                        }

                        TextButton {
                            text: Tr.tr("Remove")
                            type: TextButton.Text

                            onClicked: root.removeAt(index)
                        }
                    }

                    JsonValueEditor {
                        Layout.fillWidth: true
                        Layout.leftMargin: Tokens.padding.medium

                        value: modelData

                        onValueEdited: nextValue => {
                            root.replaceAt(index, nextValue);
                        }
                    }

                    StyledRect {
                        Layout.fillWidth: true
                        Layout.preferredHeight: 1
                        color: Colours.palette.m3outlineVariant
                    }
                }
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: Tokens.spacing.small

                StyledComboBox {
                    id: newValueType

                    Layout.preferredWidth: 125

                    model: ["string", "number", "boolean", "object", "array", "null"]
                }

                TextButton {
                    text: Tr.tr("Add entry")
                    type: TextButton.Filled

                    onClicked: root.addValue()
                }
            }
        }
    }
}

