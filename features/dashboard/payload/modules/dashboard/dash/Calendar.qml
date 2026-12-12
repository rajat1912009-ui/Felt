

pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Caelestia.Config
import Caelestia.I18n
import qs.components
import qs.components.controls
import qs.components.effects
import qs.services
import M3Shapes

CustomMouseArea {
    id: root

    required property ScreenState screenState

    property date currentDate: screenState.dashboardDate
    property date selectedDate: new Date()

    readonly property int currMonth: currentDate.getMonth()
    readonly property int currYear: currentDate.getFullYear()
    readonly property int nonAnimCurrMonth: screenState.dashboardDate.getMonth()
    readonly property int nonAnimCurrYear: screenState.dashboardDate.getFullYear()

    readonly property string selectedDateKey: Qt.formatDate(selectedDate, "yyyy-MM-dd")
    readonly property var selectedEntry: entries.get(selectedDateKey)

    readonly property var monthNames: Array.from(
        { length: 12 },
        (_, index) => Qt.locale().monthName(index)
    )

    readonly property int animDirection: screenState.dashboardDate > currentDate ? -1 : 1

    property real animTranslate
    property real animOpacity: 1

    property Item hoveredDayItem: null
    property Item lastHoveredDayItem: null
    property var lastHoveredModel: lastHoveredDayItem ? lastHoveredDayItem.model : null
    property var lastHoveredHoliday: lastHoveredDayItem ? lastHoveredDayItem.holiday : null

    property string activePanel: ""
    property int pickerYear: new Date().getFullYear()

    function setDisplayedDate(year: int, month: int): void {
        if (year < 100 || year > 9999)
            return;

        screenState.dashboardDate = new Date(year, month, 1);
    }

    function onWheel(event: WheelEvent): void {
        if (activePanel !== "")
            return;

        if (event.angleDelta.y > 0)
            setDisplayedDate(nonAnimCurrYear, nonAnimCurrMonth - 1);
        else if (event.angleDelta.y < 0)
            setDisplayedDate(nonAnimCurrYear, nonAnimCurrMonth + 1);
    }

    function openDate(date: date): void {
        selectedDate = new Date(
            date.getFullYear(),
            date.getMonth(),
            date.getDate()
        );

        reminderField.text = entries.get(Qt.formatDate(selectedDate, "yyyy-MM-dd"))?.message ?? "";
        activePanel = "entry";
        reminderFocusTimer.restart();
    }

    function saveSelectedDate(): void {
        if (!entries.saveEntry(selectedDateKey, reminderField.text)) {
            console.warn("Calendar entry was not saved:", entries.errorMessage);
            return;
        }

        activePanel = "";
    }

    function removeSelectedDate(): void {
        if (!entries.removeEntry(selectedDateKey)) {
            console.warn("Calendar entry was not removed:", entries.errorMessage);
            return;
        }

        activePanel = "";
    }

    function openMonthPicker(): void {
        pickerYear = nonAnimCurrYear;
        activePanel = activePanel === "picker" ? "" : "picker";
    }

    anchors.left: parent.left
    anchors.right: parent.right
    implicitHeight: inner.implicitHeight + inner.anchors.margins * 2

    acceptedButtons: Qt.MiddleButton
    onClicked: root.screenState.dashboardDate = new Date()

    CalendarEntries {
        id: entries
    }

    PastafarianCalendar {
        id: pastafarian
    }

    Timer {
        id: reminderFocusTimer

        interval: 50
        repeat: false

        onTriggered: {
            if (entryPanel.visible)
                reminderField.forceActiveFocus();
        }
    }

    Anim {
        id: trOutAnim

        running: false
        target: root
        property: "animTranslate"
        to: root.Tokens.padding.extraLarge * root.animDirection
        type: Anim.FastSpatial
    }

    Behavior on currentDate {
        SequentialAnimation {
            ParallelAnimation {
                ScriptAction {
                    script: Qt.callLater(() => trOutAnim.start())
                }

                Anim {
                    target: root
                    property: "animOpacity"
                    to: 0
                    type: Anim.FastEffects
                }
            }

            ScriptAction {
                script: {
                    trOutAnim.complete();
                    root.animTranslate = root.Tokens.padding.extraLarge * -root.animDirection;
                }
            }

            PropertyAction {}

            ParallelAnimation {
                Anim {
                    target: root
                    property: "animTranslate"
                    to: 0
                    type: Anim.DefaultSpatial
                }

                Anim {
                    target: root
                    property: "animOpacity"
                    to: 1
                    type: Anim.DefaultEffects
                }
            }
        }
    }

    ColumnLayout {
        id: inner

        anchors.fill: parent
        anchors.margins: Tokens.padding.large
        spacing: Tokens.spacing.extraSmall

        RowLayout {
            id: monthNavigationRow

            Layout.fillWidth: true
            spacing: Tokens.spacing.extraSmall

            IconButton {
                isRound: true
                icon: "chevron_left"
                type: IconButton.Text
                font: Tokens.font.icon.builders.small.weight(Font.Bold).build()
                padding: Tokens.padding.small

                onClicked: root.setDisplayedDate(
                    root.nonAnimCurrYear,
                    root.nonAnimCurrMonth - 1
                )
            }

            Item {
                Layout.fillWidth: true
                Layout.fillHeight: true

                implicitWidth: monthYearDisplay.implicitWidth + Tokens.padding.large * 2
                implicitHeight: monthYearDisplay.implicitHeight + Tokens.padding.extraSmall * 2

                StateLayer {
                    color: Colours.palette.m3primary
                    radius: pressed ? Tokens.rounding.small : height / 2

                    onClicked: root.openMonthPicker()

                    Behavior on radius {
                        Anim {
                            type: Anim.DefaultEffects
                        }
                    }
                }

                StyledText {
                    id: monthYearDisplay

                    opacity: root.animOpacity

                    transform: Translate {
                        x: root.animTranslate
                    }

                    anchors.centerIn: parent
                    text: grid.title
                    color: Colours.palette.m3primary
                    font: Tokens.font.title.builders.small.capitalisation(Font.Capitalize).build()
                }
            }

            IconButton {
                isRound: true
                icon: "chevron_right"
                type: IconButton.Text
                font: Tokens.font.icon.builders.small.weight(Font.Bold).build()
                padding: Tokens.padding.small

                onClicked: root.setDisplayedDate(
                    root.nonAnimCurrYear,
                    root.nonAnimCurrMonth + 1
                )
            }
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: Tokens.spacing.extraSmall

            Item {
                Layout.fillWidth: true
            }

            TextButton {
                text: Tr.tr("Today")
                onClicked: root.screenState.dashboardDate = new Date()
            }
        }

        DayOfWeekRow {
            id: daysRow

            Layout.fillWidth: true
            locale: grid.locale

            delegate: StyledText {
                required property var model

                horizontalAlignment: Text.AlignHCenter
                text: model.shortName
                font: Tokens.font.body.builders.small.weight(Font.Medium).build()
                color: (model.day === 0 || model.day === 6)
                    ? Colours.palette.m3tertiary
                    : Colours.palette.m3onSurface
            }
        }

        Item {
            Layout.fillWidth: true
            implicitHeight: grid.implicitHeight

            opacity: root.animOpacity

            transform: Translate {
                x: root.animTranslate
            }

            MonthGrid {
                id: grid

                month: root.currMonth
                year: root.currYear

                anchors.fill: parent
                spacing: 3
                locale: Tr.locale

                delegate: Item {
                    id: dayItem

                    required property var model

                    readonly property string dateKey: Qt.formatDate(
                        model.date,
                        "yyyy-MM-dd"
                    )

                    readonly property var entry: entries.get(dateKey)
                    readonly property var holiday: pastafarian.holidayFor(model.date)

                    readonly property bool hasEntry: entry !== null
                    readonly property bool hasHoliday: !!holiday

                    implicitWidth: implicitHeight
                    implicitHeight: 40

                    z: hover.hovered ? 100 : 0

                    StateLayer {
                        anchors.fill: parent
                        radius: height / 2
                        color: dayItem.hasEntry
                            ? Qt.alpha(Colours.palette.m3primary, 0.12)
                            : "transparent"

                        onClicked: root.openDate(dayItem.model.date)
                    }

                    StyledText {
                        id: dayNumber

                        anchors.centerIn: parent

                        horizontalAlignment: Text.AlignHCenter
                        text: grid.locale.toString(dayItem.model.day)

                        color: {
                            const dayOfWeek = dayItem.model.date.getDay();

                            if (dayOfWeek === 0 || dayOfWeek === 6)
                                return Colours.palette.m3tertiary;

                            return Colours.palette.m3onSurfaceVariant;
                        }

                        opacity: dayItem.model.today
                            || dayItem.model.month === grid.month
                            || hover.hovered
                            ? 1
                            : 0.4

                        font: Tokens.font.body.small
                    }

                    Row {
                        anchors.top: dayNumber.bottom
                        anchors.topMargin: -2
                        anchors.horizontalCenter: parent.horizontalCenter
                        spacing: 3

                        Rectangle {
                            width: 4
                            height: 4
                            radius: 2
                            color: Colours.palette.m3primary
                            visible: dayItem.hasHoliday
                        }

                        Rectangle {
                            width: 4
                            height: 4
                            radius: 2
                            color: Colours.palette.m3tertiary
                            visible: dayItem.hasEntry
                        }
                    }

                    HoverHandler {
                        id: hover

                        enabled: dayItem.hasHoliday

                        onHoveredChanged: {
                            if (hovered) {
                                root.lastHoveredDayItem = dayItem;
                                root.hoveredDayItem = dayItem;
                            } else if (root.hoveredDayItem === dayItem) {
                                root.hoveredDayItem = null;
                            }
                        }
                    }
                }
            }

            MaterialShape {
                id: todayIndicator

                readonly property Item todayItem: grid.contentItem.children.find(
                    child => child.model?.today
                ) ?? null

                property Item today

                onTodayItemChanged: {
                    if (todayItem)
                        today = todayItem;
                }

                x: today
                    ? today.x + (today.width - implicitWidth) / 2
                    : 0

                y: today
                    ? today.y - Tokens.padding.extraSmall - 1
                    : 0

                implicitSize: today
                    ? Math.max(today.implicitWidth, today.implicitHeight)
                        + Tokens.padding.extraSmall * 2
                    : 0

                shape: MaterialShape.Sunny
                clip: true
                color: Colours.palette.m3primary
                opacity: todayItem ? 1 : 0

                Colouriser {
                    x: -todayIndicator.x
                    y: -todayIndicator.y

                    implicitWidth: grid.width
                    implicitHeight: grid.height

                    source: grid
                    sourceColor: Colours.palette.m3onSurface
                    colorizationColor: Colours.palette.m3onPrimary
                }
            }
        }
    }

    Item {
        id: holidayTooltip

        readonly property bool active: !!root.hoveredDayItem && !!root.lastHoveredHoliday

        readonly property real targetCenterX: root.lastHoveredDayItem
            ? root.lastHoveredDayItem.mapToItem(root, 0, 0).x
                + root.lastHoveredDayItem.width / 2
            : 0

        readonly property real targetTopY: root.lastHoveredDayItem
            ? root.lastHoveredDayItem.mapToItem(root, 0, 0).y
            : 0

        visible: opacity > 0
        opacity: active ? 1 : 0
        z: 400

        width: Math.min(
            root.width - Tokens.padding.large * 2,
            Math.max(140, holidayText.implicitWidth + Tokens.padding.large * 2)
        )

        height: holidayText.implicitHeight + Tokens.padding.medium * 2

        x: Math.max(
            Tokens.padding.small,
            Math.min(
                root.width - width - Tokens.padding.small,
                targetCenterX - width / 2
            )
        )

        y: Math.max(
            0,
            targetTopY - height - Tokens.padding.small
        )

        scale: active ? 1 : 0.9
        transformOrigin: Item.Bottom

        Behavior on opacity {
            NumberAnimation {
                duration: 150
                easing.type: Easing.OutQuad
            }
        }

        Behavior on scale {
            NumberAnimation {
                duration: 200
                easing.type: Easing.OutBack
            }
        }

        StyledRect {
            anchors.fill: parent
            color: Colours.palette.m3surfaceContainerHighest
            radius: Tokens.rounding.large
        }

        StyledText {
            id: holidayText

            anchors.fill: parent
            anchors.margins: Tokens.padding.medium

            text: root.lastHoveredHoliday
                ? root.lastHoveredHoliday.subject
                : ""

            color: Colours.palette.m3onSurface
            font: Tokens.font.body.builders.medium.weight(Font.Medium).build()
            wrapMode: Text.WordWrap
            horizontalAlignment: Text.AlignHCenter
        }
    }

    MouseArea {
        anchors.fill: parent
        visible: root.activePanel !== ""
        enabled: visible
        z: 800

        acceptedButtons: Qt.LeftButton
        onClicked: root.activePanel = ""
    }

    Item {
        id: pickerPanel

        visible: root.activePanel === "picker"
        z: 801

        width: Math.min(
            root.width - Tokens.padding.large * 2,
            340
        )

        height: pickerContent.implicitHeight + Tokens.padding.large * 2

        x: (root.width - width) / 2
        y: Math.max(
            0,
            Math.min(
                root.height - height,
                monthNavigationRow.y + monthNavigationRow.height
            )
        )

        StyledRect {
            anchors.fill: parent
            color: Colours.palette.m3surfaceContainer
            radius: Tokens.rounding.large
        }

        ColumnLayout {
            id: pickerContent

            anchors.fill: parent
            anchors.margins: Tokens.padding.medium
            spacing: Tokens.spacing.small

            RowLayout {
                Layout.fillWidth: true
                spacing: Tokens.spacing.extraSmall

                TextButton {
                    text: "−10"
                    onClicked: root.pickerYear = Math.max(100, root.pickerYear - 10)
                }

                IconButton {
                    isRound: true
                    icon: "chevron_left"
                    type: IconButton.Text
                    onClicked: root.pickerYear = Math.max(100, root.pickerYear - 1)
                }

                StyledText {
                    Layout.fillWidth: true

                    text: String(root.pickerYear)
                    color: Colours.palette.m3primary
                    font: Tokens.font.title.builders.medium.build()
                    horizontalAlignment: Text.AlignHCenter
                }

                IconButton {
                    isRound: true
                    icon: "chevron_right"
                    type: IconButton.Text
                    onClicked: root.pickerYear = Math.min(9999, root.pickerYear + 1)
                }

                TextButton {
                    text: "+10"
                    onClicked: root.pickerYear = Math.min(9999, root.pickerYear + 10)
                }
            }

            GridLayout {
                Layout.fillWidth: true
                columns: 3
                rowSpacing: Tokens.spacing.extraSmall
                columnSpacing: Tokens.spacing.extraSmall

                Repeater {
                    model: 12

                    TextButton {
                        required property int index

                        Layout.fillWidth: true
                        text: root.monthNames[index]

                        onClicked: {
                            root.setDisplayedDate(root.pickerYear, index);
                            root.activePanel = "";
                        }
                    }
                }
            }

            RowLayout {
                Layout.fillWidth: true

                Item {
                    Layout.fillWidth: true
                }

                TextButton {
                    text: Tr.tr("Cancel")
                    onClicked: root.activePanel = ""
                }
            }
        }
    }

    FocusScope {
        id: entryPanel

        visible: root.activePanel === "entry"
        focus: visible
        z: 801

        width: Math.min(
            root.width - Tokens.padding.large * 2,
            320
        )

        height: entryContent.implicitHeight + Tokens.padding.large * 2

        x: (root.width - width) / 2
        y: Math.max(
            0,
            Math.min(
                root.height - height,
                (root.height - height) / 2
            )
        )

        StyledRect {
            anchors.fill: parent
            color: Colours.palette.m3surfaceContainer
            radius: Tokens.rounding.large
        }

        ColumnLayout {
            id: entryContent

            anchors.fill: parent
            anchors.margins: Tokens.padding.medium
            spacing: Tokens.spacing.small

            StyledText {
                Layout.fillWidth: true

                text: Qt.formatDate(
                    root.selectedDate,
                    "dddd, d MMMM yyyy"
                )

                color: Colours.palette.m3primary
                font: Tokens.font.title.builders.small.build()
                wrapMode: Text.WordWrap
            }

            StyledText {
                Layout.fillWidth: true

                readonly property int remainingDays: entries.daysUntil(
                    root.selectedDateKey
                )

                text: remainingDays === 0
                    ? Tr.tr("Today")
                    : remainingDays > 0
                        ? Tr.tr("%1 days away").arg(remainingDays)
                        : Tr.tr("%1 days ago").arg(Math.abs(remainingDays))

                color: Colours.palette.m3onSurfaceVariant
                font: Tokens.font.body.small
            }

            StyledTextField {
                id: reminderField

                Layout.fillWidth: true

                focus: entryPanel.visible
                placeholderText: Tr.tr("Reminder message (optional)")
                supportingText: Tr.tr("Leave empty to mark this date")

                onVisibleChanged: {
                    if (visible)
                        reminderFocusTimer.restart();
                }

                onAccepted: root.saveSelectedDate()
            }

            StyledText {
                Layout.fillWidth: true

                text: Tr.tr("Notification scheduling will be added later.")
                color: Colours.palette.m3onSurfaceVariant
                font: Tokens.font.body.small
                wrapMode: Text.WordWrap
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: Tokens.spacing.small

                TextButton {
                    visible: !!root.selectedEntry
                    text: Tr.tr("Remove")
                    onClicked: root.removeSelectedDate()
                }

                Item {
                    Layout.fillWidth: true
                }

                TextButton {
                    text: Tr.tr("Cancel")
                    onClicked: root.activePanel = ""
                }

                TextButton {
                    text: Tr.tr("Save")
                    onClicked: root.saveSelectedDate()
                }
            }
        }
    }
}
