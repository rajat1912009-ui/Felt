import QtQuick
import QtQuick.Layouts
import qs.components.controls
import qs.modules.background
import qs.modules.nexus.common

PageBase {
    id: root
    title: qsTr("Desktop lyrics")
    isSubPage: true

    ColumnLayout {
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.top: parent.top
        width: root.cappedWidth
        spacing: Tokens.spacing.extraSmall / 2

        SectionHeader { first: true; text: qsTr("General") }

        ToggleRow {
            first: true
            Layout.fillWidth: true
            text: qsTr("Enable desktop lyrics")
            checked: DesktopLyricsConfig.enabled
            onToggled: DesktopLyricsConfig.enabled = checked
        }
        ToggleRow {
            Layout.topMargin: Tokens.spacing.extraSmall / 2 - parent.spacing
            Layout.fillWidth: true
            text: qsTr("Auto-hide for fullscreen windows")
            checked: DesktopLyricsConfig.autoHideFullscreen
            onToggled: DesktopLyricsConfig.autoHideFullscreen = checked
            enabled: DesktopLyricsConfig.enabled
        }
        ToggleRow {
            Layout.topMargin: Tokens.spacing.extraSmall / 2 - parent.spacing
            last: true
            Layout.fillWidth: true
            text: qsTr("Auto-hide for tiled windows")
            checked: DesktopLyricsConfig.autoHideTiled
            onToggled: DesktopLyricsConfig.autoHideTiled = checked
            enabled: DesktopLyricsConfig.enabled
        }

        SectionHeader { text: qsTr("Appearance") }
        SliderRow {
            first: true
            Layout.fillWidth: true
            label: qsTr("Scale")
            value: (DesktopLyricsConfig.scale - 0.5) / 2.5
            valueLabel: (0.5 + value * 2.5).toFixed(1) + "x"
            onMoved: v => DesktopLyricsConfig.scale = 0.5 + v * 2.5
            enabled: DesktopLyricsConfig.enabled
        }
        ToggleRow {
            Layout.topMargin: Tokens.spacing.extraSmall / 2 - parent.spacing
            last: true
            Layout.fillWidth: true
            text: qsTr("Invert colors")
            checked: DesktopLyricsConfig.invertColors
            onToggled: DesktopLyricsConfig.invertColors = checked
            enabled: DesktopLyricsConfig.enabled
        }

        SectionHeader { text: qsTr("Background") }
        ToggleRow {
            first: true
            Layout.fillWidth: true
            text: qsTr("Enable background")
            checked: DesktopLyricsConfig.backgroundEnabled
            onToggled: DesktopLyricsConfig.backgroundEnabled = checked
            enabled: DesktopLyricsConfig.enabled
        }
        SliderRow {
            Layout.topMargin: Tokens.spacing.extraSmall / 2 - parent.spacing
            Layout.fillWidth: true
            label: qsTr("Opacity")
            value: DesktopLyricsConfig.backgroundOpacity
            valueLabel: Math.round(value * 100) + "%"
            onMoved: v => DesktopLyricsConfig.backgroundOpacity = v
            enabled: DesktopLyricsConfig.enabled && DesktopLyricsConfig.backgroundEnabled
        }
        ToggleRow {
            Layout.topMargin: Tokens.spacing.extraSmall / 2 - parent.spacing
            last: true
            Layout.fillWidth: true
            text: qsTr("Blur")
            checked: DesktopLyricsConfig.backgroundBlur
            onToggled: DesktopLyricsConfig.backgroundBlur = checked
            enabled: DesktopLyricsConfig.enabled && DesktopLyricsConfig.backgroundEnabled
        }

        SectionHeader { text: qsTr("Shadow") }
        ToggleRow {
            first: true
            Layout.fillWidth: true
            text: qsTr("Enable shadow")
            checked: DesktopLyricsConfig.shadowEnabled
            onToggled: DesktopLyricsConfig.shadowEnabled = checked
            enabled: DesktopLyricsConfig.enabled
        }
        SliderRow {
            Layout.topMargin: Tokens.spacing.extraSmall / 2 - parent.spacing
            Layout.fillWidth: true
            label: qsTr("Opacity")
            value: DesktopLyricsConfig.shadowOpacity
            valueLabel: Math.round(value * 100) + "%"
            onMoved: v => DesktopLyricsConfig.shadowOpacity = v
            enabled: DesktopLyricsConfig.enabled && DesktopLyricsConfig.shadowEnabled
        }
        SliderRow {
            Layout.topMargin: Tokens.spacing.extraSmall / 2 - parent.spacing
            last: true
            Layout.fillWidth: true
            label: qsTr("Blur strength")
            value: DesktopLyricsConfig.shadowBlur / 2.0
            valueLabel: (value * 2.0).toFixed(1)
            onMoved: v => DesktopLyricsConfig.shadowBlur = v * 2.0
            enabled: DesktopLyricsConfig.enabled && DesktopLyricsConfig.shadowEnabled
        }
    }
}
