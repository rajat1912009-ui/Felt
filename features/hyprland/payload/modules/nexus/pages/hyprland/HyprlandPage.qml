import QtQuick
import QtQuick.Layouts
import Caelestia.Config
import qs.modules.nexus.common

PageBase {
    id: root

    title: qsTr("Hyprland")

    ColumnLayout {
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.top: parent.top
        width: root.cappedWidth
        spacing: Tokens.spacing.extraSmall / 2

        NavRow {
            first: true
            icon: "data_object"
            text: qsTr("Variables")
            subtext: qsTr("Discover defaults, overrides, and custom variables")
            onClicked: root.nState.openSubPage(1)
        }

        NavRow {
            last: true
            icon: "keyboard"
            text: qsTr("Keybinds")
            subtext: qsTr("Inspect, create, unlock, and manage Lua keybinds")
            onClicked: root.nState.openSubPage(2)
        }
    }
}
