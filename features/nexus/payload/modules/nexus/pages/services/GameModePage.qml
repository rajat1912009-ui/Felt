import QtQuick
import QtQuick.Layouts
import qs.components.controls
import qs.modules.nexus.common
import Caelestia.Config

PageBase {
    id: root
    title: qsTr("Game mode")
    isSubPage: true

    function setOption(key: string, value: int): void {
        const options = Object.assign({}, root.targetConfig.utilities.gameMode.options);
        options[key] = value;
        root.targetConfig.utilities.gameMode.options = options;
        root.targetConfig.save();
    }

    ColumnLayout {
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.top: parent.top
        width: root.cappedWidth
        spacing: Tokens.spacing.extraSmall / 2

        SectionHeader { first: true; text: qsTr("Hyprland overrides") }

        ToggleRow {
            first: true
            text: qsTr("Disable animations")
            subtext: qsTr("Apply the Game Mode animation override")
            checked: root.targetConfig.utilities.gameMode.options["animations:enabled"] === 0
            onToggled: checked => root.setOption("animations:enabled", checked ? 0 : 1)
        }
        ToggleRow {
            text: qsTr("Disable shadows")
            checked: root.targetConfig.utilities.gameMode.options["decoration:shadow:enabled"] === 0
            onToggled: checked => root.setOption("decoration:shadow:enabled", checked ? 0 : 1)
        }
        ToggleRow {
            text: qsTr("Disable blur")
            checked: root.targetConfig.utilities.gameMode.options["decoration:blur:enabled"] === 0
            onToggled: checked => root.setOption("decoration:blur:enabled", checked ? 0 : 1)
        }
        ToggleRow {
            text: qsTr("Remove gaps")
            checked: root.targetConfig.utilities.gameMode.options["general:gaps_in"] === 0 && root.targetConfig.utilities.gameMode.options["general:gaps_out"] === 0
            onToggled: checked => {
                root.setOption("general:gaps_in", checked ? 0 : 5);
                root.setOption("general:gaps_out", checked ? 0 : 10);
            }
        }
        ToggleRow {
            text: qsTr("Remove rounding")
            checked: root.targetConfig.utilities.gameMode.options["decoration:rounding"] === 0
            onToggled: checked => root.setOption("decoration:rounding", checked ? 0 : 10)
        }
        ToggleRow {
            last: true
            text: qsTr("Allow tearing")
            checked: root.targetConfig.utilities.gameMode.options["general:allow_tearing"] === 1
            onToggled: checked => root.setOption("general:allow_tearing", checked ? 1 : 0)
        }
    }
}
