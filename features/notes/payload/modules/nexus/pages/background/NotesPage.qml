pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Layouts
import Quickshell
import Caelestia.Config
import Caelestia.I18n
import qs.modules.nexus.common
import qs.utils

PageBase {
    id: root

    title: Tr.tr("Notes")

    ColumnLayout {
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.top: parent.top
        width: root.cappedWidth
        spacing: Tokens.spacing.extraSmall / 2

        SectionHeader {
            first: true
            text: Tr.tr("Storage")
        }

        InfoRow {
            first: true
            label: Tr.tr("Location")
            subtext: Tr.tr("One Markdown file per note")
            value: `${Paths.state}/notes`
        }

        InfoRow {
            last: true
            label: Tr.tr("Data retention")
            subtext: Tr.tr("Removing the Notes feature does not remove your notes")
            value: Tr.tr("Persistent")
        }

        SectionHeader {
            text: Tr.tr("Actions")
        }

        RowButton {
            first: true
            last: true
            icon: "folder_open"
            text: Tr.tr("Open notes folder")
            subtext: Tr.tr("Open the Markdown storage directory")
            onClicked: Quickshell.execDetached([
                "sh",
                "-c",
                'mkdir -p "$1" && xdg-open "$1"',
                "sh",
                `${Paths.state}/notes`
            ])
        }
    }
}
