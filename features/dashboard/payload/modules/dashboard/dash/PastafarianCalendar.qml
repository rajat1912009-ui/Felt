

pragma ComponentBehavior: Bound

import QtQuick
import Quickshell.Io
import Caelestia
import qs.utils

QtObject {
    id: root

    readonly property string endpoint: "https://pastafariancalendar.com/holidays4.json"

    property var events: []
    property bool loaded: false
    property bool loading: false

    function holidayFor(date: date): var {
        const dateKey = Qt.formatDate(date, "yyyy-MM-dd");
        return events.find(event => event && event.day === dateKey) ?? null;
    }

    function reload(): void {
        if (loading)
            return;

        loading = true;

        Requests.get(root.endpoint, text => {
            root.loading = false;

            try {
                const parsed = JSON.parse(text);

                if (!Array.isArray(parsed))
                    throw new Error("Pastafarian calendar response is not an array");

                root.events = parsed;
                root.loaded = true;
                retryTimer.stop();
                cache.setText(JSON.stringify(parsed));
            } catch (error) {
                console.error("Unable to parse Pastafarian calendar:", error);
                retryTimer.restart();
            }
        }, error => {
            root.loading = false;
            console.warn("Unable to fetch Pastafarian calendar:", error);
            retryTimer.restart();
        });
    }

    property Timer retryTimer: Timer {
        interval: 30000
        repeat: false

        onTriggered: root.reload()
    }

    property FileView cache: FileView {
        path: `${Paths.cache}/pastafarian-calendar.json`
        atomicWrites: true
        printErrors: false

        onLoaded: {
            try {
                const parsed = JSON.parse(text());

                if (!Array.isArray(parsed))
                    throw new Error("Cached Pastafarian calendar is not an array");

                root.events = parsed;
                root.loaded = true;
            } catch (error) {
                console.warn("Unable to parse cached Pastafarian calendar:", error);
            }

            // Refresh cached data even when the cache is already usable.
            root.reload();
        }

        onLoadFailed: {
            root.reload();
        }
    }
}
