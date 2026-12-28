import QtQuick.Layouts
import Caelestia.Config
import qs.modules.nexus.common
// @uriel:background-imports

PageBase {
    id: root

    title: qsTr("Background elements")

    function rowIndex(item) {
        for (let i = 0; i < rows.children.length; i++) {
            if (rows.children[i] === item)
                return i;
        }
        return 0;
    }

    ColumnLayout {
        id: rows

        anchors.horizontalCenter: parent.horizontalCenter
        anchors.top: parent.top
        width: root.cappedWidth
        spacing: Tokens.spacing.extraSmall / 2

        // @uriel:background-rows
    }
}
