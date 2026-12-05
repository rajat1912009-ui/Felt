pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Layouts
import Caelestia.Config
import qs.components
import qs.components.controls
import qs.modules.nexus.common
import qs.services

PageBase {
    id: root

    title: qsTr("Keybinds")
    isSubPage: true

    // The custom source is visible immediately. The upstream/system source is
    // deliberately collapsed and is not read until the user expands it.
    property bool systemSectionExpanded: false
    property var expandedCustomGroups: []
    property var expandedSystemGroups: []
    property var unlockedIds: []
    property string editingId: ""
    property string bindName: ""
    property string bindKey: ""
    property string bindCommand: ""
    property bool pendingSave: false

    function containsId(id) {
        return unlockedIds.indexOf(id) >= 0;
    }

    function setUnlocked(id, unlocked) {
        const next = unlockedIds.slice();
        const index = next.indexOf(id);
        if (unlocked && index < 0) next.push(id);
        if (!unlocked && index >= 0) next.splice(index, 1);
        unlockedIds = next;
    }

    function toggleGroup(name, system) {
        const current = (system ? expandedSystemGroups : expandedCustomGroups).slice();
        const index = current.indexOf(name);
        if (index >= 0) current.splice(index, 1);
        else current.push(name);
        if (system) expandedSystemGroups = current;
        else expandedCustomGroups = current;
    }

    function editManaged(item) {
        editingId = item.id;
        bindName = item.name;
        bindKey = item.key;
        bindCommand = item.command;
        nameField.text = item.name;
        keyField.text = item.key;
        commandField.text = item.command;
    }

    function clearForm() {
        editingId = "";
        bindName = "";
        bindKey = "";
        bindCommand = "";
        nameField.text = "";
        keyField.text = "";
        commandField.text = "";
    }

    function saveDiscoveredShortcut(item, nextKey) {
        if (HyprConfigManager.updateDiscoveredKeybind(item, nextKey))
            setUnlocked(item.id, false);
    }

    ColumnLayout {
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.top: parent.top
        width: root.cappedWidth
        spacing: Tokens.spacing.extraSmall / 2

        SectionHeader {
            first: true
            text: qsTr("Custom keybinds")
        }

        StyledText {
            Layout.fillWidth: true
            text: qsTr("Shortcuts are read statically from Lua. Nexus never executes your configuration to discover bindings; unresolved dynamic calls are reported instead of guessed.")
            color: Colours.palette.m3onSurfaceVariant
            font: Tokens.font.label.small
            wrapMode: Text.WordWrap
        }

        StyledText {
            Layout.fillWidth: true
            text: qsTr("Bindings from ~/.config/caelestia/hypr-binds.lua are grouped by their Lua section comments. All entries start locked. Unlock a hand-written entry to change its shortcut, or unlock a managed entry to edit or remove it.")
            color: Colours.palette.m3onSurfaceVariant
            font: Tokens.font.label.small
            wrapMode: Text.WordWrap
        }

        Repeater {
            model: HyprConfigManager.customKeybindGroups

            delegate: ColumnLayout {
                required property var modelData
                Layout.fillWidth: true
                spacing: Tokens.spacing.extraSmall / 2

                Rectangle {
                    Layout.fillWidth: true
                    implicitHeight: groupHeader.implicitHeight + Tokens.padding.medium * 2
                    radius: Tokens.rounding.medium
                    color: Colours.tPalette.m3surfaceContainer

                    RowLayout {
                        id: groupHeader
                        anchors.fill: parent
                        anchors.leftMargin: Tokens.padding.largeIncreased
                        anchors.rightMargin: Tokens.padding.largeIncreased
                        spacing: Tokens.spacing.small

                        StyledText {
                            Layout.fillWidth: true
                            text: modelData.name
                            color: Colours.palette.m3onSurface
                            font: Tokens.font.title.small
                        }

                        StyledText {
                            text: qsTr("%1 binds").arg(modelData.items.length)
                            color: Colours.palette.m3onSurfaceVariant
                            font: Tokens.font.label.small
                        }

                        MaterialIcon {
                            text: root.expandedCustomGroups.includes(modelData.name) ? "expand_less" : "expand_more"
                            color: Colours.palette.m3onSurfaceVariant
                            fontStyle: Tokens.font.icon.medium
                        }
                    }

                    MouseArea {
                        anchors.fill: parent
                        cursorShape: Qt.PointingHandCursor
                        onClicked: root.toggleGroup(modelData.name, false)
                    }
                }

                Loader {
                    id: customRows
                    Layout.fillWidth: true
                    active: root.expandedCustomGroups.includes(modelData.name)
                    visible: active
                    property var entries: modelData.items

                    sourceComponent: Component {
                        ColumnLayout {
                            width: customRows.width
                            spacing: Tokens.spacing.extraSmall / 2

                            Repeater {
                                model: customRows.entries

                                delegate: Rectangle {
                                    required property var modelData
                                    property string editedKey: modelData.key
                                    Layout.fillWidth: true
                                    implicitHeight: rowColumn.implicitHeight + Tokens.padding.medium * 2
                                    radius: Tokens.rounding.medium
                                    color: Colours.palette.m3surfaceContainerHigh

                                    ColumnLayout {
                                        id: rowColumn
                                        anchors.fill: parent
                                        anchors.margins: Tokens.padding.medium
                                        spacing: Tokens.spacing.small

                                        RowLayout {
                                            Layout.fillWidth: true
                                            spacing: Tokens.spacing.small

                                            ColumnLayout {
                                                Layout.fillWidth: true
                                                spacing: 2

                                                StyledText {
                                                    Layout.fillWidth: true
                                                    text: modelData.name === modelData.key ? modelData.command : modelData.name
                                                    color: Colours.palette.m3onSurface
                                                    font: Tokens.font.body.small
                                                    elide: Text.ElideRight
                                                }

                                                StyledText {
                                                    Layout.fillWidth: true
                                                    text: modelData.key
                                                    color: Colours.palette.m3onSurface
                                                    font: Tokens.font.label.medium
                                                    elide: Text.ElideRight
                                                }

                                                StyledText {
                                                    Layout.fillWidth: true
                                                    text: modelData.source + ":" + modelData.line
                                                    color: Colours.palette.m3onSurfaceVariant
                                                    font: Tokens.font.label.small
                                                    elide: Text.ElideMiddle
                                                }
                                            }

                                            IconButton {
                                                visible: modelData.managed && root.containsId(modelData.id)
                                                enabled: HyprConfigManager.loaded && !HyprConfigManager.busy
                                                icon: "edit"
                                                type: IconButton.Text
                                                onClicked: root.editManaged(modelData)
                                            }

                                            IconButton {
                                                visible: modelData.managed && root.containsId(modelData.id)
                                                enabled: HyprConfigManager.loaded && !HyprConfigManager.busy
                                                icon: "delete"
                                                type: IconButton.Text
                                                onClicked: {
                                                    if (HyprConfigManager.deleteKeybind(modelData.id))
                                                        root.setUnlocked(modelData.id, false);
                                                }
                                            }

                                            IconButton {
                                                visible: modelData.sourceEditable
                                                enabled: HyprConfigManager.loaded && !HyprConfigManager.busy
                                                icon: root.containsId(modelData.id) ? "lock_open" : "lock"
                                                type: IconButton.Text
                                                onClicked: {
                                                    const unlock = !root.containsId(modelData.id);
                                                    root.setUnlocked(modelData.id, unlock);
                                                    editedKey = modelData.key;
                                                }
                                            }

                                            MaterialIcon {
                                                visible: !modelData.managed && !modelData.sourceEditable
                                                text: "lock"
                                                color: Colours.palette.m3onSurfaceVariant
                                                fontStyle: Tokens.font.icon.small
                                            }
                                        }

                                        RowLayout {
                                            Layout.fillWidth: true
                                            visible: !modelData.managed && root.containsId(modelData.id)
                                            StyledTextField {
                                                Layout.fillWidth: true
                                                text: editedKey
                                                placeholderText: qsTr("Shortcut")
                                                onTextEdited: editedKey = text
                                            }
                                            TextButton {
                                                text: qsTr("Save")
                                                type: TextButton.Tonal
                                                enabled: editedKey.trim().length > 0 && !HyprConfigManager.busy
                                                onClicked: root.saveDiscoveredShortcut(modelData, editedKey)
                                            }
                                            TextButton {
                                                text: qsTr("Cancel")
                                                type: TextButton.Text
                                                onClicked: root.setUnlocked(modelData.id, false)
                                            }
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }

        StyledText {
            Layout.fillWidth: true
            visible: HyprConfigManager.customKeybindGroups.length === 0 && HyprConfigManager.loaded
            text: qsTr("No custom bindings found yet. Add one below to create your first managed entry.")
            color: Colours.palette.m3onSurfaceVariant
            font: Tokens.font.label.small
            wrapMode: Text.WordWrap
        }

        StyledText {
            Layout.fillWidth: true
            visible: HyprConfigManager.customKeybindUnresolved > 0
            text: qsTr("%1 custom binding call(s) use dynamic shortcuts and could not be listed.").arg(HyprConfigManager.customKeybindUnresolved)
            color: Colours.palette.m3onSurfaceVariant
            font: Tokens.font.label.small
            wrapMode: Text.WordWrap
        }

        SectionHeader {
            text: qsTr("System keybinds")
        }

        Rectangle {
            Layout.fillWidth: true
            implicitHeight: systemHeader.implicitHeight + Tokens.padding.medium * 2
            radius: Tokens.rounding.medium
            color: Colours.tPalette.m3surfaceContainer

            RowLayout {
                id: systemHeader
                anchors.fill: parent
                anchors.leftMargin: Tokens.padding.largeIncreased
                anchors.rightMargin: Tokens.padding.largeIncreased
                spacing: Tokens.spacing.small

                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 2
                    StyledText {
                        text: qsTr("~/.config/hypr/hyprland/keybinds.lua")
                        color: Colours.palette.m3onSurface
                        font: Tokens.font.body.small
                    }
                    StyledText {
                        text: HyprConfigManager.systemKeybindsLoaded
                            ? qsTr("%1 discovered bindings").arg(HyprConfigManager.systemKeybinds.length)
                            : (root.systemSectionExpanded ? qsTr("Scanning system keybind file…") : qsTr("Collapsed by default. Expand to scan the system keybind file."))
                        color: Colours.palette.m3onSurfaceVariant
                        font: Tokens.font.label.small
                    }
                }

                MaterialIcon {
                    text: root.systemSectionExpanded ? "expand_less" : "expand_more"
                    color: Colours.palette.m3onSurfaceVariant
                    fontStyle: Tokens.font.icon.medium
                }
            }

            MouseArea {
                anchors.fill: parent
                cursorShape: Qt.PointingHandCursor
                onClicked: {
                    root.systemSectionExpanded = !root.systemSectionExpanded;
                    if (root.systemSectionExpanded)
                        HyprConfigManager.loadSystemKeybinds();
                    else
                        HyprConfigManager.unloadSystemKeybinds();
                }
            }
        }

        Loader {
            Layout.fillWidth: true
            active: root.systemSectionExpanded && HyprConfigManager.systemKeybindsLoaded
            visible: active
            sourceComponent: Component {
                ColumnLayout {
                    width: parent.width
                    spacing: Tokens.spacing.extraSmall / 2

                    Repeater {
                        model: HyprConfigManager.systemKeybindGroups

                        delegate: ColumnLayout {
                            required property var modelData
                            Layout.fillWidth: true
                            spacing: Tokens.spacing.extraSmall / 2

                            Rectangle {
                                Layout.fillWidth: true
                                implicitHeight: systemGroupHeader.implicitHeight + Tokens.padding.medium * 2
                                radius: Tokens.rounding.medium
                                color: Colours.tPalette.m3surfaceContainer

                                RowLayout {
                                    id: systemGroupHeader
                                    anchors.fill: parent
                                    anchors.leftMargin: Tokens.padding.largeIncreased
                                    anchors.rightMargin: Tokens.padding.largeIncreased
                                    spacing: Tokens.spacing.small

                                    StyledText {
                                        Layout.fillWidth: true
                                        text: modelData.name
                                        color: Colours.palette.m3onSurface
                                        font: Tokens.font.title.small
                                    }
                                    StyledText {
                                        text: qsTr("%1 binds").arg(modelData.items.length)
                                        color: Colours.palette.m3onSurfaceVariant
                                        font: Tokens.font.label.small
                                    }
                                    MaterialIcon {
                                        text: root.expandedSystemGroups.includes(modelData.name) ? "expand_less" : "expand_more"
                                        color: Colours.palette.m3onSurfaceVariant
                                        fontStyle: Tokens.font.icon.medium
                                    }
                                }

                                MouseArea {
                                    anchors.fill: parent
                                    cursorShape: Qt.PointingHandCursor
                                    onClicked: root.toggleGroup(modelData.name, true)
                                }
                            }

                            Loader {
                                id: systemRows
                                Layout.fillWidth: true
                                active: root.expandedSystemGroups.includes(modelData.name)
                                visible: active
                                property var entries: modelData.items
                                sourceComponent: Component {
                                    ColumnLayout {
                                        width: systemRows.width
                                        spacing: Tokens.spacing.extraSmall / 2

                                        Repeater {
                                            model: systemRows.entries
                                            delegate: Rectangle {
                                                required property var modelData
                                                property string editedKey: modelData.key
                                                Layout.fillWidth: true
                                                implicitHeight: systemRowColumn.implicitHeight + Tokens.padding.medium * 2
                                                radius: Tokens.rounding.medium
                                                color: Colours.palette.m3surfaceContainerHigh

                                                ColumnLayout {
                                                    id: systemRowColumn
                                                    anchors.fill: parent
                                                    anchors.margins: Tokens.padding.medium
                                                    spacing: Tokens.spacing.small

                                                    RowLayout {
                                                        Layout.fillWidth: true
                                                        spacing: Tokens.spacing.small
                                                        ColumnLayout {
                                                            Layout.fillWidth: true
                                                            spacing: 2
                                                            StyledText {
                                                                Layout.fillWidth: true
                                                                text: modelData.key
                                                                color: Colours.palette.m3onSurface
                                                                font: Tokens.font.body.small
                                                                elide: Text.ElideRight
                                                            }
                                                            StyledText {
                                                                Layout.fillWidth: true
                                                                text: modelData.command + "  ·  " + modelData.source + ":" + modelData.line
                                                                color: Colours.palette.m3onSurfaceVariant
                                                                font: Tokens.font.label.small
                                                                elide: Text.ElideMiddle
                                                            }
                                                        }
                                                        IconButton {
                                                            visible: modelData.sourceEditable
                                                            enabled: !HyprConfigManager.busy
                                                            icon: root.containsId(modelData.id) ? "lock_open" : "lock"
                                                            type: IconButton.Text
                                                            onClicked: {
                                                                const unlock = !root.containsId(modelData.id);
                                                                root.setUnlocked(modelData.id, unlock);
                                                                editedKey = modelData.key;
                                                            }
                                                        }
                                                        MaterialIcon {
                                                            visible: !modelData.sourceEditable
                                                            text: "lock"
                                                            color: Colours.palette.m3onSurfaceVariant
                                                            fontStyle: Tokens.font.icon.small
                                                        }
                                                    }

                                                    RowLayout {
                                                        Layout.fillWidth: true
                                                        visible: root.containsId(modelData.id)
                                                        StyledTextField {
                                                            Layout.fillWidth: true
                                                            text: editedKey
                                                            placeholderText: qsTr("Shortcut")
                                                            onTextEdited: editedKey = text
                                                        }
                                                        TextButton {
                                                            text: qsTr("Save")
                                                            type: TextButton.Tonal
                                                            enabled: editedKey.trim().length > 0 && !HyprConfigManager.busy
                                                            onClicked: root.saveDiscoveredShortcut(modelData, editedKey)
                                                        }
                                                        TextButton {
                                                            text: qsTr("Cancel")
                                                            type: TextButton.Text
                                                            onClicked: root.setUnlocked(modelData.id, false)
                                                        }
                                                    }
                                                }
                                            }
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }

        StyledText {
            Layout.fillWidth: true
            visible: root.systemSectionExpanded && HyprConfigManager.systemKeybindsLoaded
                && HyprConfigManager.systemKeybindGroups.length === 0 && HyprConfigManager.systemKeybindError.length === 0
            text: qsTr("No statically resolvable system keybinds were found in this file.")
            color: Colours.palette.m3onSurfaceVariant
            font: Tokens.font.label.small
            wrapMode: Text.WordWrap
        }

        StyledText {
            Layout.fillWidth: true
            visible: root.systemSectionExpanded && HyprConfigManager.systemKeybindsLoaded && HyprConfigManager.systemKeybinds.length > 0
            text: qsTr("Loop-generated shortcuts are shown individually but stay locked because they share one Lua source expression.")
            color: Colours.palette.m3onSurfaceVariant
            font: Tokens.font.label.small
            wrapMode: Text.WordWrap
        }

        StyledText {
            Layout.fillWidth: true
            visible: root.systemSectionExpanded && !HyprConfigManager.systemKeybindsLoaded
            text: qsTr("Reading system keybinds…")
            color: Colours.palette.m3onSurfaceVariant
            font: Tokens.font.label.small
        }

        StyledText {
            Layout.fillWidth: true
            visible: root.systemSectionExpanded && HyprConfigManager.systemKeybindError.length > 0
            text: HyprConfigManager.systemKeybindError
            color: Colours.palette.m3onSurfaceVariant
            font: Tokens.font.label.small
            wrapMode: Text.WordWrap
        }

        SectionHeader {
            text: root.editingId ? qsTr("Edit managed keybind") : qsTr("Create a keybind")
        }

        Rectangle {
            Layout.fillWidth: true
            implicitHeight: formColumn.implicitHeight + Tokens.padding.large * 2
            radius: Tokens.rounding.large
            color: Colours.tPalette.m3surfaceContainer

            ColumnLayout {
                id: formColumn
                anchors.fill: parent
                anchors.margins: Tokens.padding.large
                spacing: Tokens.spacing.small

                StyledTextField {
                    id: nameField
                    Layout.fillWidth: true
                    enabled: HyprConfigManager.loaded && !HyprConfigManager.busy
                    placeholderText: qsTr("Name, e.g. Open terminal")
                    text: root.bindName
                    onTextEdited: root.bindName = text
                }

                StyledTextField {
                    id: keyField
                    Layout.fillWidth: true
                    enabled: HyprConfigManager.loaded && !HyprConfigManager.busy
                    placeholderText: qsTr("Shortcut, e.g. SUPER + ALT + M")
                    text: root.bindKey
                    onTextEdited: root.bindKey = text
                }

                StyledTextField {
                    id: commandField
                    Layout.fillWidth: true
                    enabled: HyprConfigManager.loaded && !HyprConfigManager.busy
                    placeholderText: qsTr("Terminal command or executable path")
                    text: root.bindCommand
                    onTextEdited: root.bindCommand = text
                }

                StyledText {
                    Layout.fillWidth: true
                    text: qsTr("Managed keybinds are written to ~/.config/caelestia/hypr-binds.lua. A require(\"hypr-binds\") loader is added to hypr-user.lua when needed. The name is a Nexus label, not part of Hyprland's bind syntax.")
                    color: Colours.palette.m3onSurfaceVariant
                    font: Tokens.font.label.small
                    wrapMode: Text.WordWrap
                }

                RowLayout {
                    Layout.fillWidth: true
                    Item { Layout.fillWidth: true }
                    TextButton {
                        visible: root.editingId.length > 0
                        enabled: HyprConfigManager.loaded && !HyprConfigManager.busy
                        type: TextButton.Tonal
                        text: qsTr("Cancel")
                        onClicked: root.clearForm()
                    }
                    TextButton {
                        enabled: HyprConfigManager.loaded && !HyprConfigManager.busy && root.bindName.trim().length > 0 && root.bindKey.trim().length > 0 && root.bindCommand.trim().length > 0
                        text: root.editingId ? qsTr("Save changes") : qsTr("Add keybind")
                        onClicked: {
                            if (HyprConfigManager.saveKeybind(root.bindName, root.bindKey, root.bindCommand, root.editingId))
                                root.pendingSave = true;
                        }
                    }
                }
            }
        }

        RowLayout {
            Layout.fillWidth: true
            Item { Layout.fillWidth: true }
            TextButton {
                type: TextButton.Text
                enabled: HyprConfigManager.loaded && !HyprConfigManager.busy
                text: qsTr("Refresh")
                onClicked: HyprConfigManager.refresh()
            }
            TextButton {
                type: TextButton.Tonal
                enabled: HyprConfigManager.loaded && !HyprConfigManager.busy
                text: qsTr("Reload Hyprland")
                onClicked: HyprConfigManager.reloadHyprland()
            }
        }

        Connections {
            target: HyprConfigManager
            function onCustomKeybindGroupsChanged() {
                if (root.expandedCustomGroups.length === 0)
                    root.expandedCustomGroups = HyprConfigManager.customKeybindGroups.map(group => group.name);
            }
            function onSystemKeybindGroupsChanged() {
                if (root.expandedSystemGroups.length === 0)
                    root.expandedSystemGroups = HyprConfigManager.systemKeybindGroups.map(group => group.name);
            }
            function onLastMessageChanged() {
                if (!root.pendingSave || !(HyprConfigManager.lastMessage.startsWith("Keybind created.") || HyprConfigManager.lastMessage.startsWith("Keybind updated.")))
                    return;
                root.pendingSave = false;
                if (root.editingId.length > 0)
                    root.setUnlocked(root.editingId, false);
                root.clearForm();
                if (!root.expandedCustomGroups.includes("Custom keybinds"))
                    root.expandedCustomGroups = root.expandedCustomGroups.concat(["Custom keybinds"]);
            }
            function onLastErrorChanged() {
                if (root.pendingSave && HyprConfigManager.lastError.length > 0)
                    root.pendingSave = false;
            }
        }

        StyledText {
            Layout.fillWidth: true
            visible: HyprConfigManager.lastError.length > 0
            text: HyprConfigManager.lastError
            color: Colours.palette.m3error
            font: Tokens.font.label.small
            wrapMode: Text.WordWrap
        }

        StyledText {
            Layout.fillWidth: true
            visible: HyprConfigManager.lastMessage.length > 0 && !HyprConfigManager.lastError.length
            text: HyprConfigManager.lastMessage
            color: Colours.palette.m3primary
            font: Tokens.font.label.small
            wrapMode: Text.WordWrap
        }
    }

    Connections {
        target: HyprConfigManager
        function onLoadedChanged() {
            if (HyprConfigManager.loaded && root.expandedCustomGroups.length === 0)
                root.expandedCustomGroups = HyprConfigManager.customKeybindGroups.map(group => group.name);
        }
    }
}
