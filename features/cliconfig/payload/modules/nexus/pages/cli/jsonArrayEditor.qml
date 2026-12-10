
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ColumnLayout {
    id: root

    property var value: []

    signal valueEdited(var nextValue)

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
        nextArray.push(newValueType.currentValue);
        valueEdited(nextArray);
    }

    Repeater {
        model: root.value

        delegate: ColumnLayout {
            required property var modelData
            required property int index

            Layout.fillWidth: true
            spacing: 4

            RowLayout {
                Layout.fillWidth: true

                Label {
                    text: `#${index}`
                }

                Item {
                    Layout.fillWidth: true
                }

                Button {
                    text: "↑"
                    enabled: index > 0
                    onClicked: root.moveAt(index, -1)
                }

                Button {
                    text: "↓"
                    enabled: index < root.value.length - 1
                    onClicked: root.moveAt(index, 1)
                }

                Button {
                    text: "Remove"
                    onClicked: root.removeAt(index)
                }
            }

            JsonValueEditor {
                Layout.fillWidth: true
                Layout.leftMargin: 12
                value: modelData
                onValueEdited: nextValue => root.replaceAt(index, nextValue)
            }

            Rectangle {
                Layout.fillWidth: true
                Layout.preferredHeight: 1
                color: "#40808080"
            }
        }
    }

    RowLayout {
        Layout.fillWidth: true

        ComboBox {
            id: newValueType

            property var currentValue: {
                switch (currentText) {
                case "number": return 0;
                case "boolean": return false;
                case "object": return ({});
                case "array": return [];
                case "null": return null;
                default: return "";
                }
            }

            model: ["string", "number", "boolean", "object", "array", "null"]
        }

        Button {
            text: "Add entry"
            onClicked: root.addValue()
        }
    }
}

