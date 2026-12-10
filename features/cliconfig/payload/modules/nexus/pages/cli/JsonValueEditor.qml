
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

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

    function convertValue(typeName: string): void {
        valueEdited(defaultValue(typeName));
    }

    RowLayout {
        Layout.fillWidth: true

        ComboBox {
            Layout.preferredWidth: 115
            model: root.typeNames
            currentIndex: root.typeNames.indexOf(root.valueType)
            onActivated: index => root.convertValue(root.typeNames[index])
        }

        TextField {
            Layout.fillWidth: true
            visible: root.valueType === "string"
            text: root.valueType === "string" ? root.value : ""
            placeholderText: "String value"
            onEditingFinished: {
                if (text !== root.value)
                    root.valueEdited(text);
            }
        }

        TextField {
            Layout.fillWidth: true
            visible: root.valueType === "number"
            text: root.valueType === "number" ? String(root.value) : ""
            placeholderText: "Number value"
            validator: DoubleValidator {}
            onEditingFinished: {
                const parsed = Number(text);
                if (Number.isFinite(parsed) && parsed !== root.value)
                    root.valueEdited(parsed);
            }
        }

        CheckBox {
            visible: root.valueType === "boolean"
            checked: root.valueType === "boolean" && root.value
            text: checked ? "true" : "false"
            onToggled: root.valueEdited(checked)
        }

        Label {
            visible: root.valueType === "null"
            text: "null"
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

