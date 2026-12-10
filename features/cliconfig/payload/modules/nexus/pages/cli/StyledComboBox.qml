
pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Caelestia.Config
import qs.components
import qs.services

ComboBox {
    id: root

    implicitHeight: 40
    font: Tokens.font.body.small

    contentItem: StyledText {
        leftPadding: Tokens.padding.medium
        rightPadding: indicator.width + Tokens.spacing.small

        text: root.displayText
        color: Colours.palette.m3onSurface
        font: Tokens.font.body.small
        verticalAlignment: Text.AlignVCenter
        elide: Text.ElideRight
    }

    indicator: MaterialIcon {
        x: root.width - width - Tokens.padding.medium
        anchors.verticalCenter: parent.verticalCenter

        text: "arrow_drop_down"
        color: Colours.palette.m3onSurfaceVariant
        fontStyle: Tokens.font.icon.small
    }

    background: StyledRect {
        radius: Tokens.rounding.small
        color: Colours.palette.m3surfaceContainerHigh
        border.width: root.activeFocus ? 2 : 1
        border.color: root.activeFocus
            ? Colours.palette.m3primary
            : Colours.palette.m3outlineVariant
    }

    delegate: ItemDelegate {
        required property var modelData
        required property int index

        width: root.width
        implicitHeight: 40
        highlighted: root.highlightedIndex === index

        contentItem: StyledText {
            text: typeof modelData === "string"
                ? modelData
                : String(modelData)
            color: parent.highlighted
                ? Colours.palette.m3onSecondaryContainer
                : Colours.palette.m3onSurface
            font: Tokens.font.body.small
            verticalAlignment: Text.AlignVCenter
            leftPadding: Tokens.padding.medium
        }

        background: StyledRect {
            radius: Tokens.rounding.small
            color: parent.highlighted
                ? Colours.palette.m3secondaryContainer
                : "transparent"
        }
    }

    popup: Popup {
        y: root.height + Tokens.spacing.extraSmall
        width: root.width
        padding: Tokens.padding.extraSmall

        implicitHeight: Math.min(
            contentItem.implicitHeight + padding * 2,
            240
        )

        contentItem: ListView {
            clip: true
            implicitHeight: contentHeight
            model: root.delegateModel
            currentIndex: root.highlightedIndex
        }

        background: StyledRect {
            radius: Tokens.rounding.medium
            color: Colours.palette.m3surfaceContainer
            border.width: 1
            border.color: Colours.palette.m3outlineVariant
        }
    }
}

