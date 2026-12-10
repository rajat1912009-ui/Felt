

import QtQuick
import Quickshell.Io
import qs.utils

QtObject {
    id: root

    readonly property string path: `${Paths.config}/cli.json`

    property var document: ({})
    property string rawText: ""
    property string errorMessage: ""
    property string statusText: "Loading configuration..."
    property string savedText: ""

    property bool loaded: false
    property bool exists: false
    property bool dirty: false
    property bool conflict: false
    property bool saving: false
    property string pendingText: ""

    signal documentChanged()

    function parseDocument(source: string): var {
        const parsed = JSON.parse(source);

        if (parsed === null || typeof parsed !== "object" || Array.isArray(parsed))
            throw new Error("The root JSON value must be an object.");

        return parsed;
    }

    function loadDocument(): void {
        errorMessage = "";
        file.reload();
    }

    function acceptLoadedText(source: string): void {
        rawText = source;
        savedText = source;

        try {
            document = parseDocument(source);
            loaded = true;
            exists = true;
            dirty = false;
            conflict = false;
            errorMessage = "";
            statusText = "Configuration loaded.";
            documentChanged();
        } catch (error) {
            loaded = true;
            exists = true;
            dirty = false;
            conflict = false;
            errorMessage = `Invalid JSON: ${error}`;
            statusText = "Configuration could not be parsed.";
        }
    }

    function updateDocument(nextDocument: var): void {
        if (!loaded || saving || conflict)
            return;

        if (nextDocument === null || typeof nextDocument !== "object" || Array.isArray(nextDocument)) {
            errorMessage = "The root JSON value must remain an object.";
            return;
        }

        document = nextDocument;
        dirty = true;
        errorMessage = "";
        statusText = "Unsaved changes.";
        documentChanged();
    }

    function applyRaw(source: string): bool {
        try {
            const parsed = parseDocument(source);
            document = parsed;
            rawText = source;
            dirty = true;
            conflict = false;
            errorMessage = "";
            statusText = "Raw JSON applied. Save to write the file.";
            documentChanged();
            return true;
        } catch (error) {
            errorMessage = `Invalid JSON: ${error}`;
            return false;
        }
    }

    function reloadDiscardingChanges(): void {
        dirty = false;
        conflict = false;
        errorMessage = "";
        loadDocument();
    }

    function save(): void {
        if (!loaded || saving || conflict)
            return;

        if (errorMessage && !dirty)
            return;

        pendingText = JSON.stringify(document, null, 4) + "\n";
        saving = true;
        errorMessage = "";
        statusText = exists ? "Creating backup..." : "Saving configuration...";

        if (exists) {
            backupProcess.command = ["cp", "-p", path, `${path}.bak`];
            backupProcess.running = true;
        } else {
            writePendingText();
        }
    }

    function writePendingText(): void {
        statusText = "Writing configuration...";
        file.setText(pendingText);
    }

    FileView {
        id: file

        path: root.path
        watchChanges: true
        atomicWrites: true
        printErrors: false

        onLoaded: {
            if (root.saving)
                return;

            if (root.dirty) {
                root.conflict = true;
                root.statusText = "The file changed externally. Resolve the conflict before saving.";
                return;
            }

            root.acceptLoadedText(text());
        }

        onLoadFailed: error => {
            if (root.saving)
                return;

            if (error === FileViewError.FileNotFound) {
                root.document = ({});
                root.rawText = "";
                root.savedText = "";
                root.loaded = true;
                root.exists = false;
                root.dirty = false;
                root.conflict = false;
                root.errorMessage = "";
                root.statusText = "No cli.json exists yet. Save to create it.";
                root.documentChanged();
                return;
            }

            root.loaded = true;
            root.errorMessage = `Unable to read cli.json: ${error}`;
            root.statusText = "Configuration loading failed.";
        }

        onFileChanged: {
            if (root.saving)
                return;

            if (root.dirty) {
                root.conflict = true;
                root.statusText = "External modification detected. Your edits have been preserved.";
                return;
            }

            reload();
        }

        onSaved: {
            root.savedText = root.pendingText;
            root.rawText = root.pendingText;
            root.exists = true;
            root.dirty = false;
            root.conflict = false;
            root.saving = false;
            root.errorMessage = "";
            root.statusText = "Configuration saved.";
        }

        onSaveFailed: error => {
            root.saving = false;
            root.errorMessage = `Unable to save cli.json: ${error}`;
            root.statusText = "Save failed.";
        }
    }

    Process {
        id: backupProcess

        onExited: code => {
            if (code !== 0) {
                root.saving = false;
                root.errorMessage = "Backup failed. The original configuration was not modified.";
                root.statusText = "Save cancelled.";
                return;
            }

            root.writePendingText();
        }
    }

    Component.onCompleted: loadDocument()
}
