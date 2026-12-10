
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

    spacing: Tokens.spacing.medium

    Repeater {
        model: Object.keys(root.value)

        delegate: ColumnLayout {
            required property string modelData

            Layout.fillWidth: true
            spacing: Tokens.spacing.small

            RowLayout {
                Layout.fillWidth: true
                spacing: Tokens.spacing.small

                StyledTextField {
                    id: keyField

                    Layout.fillWidth: true
                    Layout.preferredWidth: 150

                    text: modelData
                    placeholderText: Tr.tr("Property name")
                    supportingText: Tr.tr("Rename property")

                    onEditingFinished: {
                        if (!root.renameKey(modelData, text))
                            text = modelData;
                    }
                }

                TextButton {
                    text: Tr.tr("Remove")
                    type: TextButton.Text

                    onClicked: root.removeKey(modelData)
                }
            }

            JsonValueEditor {
                Layout.fillWidth: true
                Layout.leftMargin: Tokens.padding.medium

                value: root.value[modelData]

                onValueEdited: nextValue => {
                    root.replaceValue(modelData, nextValue);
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

        StyledTextField {
            id: newKeyField

            Layout.fillWidth: true
            placeholderText: Tr.tr("New property name")
        }

        StyledComboBox {
            id: newValueType

            Layout.preferredWidth: 125
            model: ["string", "number", "boolean", "object", "array", "null"]
            currentIndex: 0
        }

        TextButton {
            text: Tr.tr("Add")
            type: TextButton.Filled
            enabled: newKeyField.text.trim().length > 0

            onClicked: root.addKey()
        }
    }
}

