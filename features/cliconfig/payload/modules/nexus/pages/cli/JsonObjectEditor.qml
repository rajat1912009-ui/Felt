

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

    readonly property bool validObject: value !== null
        && typeof value === "object"
        && !Array.isArray(value)

    signal valueEdited(var nextValue)

    /**
     * Creates a default value for a JSON type.
     * @param typeName JSON type name.
     * @returns A value matching the requested type.
     */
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

    /**
     * Replaces an existing property without changing other properties.
     * @param key Property name.
     * @param nextValue Replacement JSON value.
     */
    function replaceValue(key: string, nextValue: var): void {
        if (!root.validObject)
            return;

        const updatedObject = Object.assign(Object.create(null), root.value);
        updatedObject[key] = nextValue;
        root.valueEdited(updatedObject);
    }

    /**
     * Removes a property from the object.
     * @param key Property name.
     */
    function removeKey(key: string): void {
        if (!root.validObject)
            return;

        const updatedObject = Object.assign(Object.create(null), root.value);
        delete updatedObject[key];
        root.valueEdited(updatedObject);
    }

    /**
     * Adds a property using the selected type and initial value.
     * Rejects empty names, duplicate names and invalid numbers.
     */
    function addKey(): void {
        if (!root.validObject)
            return;

        const cleanKey = newKeyField.text.trim();

        if (!cleanKey || Object.prototype.hasOwnProperty.call(root.value, cleanKey))
            return;

        const typeName = newValueType.currentText;
        let initialValue = root.createDefaultValue(typeName);

        if (typeName === "string") {
            initialValue = newValueField.text;
        } else if (typeName === "number") {
            const parsedNumber = Number(newValueField.text);

            if (newValueField.text.trim().length === 0
                    || !Number.isFinite(parsedNumber))
                return;

            initialValue = parsedNumber;
        }

        const updatedObject = Object.assign(Object.create(null), root.value);
        updatedObject[cleanKey] = initialValue;

        root.valueEdited(updatedObject);

        newKeyField.text = "";
        newValueField.text = "";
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
                model: root.validObject ? Object.keys(root.value) : []

                delegate: ColumnLayout {
                    required property string modelData

                    Layout.fillWidth: true
                    spacing: Tokens.spacing.small

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: Tokens.spacing.small

                        StyledText {
                            Layout.fillWidth: true
                            text: modelData
                            color: Colours.palette.m3onSurface
                            font: Tokens.font.label.large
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
                    placeholderText: Tr.tr("Property name")
                }

                StyledComboBox {
                    id: newValueType

                    Layout.preferredWidth: 125
                    model: ["string", "number", "boolean", "object", "array", "null"]
                    currentIndex: 0
                }
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: Tokens.spacing.small

                StyledTextField {
                    id: newValueField

                    Layout.fillWidth: true
                    visible: newValueType.currentText === "string"
                        || newValueType.currentText === "number"

                    placeholderText: newValueType.currentText === "number"
                        ? Tr.tr("Initial number value")
                        : Tr.tr("Initial string value")

                    validator: newValueType.currentText === "number"
                        ? numberValidator
                        : null

                    onVisibleChanged: {
                        if (!visible)
                            text = "";
                    }
                }

                TextButton {
                    text: Tr.tr("Add property")
                    type: TextButton.Filled

                    enabled: root.validObject
                        && newKeyField.text.trim().length > 0
                        && (newValueType.currentText !== "number"
                            || (newValueField.text.trim().length > 0
                                && Number.isFinite(Number(newValueField.text))))

                    onClicked: root.addKey()
                }
            }
        }
    }

    DoubleValidator {
        id: numberValidator
    }
}
