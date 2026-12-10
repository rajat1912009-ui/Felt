
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ColumnLayout {
    id: root

    property var value: ({})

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

    function replaceValue(key: string, nextValue: var): void {
        const updatedObject = Object.assign(Object.create(null), root.value);
        updatedObject[key] = nextValue;
        valueEdited(updatedObject);
    }

    function removeKey(key: string): void {
        const updatedObject = Object.assign(Object.create(null), root.value);
        delete updatedObject[key];
        valueEdited(updatedObject);
    }

    function renameKey(oldKey: string, newKey: string): bool {
        const cleanKey = newKey.trim();

        if (!cleanKey || cleanKey === oldKey)
            return false;

        if (Object.prototype.hasOwnProperty.call(root.value, cleanKey))
            return false;

        const updatedObject = Object.create(null);

        for (const existingKey of Object.keys(root.value)) {
            const targetKey = existingKey === oldKey ? cleanKey : existingKey;
            updatedObject[targetKey] = root.value[existingKey];
        }

        valueEdited(updatedObject);
        return true;
    }

    function addKey(): void {
        const cleanKey = newKeyField.text.trim();

        if (!cleanKey || Object.prototype.hasOwnProperty.call(root.value, cleanKey))
            return;

        const updatedObject = Object.assign(Object.create(null), root.value);
        updatedObject[cleanKey] = root.createDefaultValue(newValueType.currentText);

        valueEdited(updatedObject);
        newKeyField.text = "";
    }

    Repeater {
        model: Object.keys(root.value)

        delegate: ColumnLayout {
            required property string modelData

            Layout.fillWidth: true
            spacing: 4

            RowLayout {
                Layout.fillWidth: true

                TextField {
                    id: keyField

                    Layout.preferredWidth: 150
                    text: modelData
                    placeholderText: "Property name"

                    onEditingFinished: {
                        if (!root.renameKey(modelData, text))
                            text = modelData;
                    }
                }

                Button {
                    text: "Remove"
                    onClicked: root.removeKey(modelData)
                }
            }

            JsonValueEditor {
                Layout.fillWidth: true
                Layout.leftMargin: 12
                value: root.value[modelData]
                onValueEdited: nextValue => root.replaceValue(modelData, nextValue)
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

        TextField {
            id: newKeyField

            Layout.fillWidth: true
            placeholderText: "New property name"
        }

        ComboBox {
            id: newValueType

            model: ["string", "number", "boolean", "object", "array", "null"]
        }

        Button {
            text: "Add"
            enabled: newKeyField.text.trim().length > 0
            onClicked: root.addKey()
        }
    }
}

