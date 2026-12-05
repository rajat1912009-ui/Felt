import QtQuick
import QtQuick.Layouts
import Caelestia.Config
import qs.services
import qs.modules.nexus.common
import qs.modules.shimeji

PageBase {
    id: root

    title: qsTr("Shimeji characters")
    isSubPage: true

    ColumnLayout {
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.top: parent.top
        width: root.cappedWidth
        spacing: Tokens.spacing.extraSmall / 2

        SectionHeader {
            first: true
            text: qsTr("General")
        }

        ToggleRow {
            first: true
            Layout.fillWidth: true
            text: qsTr("Enable Shimeji")
            checked: ShimejiConfig.enabled
            onToggled: {
                ShimejiConfig.enabled = checked;
                ShimejiConfig.save();
            }
        }

        ToggleRow {
            Layout.fillWidth: true
            text: qsTr("Auto-hide")
            subtext: qsTr("Hide pets while a tiled window is open")
            checked: ShimejiConfig.autoHide
            enabled: ShimejiConfig.enabled
            onToggled: {
                ShimejiConfig.autoHide = checked;
                ShimejiConfig.save();
            }
        }

        ToggleRow {
            Layout.fillWidth: true
            text: qsTr("Hide during GameMode")
            checked: ShimejiConfig.hideDuringGameMode
            enabled: ShimejiConfig.enabled
            onToggled: {
                ShimejiConfig.hideDuringGameMode = checked;
                ShimejiConfig.save();
            }
        }

        SliderRow {
            Layout.fillWidth: true
            label: qsTr("Size")
            value: (ShimejiConfig.scale - 0.5) / 1.5
            valueLabel: Math.round(ShimejiConfig.scale * 100) + "%"
            onMoved: v => {
                ShimejiConfig.scale = 0.5 + v * 1.5;
                ShimejiConfig.save();
            }
            enabled: ShimejiConfig.enabled
        }

        StepperRow {
            last: true
            Layout.fillWidth: true
            label: qsTr("Pets per screen")
            from: 1
            to: 9999
            stepSize: 1
            value: ShimejiConfig.count
            onMoved: v => {
                ShimejiConfig.count = v;
                ShimejiConfig.save();
            }
            enabled: ShimejiConfig.enabled
        }

        SectionHeader {
            text: qsTr("Characters")
        }

        Text {
            Layout.fillWidth: true
            text: qsTr("Active pack: %1 (%2)").arg(ShimejiConfig.activeName).arg(ShimejiConfig.character)
            color: Colours.palette.m3onSurfaceVariant
            wrapMode: Text.Wrap
            font: Tokens.font.body.small
        }

        Text {
            Layout.fillWidth: true
            text: qsTr("Add character packs under assets/shimeji/, then add an entry to ~/.config/caelestia/shimeji.json. Packs must use the standard Shimeji frame filenames (shime1.png, shime2.png, etc.).")
            color: Colours.palette.m3onSurfaceVariant
            wrapMode: Text.Wrap
            font: Tokens.font.body.small
        }
    }
}
