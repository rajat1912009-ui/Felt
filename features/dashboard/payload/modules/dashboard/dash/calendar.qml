

pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import M3Shapes
import Caelestia.Config
import Caelestia.I18n
import qs.components
import qs.components.controls
import qs.components.effects
import qs.services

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
        (_, index) => Qt.locale().monthName(index + 1)
    )

    readonly property int animDirection: screenState.dashboardDate > currentDate ? -1 : 1

    property real animTranslate
    property real animOpacity: 1

    function setDisplayedDate(year: int, month: int): void {
        if (year < 100 || year > 9999)
            return;

        screenState.dashboardDate = new Date(year, month, 1);
    }

    function onWheel(event: WheelEvent): void {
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

        reminderField.text = entries.get(selectedDateKey)?.message ?? "";
        entryPopup.open();
    }

    function saveSelectedDate(): void {
        if (!entries.saveEntry(selectedDateKey, reminderField.text)) {
            console.warn("Calendar entry was not saved:", entries.errorMessage);
            return;
        }

        entryPopup.close();
    }

    function removeSelectedDate(): void {
        if (!entries.removeEntry(selectedDateKey)) {
            console.warn("Calendar entry was not removed:", entries.errorMessage);
            return;
        }

        entryPopup.close();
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

            ComboBox {
                id: monthSelector

                Layout.fillWidth: true
                model: root.monthNames
                currentIndex: root.nonAnimCurrMonth

                onActivated: index => root.setDisplayedDate(
                    root.nonAnimCurrYear,
                    index
                )
            }

            SpinBox {
                id: yearSelector

                Layout.preferredWidth: 100
                from: 100
                to: 9999
                editable: true
                value: root.nonAnimCurrYear

                textFromValue: function(value, locale) {
                    return String(value);
                }

                valueFromText: function(text, locale) {
                    return Number.parseInt(text, 10);
                }

                onValueModified: root.setDisplayedDate(
                    value,
                    root.nonAnimCurrMonth
                )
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

                    implicitWidth: implicitHeight
                    implicitHeight: 40

                    StateLayer {
                        anchors.fill: parent
                        radius: height / 2
                        color: dayItem.hasEntry
                            ? Qt.alpha(Colours.palette.m3primary, 0.12)
                            : "transparent"

                        onClicked: root.openDate(dayItem.model.date)
                    }

                    Column {
                        anchors.fill: parent
                        spacing: 0

                        StyledText {
                            width: parent.width
                            height: 10

                            text: dayItem.holiday?.subject ?? ""
                            visible: !!dayItem.holiday

                            horizontalAlignment: Text.AlignHCenter
                            elide: Text.ElideRight
                            maximumLineCount: 1
                            font: Tokens.font.body.small
                            opacity: 0.75
                            scale: 0.7
                        }

                        StyledText {
                            width: parent.width
                            height: 19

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
                                ? 1
                                : 0.4

                            font: Tokens.font.body.small
                        }

                        Rectangle {
                            anchors.horizontalCenter: parent.horizontalCenter

                            width: 4
                            height: 4
                            radius: 2

                            color: Colours.palette.m3primary
                            visible: dayItem.hasEntry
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

    Popup {
        id: entryPopup

        anchors.centerIn: Overlay.overlay

        width: 270
        padding: Tokens.padding.medium

        modal: false
        focus: true

        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside

        background: StyledRect {
            color: Colours.palette.m3surfaceContainer
            radius: Tokens.rounding.large
        }

        contentItem: ColumnLayout {
            spacing: Tokens.spacing.small

            StyledText {
                Layout.fillWidth: true

                text: Qt.formatDate(
                    root.selectedDate,
                    "dddd, d MMMM yyyy"
                )

                color: Colours.palette.m3primary
                font: Tokens.font.title.builders.small.build()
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

                placeholderText: Tr.tr("Reminder message (optional)")
                supportingText: Tr.tr("Leave empty to mark this date")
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
                    onClicked: entryPopup.close()
                }

                TextButton {
                    text: Tr.tr("Save")
                    onClicked: root.saveSelectedDate()
                }
            }
        }
    }
}
