import QtQuick
import QtQuick.Layouts
import QtQuick.Controls
import Caelestia.Config
import qs.components
import qs.components.controls
import qs.modules.nexus.common

PageBase {
    id: root

    title: qsTr("User configuration")
    isSubPage: true

    // The editor is a plain text view. It does not parse, execute, or reformat
    // the selected file, and saves are guarded against external edits.
    property string selectedPath: ""
    property string editorText: ""
    // Snapshot taken when a file is selected. Manager compares the disk file
    // against this exact text before saving to avoid clobbering outside edits.
    property string originalText: ""

    ColumnLayout {
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.top: parent.top
        width: root.cappedWidth
        spacing: Tokens.spacing.extraSmall / 2

        SectionHeader {
            first: true
            text: qsTr("Configuration files")
        }

        StyledText {
            Layout.fillWidth: true
            text: qsTr("Text files are discovered recursively under ~/.config/hypr and ~/.config/caelestia. Files larger than 512 KiB and binary-looking files are skipped. Skipped: %1 · unreadable: %2").arg(HyprConfigManager.skippedFiles).arg(HyprConfigManager.unreadableFiles)
            color: Colours.palette.m3outline
            font: Tokens.font.label.small
            wrapMode: Text.WordWrap
        }

        ListView {
            id: fileList
            Layout.fillWidth: true
            Layout.preferredHeight: 190
            clip: true
            spacing: Tokens.spacing.extraSmall
            model: HyprConfigManager.files

            delegate: RowButton {
                required property var modelData
                icon: modelData.isLua ? "code" : "description"
                text: modelData.relativePath
                subtext: modelData.path
                trailingIcon: root.selectedPath === modelData.path ? "check" : ""
                onClicked: {
                    root.selectedPath = modelData.path;
                    root.editorText = modelData.content;
                    root.originalText = modelData.content;
                    editor.text = modelData.content;
                }
            }
        }

        StyledText {
            Layout.fillWidth: true
            text: root.selectedPath.length ? root.selectedPath : qsTr("Select a configuration file")
            color: Colours.palette.m3onSurfaceVariant
            font: Tokens.font.label.small
            elide: Text.ElideMiddle
        }

        ScrollView {
            Layout.fillWidth: true
            Layout.preferredHeight: 330
            clip: true
            visible: root.selectedPath.length > 0

            TextArea {
                id: editor
                wrapMode: TextEdit.NoWrap
                selectByMouse: true
                color: Colours.palette.m3onSurface
                selectionColor: Colours.palette.m3primary
                selectedTextColor: Colours.palette.m3onPrimary
                font.family: "monospace"
                font.pointSize: Tokens.font.label.small.pointSize
                background: Rectangle {
                    color: Colours.tPalette.m3surfaceContainer
                    radius: Tokens.rounding.small
                }
                onTextChanged: root.editorText = text
            }
        }

        RowLayout {
            Layout.fillWidth: true
            Item { Layout.fillWidth: true }
            TextButton {
                type: TextButton.Text
                enabled: !HyprConfigManager.busy
                text: qsTr("Refresh files")
                onClicked: HyprConfigManager.refresh()
            }
            TextButton {
                enabled: !HyprConfigManager.busy && root.selectedPath.length > 0
                text: qsTr("Save file")
                onClicked: HyprConfigManager.saveFile(root.selectedPath, editor.text, root.originalText)
            }
            TextButton {
                type: TextButton.Tonal
                enabled: !HyprConfigManager.busy
                text: qsTr("Reload Hyprland")
                onClicked: HyprConfigManager.reloadHyprland()
            }
        }

        // If the selected file changes outside Nexus while the editor is clean,
        // follow the new snapshot. If it is dirty, preserve the draft and let the
        // manager's compare-before-write guard reject stale saves.
        Connections {
            target: HyprConfigManager
            function onFilesChanged() {
                if (!root.selectedPath || root.editorText !== root.originalText)
                    return;
                const current = HyprConfigManager.files.find(file => file.path === root.selectedPath);
                if (!current)
                    return;
                root.originalText = current.content;
                root.editorText = current.content;
                editor.text = current.content;
            }
            function updateSavedSnapshot() {
                if (root.selectedPath !== HyprConfigManager.lastWrittenPath)
                    return;
                root.originalText = HyprConfigManager.lastWrittenContent;
                root.editorText = HyprConfigManager.lastWrittenContent;
                editor.text = HyprConfigManager.lastWrittenContent;
            }
            function onLastWrittenPathChanged() { updateSavedSnapshot(); }
            function onLastWrittenContentChanged() { updateSavedSnapshot(); }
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
}
