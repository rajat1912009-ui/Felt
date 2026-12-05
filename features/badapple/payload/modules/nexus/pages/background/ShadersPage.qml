pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Layouts
import Caelestia.Config
import Caelestia.I18n
import qs.modules.background
import qs.modules.nexus.common

PageBase {
    id: root

    title: Tr.tr("Shaders")

    ColumnLayout {
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.top: parent.top
        width: root.cappedWidth
        spacing: Tokens.spacing.extraSmall / 2

        ToggleRow {
            first: true
            last: true
            text: Tr.tr("Bad Apple")
            subtext: Tr.tr("Toggle the Bad Apple video-mask shader overlay")
            checked: BadApplePlayer.running
            onToggled: BadApplePlayer.toggle()
        }

        // @uriel:shader-rows
    }
}
