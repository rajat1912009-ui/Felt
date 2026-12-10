pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Layouts
import Caelestia.Config
import Caelestia.I18n
import qs.components
import qs.components.controls
import qs.services

StyledRect {
    id: root

    property var value
    property string keyLabel: ""
    property int depth: 0
    property bool isRoot: false
    property bool removable: false

    signal valueEdited(var nextValue)
    signal removeRequested()

    readonly property string valueType: {
        if (value === null || value === undefined)
            return "null";
        if (Array.isArray(value))
            return "array";
        return typeof value;
    }

    readonly property list<string> typeOrder: ["string", "number", "boolean", "object", "array", "null"]

    function shortType(t: string): string {
        switch (t) {
        case "string": return "str";
        case "number": return "num";
        case "boolean": return "bool";
        case "object": return "obj";
        case "array": return "arr";
        default: return "null";
        }
    }

    function defaultFor(t: string): var {
        switch (t) {
        case "string": return "";
        case "number": return 0;
        case "boolean": return false;
        case "object": return ({});
        case "array": return [];
        default: return null;
        }
    }

    function cycleType(): void {
        const idx = typeOrder.indexOf(valueType);
        const nextType = typeOrder[(idx + 1) % typeOrder.length];
        valueEdited(defaultFor(nextType));
    }

    function setObjectKey(k: string, v: var): void {
        const copy = Object.assign({}, root.value);
        copy[k] = v;
        valueEdited(copy);
    }

    function deleteObjectKey(k: string): void {
        const copy = Object.assign({}, root.value);
        delete copy[k];
        valueEdited(copy);
    }

    function setArrayIndex(i: int, v: var): void {
        const copy = root.value.slice();
        copy[i] = v;
        valueEdited(copy);
    }

    function deleteArrayIndex(i: int): void {
        const copy = root.value.slice();
        copy.splice(i, 1);
        valueEdited(copy);
    }

    Layout.fillWidth: true
    implicitHeight: body.implicitHeight + Tokens.padding.medium * 2
    radius: Tokens.rounding.medium
    color: depth % 2 === 0 ? Colours.palette.m3surfaceContainer : Colours.palette.m3surfaceContainerHigh
    border.width: 1
    border.color: Colours.palette.m3outlineVariant

    ColumnLayout {
        id: body
        anchors.fill: parent
        anchors.margins: Tokens.padding.medium
        spacing: Tokens.spacing.small

        // Row header (hidden for root object)
        RowLayout {
            Layout.fillWidth: true
            visible: !root.isRoot
            spacing: Tokens.spacing.small

            StyledText {
                text: root.keyLabel
                color: Colours.palette.m3onSurface
                font: Tokens.font.label.large
                elide: Text.ElideRight
            }

            TextButton {
                text: root.shortType(root.valueType)
                type: TextButton.Tonal
                onClicked: root.cycleType()
            }

            // Inline editors for primitives
            StyledTextField {
                Layout.fillWidth: true
                visible: root.valueType === "string"
                text: root.valueType === "string" ? String(root.value) : ""
                placeholderText: Tr.tr("Value")
                onEditingFinished: {
                    if (text !== root.value)
                        root.valueEdited(text);
                }
            }

            StyledTextField {
                Layout.fillWidth: true
                visible: root.valueType === "number"
                text: root.valueType === "number" ? String(root.value) : ""
                placeholderText: "0"
                validator: DoubleValidator {}
                onEditingFinished: {
                    const n = Number(text);
                    if (text.trim().length > 0 && Number.isFinite(n) && n !== root.value)
                        root.valueEdited(n);
                }
            }

            TextButton {
                visible: root.valueType === "boolean"
                text: root.value ? "true" : "false"
                type: root.value ? TextButton.Filled : TextButton.Tonal
                onClicked: root.valueEdited(!root.value)
            }

            StyledText {
                visible: root.valueType === "null"
                text: "null"
                color: Colours.palette.m3onSurfaceVariant
                font: Tokens.font.body.small
            }

            Item {
                Layout.fillWidth: true
                visible: root.valueType !== "string" && root.valueType !== "number"
            }

            TextButton {
                visible: root.removable
                text: "✕"
                type: TextButton.Text
                onClicked: root.removeRequested()
            }
        }

        // Object children
        Repeater {
            model: root.valueType === "object" ? Object.keys(root.value) : []

            delegate: Loader {
                id: objChildLoader
                required property string modelData

                Layout.fillWidth: true
                source: Qt.resolvedUrl("JsonNodeCard.qml")

                onLoaded: {
                    item.keyLabel = modelData;
                    item.depth = root.depth + 1;
                    item.removable = true;
                    item.value = Qt.binding(() => root.value[modelData]);
                }

                Connections {
                    target: objChildLoader.item
                    function onValueEdited(nextVal): void {
                        root.setObjectKey(objChildLoader.modelData, nextVal);
                    }
                    function onRemoveRequested(): void {
                        root.deleteObjectKey(objChildLoader.modelData);
                    }
                }
            }
        }

        // Add key row for objects
        RowLayout {
            Layout.fillWidth: true
            visible: root.valueType === "object"
            spacing: Tokens.spacing.small

            StyledTextField {
                id: newKeyInput
                Layout.fillWidth: true
                placeholderText: Tr.tr("New key name...")
                onAccepted: addKeyBtn.clicked()
            }

            TextButton {
                id: addKeyBtn
                text: Tr.tr("+ Key")
                type: TextButton.Tonal
                enabled: newKeyInput.text.trim().length > 0 && !(newKeyInput.text.trim() in (root.value || {}))
                onClicked: {
                    const k = newKeyInput.text.trim();
                    if (!k)
                        return;
                    newKeyInput.text = "";
                    root.setObjectKey(k, "");
                }
            }
        }

        // Array children
        Repeater {
            model: root.valueType === "array" ? root.value.length : 0

            delegate: Loader {
                id: arrChildLoader
                required property int index

                Layout.fillWidth: true
                source: Qt.resolvedUrl("JsonNodeCard.qml")

                onLoaded: {
                    item.keyLabel = `[${index}]`;
                    item.depth = root.depth + 1;
                    item.removable = true;
                    item.value = Qt.binding(() => root.value[index]);
                }

                Connections {
                    target: arrChildLoader.item
                    function onValueEdited(nextVal): void {
                        root.setArrayIndex(arrChildLoader.index, nextVal);
                    }
                    function onRemoveRequested(): void {
                        root.deleteArrayIndex(arrChildLoader.index);
                    }
                }
            }
        }

        // Add item row for arrays (great for record.extraArgs flags)
        RowLayout {
            Layout.fillWidth: true
            visible: root.valueType === "array"
            spacing: Tokens.spacing.small

            StyledTextField {
                id: newItemInput
                Layout.fillWidth: true
                placeholderText: Tr.tr("New flag or item...")
                onAccepted: addItemBtn.clicked()
            }

            TextButton {
                id: addItemBtn
                text: Tr.tr("+ Add")
                type: TextButton.Tonal
                onClicked: {
                    const copy = root.value.slice();
                    copy.push(newItemInput.text);
                    newItemInput.text = "";
                    root.valueEdited(copy);
                }
            }
        }
    }
}
