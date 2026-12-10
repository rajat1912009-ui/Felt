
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

    property var value

    readonly property string valueType: {
        if (value === null)
            return "null";
        if (Array.isArray(value))
            return "array";
        return typeof value;
    }

    readonly property list<string> typeNames: [
        "string", "number", "boolean", "object", "array", "null"
    ]

    signal valueEdited(var nextValue)

    /**
     * Creates an empty value for the selected JSON type.
     * @param typeName JSON type name.
     * @returns A default value matching the requested type.
     */
    function defaultValue(typeName: string): var {
        switch (typeName) {
        case "string":
            return "";
        case "number":
            return 0;
        case "boolean":
            return false;
        case "object":
            return ({});
        case "array":
            return [];
        default:
            return null;
        }
    }

    /**
     * Replaces the current value with the selected type's default.
     * @param typeName JSON type name.
     */
    function convertValue(typeName: string): void {
        valueEdited(defaultValue(typeName));
    }

    spacing: Tokens.spacing.small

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

            RowLayout {
                Layout.fillWidth: true
                spacing: Tokens.spacing.small

                StyledComboBox {
                    Layout.preferredWidth: 125

                    model: root.typeNames
                    currentIndex: root.typeNames.indexOf(root.valueType)

                    onActivated: index => root.convertValue(root.typeNames[index])
                }

                StyledTextField {
                    Layout.fillWidth: true

                    visible: root.valueType === "string"
                    text: root.valueType === "string" ? root.value : ""
                    placeholderText: Tr.tr("String value")

                    onEditingFinished: {
                        if (text !== root.value)
                            root.valueEdited(text);
                    }
                }

                StyledTextField {
                    Layout.fillWidth: true

                    visible: root.valueType === "number"
                    text: root.valueType === "number" ? String(root.value) : ""
                    placeholderText: Tr.tr("Number value")
                    validator: DoubleValidator {}

                    onEditingFinished: {
                        const parsed = Number(text);

                        if (text.trim().length > 0
                                && Number.isFinite(parsed)
                                && parsed !== root.value) {
                            root.valueEdited(parsed);
                        }
                    }
                }

                CheckBox {
                    visible: root.valueType === "boolean"
                    checked: root.valueType === "boolean" && root.value
                    text: checked ? "true" : "false"

                    onToggled: root.valueEdited(checked)
                }

                StyledText {
                    Layout.alignment: Qt.AlignVCenter

                    visible: root.valueType === "null"
                    text: "null"
                    color: Colours.palette.m3onSurfaceVariant
                    font: Tokens.font.label.medium
                }
            }

            Loader {
                id: objectEditorLoader

                Layout.fillWidth: true
                active: root.valueType === "object"
                source: Qt.resolvedUrl("JsonObjectEditor.qml")

                onLoaded: {
                    item.value = Qt.binding(() => root.value);
                }
            }

            Connections {
                target: objectEditorLoader.item

                function onValueEdited(nextValue): void {
                    root.valueEdited(nextValue);
                }
            }

            Loader {
                id: arrayEditorLoader

                Layout.fillWidth: true
                active: root.valueType === "array"
                source: Qt.resolvedUrl("JsonArrayEditor.qml")

                onLoaded: {
                    item.value = Qt.binding(() => root.value);
                }
            }

            Connections {
                target: arrayEditorLoader.item

                function onValueEdited(nextValue): void {
                    root.valueEdited(nextValue);
                }
            }
        }
    }
}

