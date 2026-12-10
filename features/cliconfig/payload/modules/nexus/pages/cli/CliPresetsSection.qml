pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Layouts
import Caelestia.Config
import Caelestia.I18n
import qs.components.controls
import qs.modules.nexus.common

ColumnLayout {
    id: root

    required property var store

    Layout.fillWidth: true
    spacing: Tokens.spacing.extraSmall / 2

    SectionHeader {
        text: Tr.tr("Quick insert (caelestia-cli)")
    }

    ConnectedRect {
        Layout.fillWidth: true
        first: true
        last: true
        implicitHeight: presetFlow.implicitHeight + Tokens.padding.medium * 2

        Flow {
            id: presetFlow
            anchors.fill: parent
            anchors.margins: Tokens.padding.medium
            spacing: Tokens.spacing.small

            TextButton {
                text: "+ theme"
                type: TextButton.Tonal
                onClicked: root.store.insertPreset("theme")
            }
            TextButton {
                text: "+ record.extraArgs"
                type: TextButton.Tonal
                onClicked: root.store.insertPreset("record")
            }
            TextButton {
                text: "+ wallpaper.postHook"
                type: TextButton.Tonal
                onClicked: root.store.insertPreset("wallpaper")
            }
            TextButton {
                text: "+ toggles"
                type: TextButton.Tonal
                onClicked: root.store.insertPreset("toggles")
            }
        }
    }

    SectionHeader {
        text: Tr.tr("Theme targets")
    }

    Repeater {
        model: root.store.themeFlags

        delegate: ToggleRow {
            required property var modelData
            required property int index

            first: index === 0
            last: index === root.store.themeFlags.length - 1
            text: modelData.label
            subtext: `theme.${modelData.key}`
            checked: root.store.themeFlagValue(modelData.key)
            onToggled: checked => root.store.setThemeFlag(modelData.key, checked)
        }
    }
}
