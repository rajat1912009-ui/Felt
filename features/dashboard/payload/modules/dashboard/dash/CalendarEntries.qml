

pragma ComponentBehavior: Bound

import QtQuick
import Quickshell.Io
import qs.utils

QtObject {
    id: root

    property var entries: ({})
    property bool loaded: false
    property bool writable: false
    property string errorMessage: ""

    function isValidDateKey(dateKey: string): bool {
        if (!/^\d{4}-\d{2}-\d{2}$/.test(dateKey))
            return false;

        const parts = dateKey.split("-").map(Number);
        const parsedDate = new Date(parts[0], parts[1] - 1, parts[2]);

        return parsedDate.getFullYear() === parts[0]
            && parsedDate.getMonth() === parts[1] - 1
            && parsedDate.getDate() === parts[2];
    }

    function get(dateKey: string): var {
        return entries[dateKey] ?? null;
    }

    function saveEntry(dateKey: string, message: string): bool {
        if (!loaded || !writable || !isValidDateKey(dateKey))
            return false;

        const nextEntries = Object.assign({}, entries);

        // An empty message still represents a manually marked date.
        nextEntries[dateKey] = {
            marked: true,
            message: String(message).trim()
        };

        entries = nextEntries;
        saveTimer.restart();
        return true;
    }

    function removeEntry(dateKey: string): bool {
        if (!loaded || !writable || !isValidDateKey(dateKey))
            return false;

        if (!Object.prototype.hasOwnProperty.call(entries, dateKey))
            return true;

        const nextEntries = Object.assign({}, entries);
        delete nextEntries[dateKey];

        entries = nextEntries;
        saveTimer.restart();
        return true;
    }

    function daysUntil(dateKey: string): int {
        if (!isValidDateKey(dateKey))
            return 0;

        const parts = dateKey.split("-").map(Number);
        const target = Date.UTC(parts[0], parts[1] - 1, parts[2]);

        const today = new Date();
        const todayUtc = Date.UTC(
            today.getFullYear(),
            today.getMonth(),
            today.getDate()
        );

        return Math.round((target - todayUtc) / 86400000);
    }

    property Timer saveTimer: Timer {
        interval: 150
        repeat: false

        onTriggered: {
            if (!root.loaded || !root.writable)
                return;

            storage.setText(JSON.stringify(root.entries, null, 2));
        }
    }

    property FileView storage: FileView {
        path: `${Paths.state}/calendar-entries.json`
        atomicWrites: true
        printErrors: false

        onLoaded: {
            try {
                const parsed = text();

                const entriesObject = JSON.parse(parsed);

                if (!entriesObject || typeof entriesObject !== "object" || Array.isArray(entriesObject))
                    throw new Error("Calendar entries must be a JSON object");

                root.entries = entriesObject;
                root.writable = true;
                root.errorMessage = "";
            } catch (error) {
                // Preserve malformed user data instead of replacing it.
                root.writable = false;
                root.errorMessage = String(error);
                console.error("Unable to load calendar entries:", error);
            }

            root.loaded = true;
        }

        onLoadFailed: error => {
            root.loaded = true;

            if (error === FileViewError.FileNotFound) {
                root.entries = ({});
                root.writable = true;
                root.errorMessage = "";
                return;
            }

            root.writable = false;
            root.errorMessage = String(error);
            console.warn("Unable to access calendar entries:", error);
        }

        onSaveFailed: error => {
            root.errorMessage = String(error);
            console.error("Unable to save calendar entries:", error);
        }

        onSaved: {
            root.errorMessage = "";
        }
    }
}
