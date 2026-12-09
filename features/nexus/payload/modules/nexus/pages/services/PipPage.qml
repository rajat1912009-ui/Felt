import QtQuick
import QtQuick.Layouts
import qs.components.controls
import qs.modules.nexus.common
import qs.services
import Caelestia.Config 
import qs.modules.nexus.pip 

PageBase {
    id: root
    title: qsTr("Picture in Picture")
    isSubPage: true

    readonly property list<MenuItem> positionItems: [
        MenuItem { text: qsTr("Top left") },
        MenuItem { text: qsTr("Top center") },
        MenuItem { text: qsTr("Top right") },
        MenuItem { text: qsTr("Middle left") },
        MenuItem { text: qsTr("Middle center") },
        MenuItem { text: qsTr("Middle right") },
        MenuItem { text: qsTr("Bottom left") },
        MenuItem { text: qsTr("Bottom center") },
        MenuItem { text: qsTr("Bottom right") }
    ]

    function positionIndex(): int {
        const value = NexusConfig.pipPosition.toLowerCase();
        const vertical = value.includes("top") ? 0 : (value.includes("middle") ? 1 : 2);
        const horizontal = value.includes("left") ? 0 : (value.includes("center") ? 1 : 2);
        return vertical * 3 + horizontal;
    }

    ColumnLayout {
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.top: parent.top
        width: root.cappedWidth
        spacing: Tokens.spacing.extraSmall / 2

        SectionHeader { first: true; text: qsTr("Behavior") }

        SelectRow {
            first: true
            label: qsTr("Position")
            subtext: qsTr("Default screen corner for detected PiP windows")
            menuItems: root.positionItems
            active: root.positionItems[root.positionIndex()]
            onSelected: selected => {
                NexusConfig.pipPosition = selected.text.toLowerCase();
                NexusConfig.save();
            }
        }

        ToggleRow {
            text: qsTr("Follow active monitor")
            subtext: qsTr("Move PiP windows to the currently focused monitor")
            checked: NexusConfig.pipFollowFocus
            onToggled: checked => {
                NexusConfig.pipFollowFocus = checked;
                NexusConfig.save();
            }
        }

        ToggleRow {
            last: true
            text: qsTr("Pause automatic positioning")
            subtext: qsTr("Temporarily stop automatic PiP placement")
            checked: NexusConfig.pipPaused
            onToggled: checked => {
                NexusConfig.pipPaused = checked;
                NexusConfig.save();
            }
        }
    }
}
