pragma Singleton
import Caelestia
import QtQuick
import Quickshell
import Quickshell.Io
import qs.utils

// Plugin-owned settings avoid extending Caelestia's C++ Config schema.
Singleton {
    id: root

    property alias pipPosition: adapter.pipPosition
    property alias pipFollowFocus: adapter.pipFollowFocus
    property alias pipPaused: adapter.pipPaused

    FileView {
        id: settingsFile
        path: `${Paths.config}/felt-nexus.json`
        printErrors: false
        watchChanges: true
        onFileChanged: reload()

        JsonAdapter {
            id: adapter
            property string pipPosition: "bottom right"
            property bool pipFollowFocus: false
            property bool pipPaused: false
        }
    }

    function save(): void {
        settingsFile.writeAdapter();
    }

    Component.onCompleted: CUtils.mkdirp(Paths.config)
}
