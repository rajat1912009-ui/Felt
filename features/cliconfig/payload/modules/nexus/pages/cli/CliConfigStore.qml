import QtQuick
import Quickshell.Io
import Caelestia.I18n
import qs.utils

QtObject {
    id: store

    readonly property string configPath: `${Paths.config}/cli.json`
    property var doc: ({})
    property string rawText: ""
    property string pendingText: ""
    property string statusText: Tr.tr("Loading...")
    property string errorText: ""
    property bool loaded: false
    property bool exists: false
    property bool dirty: false
    property bool saving: false

    readonly property var themeFlags: [
        { key: "enableTerm", label: "Terminal" },
        { key: "enableHypr", label: "Hyprland" },
        { key: "enableDiscord", label: "Discord" },
        { key: "enableSpicetify", label: "Spicetify" },
        { key: "enableFuzzel", label: "Fuzzel" },
        { key: "enableBtop", label: "btop" },
        { key: "enableNvtop", label: "nvtop" },
        { key: "enableHtop", label: "htop" },
        { key: "enableGtk", label: "GTK" },
        { key: "enableQt", label: "Qt" },
        { key: "enableCava", label: "Cava" }
    ]

    readonly property FileView _file: FileView {
        path: store.configPath
        watchChanges: true
        atomicWrites: true
        printErrors: false

        onLoaded: {
            if (store.saving || store.dirty)
                return;
            const src = text();
            store.rawText = src;
            try {
                const parsed = JSON.parse(src);
                if (!parsed || typeof parsed !== "object" || Array.isArray(parsed))
                    throw new Error("Root must be a JSON object");
                store.doc = parsed;
                store.errorText = "";
                store.statusText = Tr.tr("Loaded");
            } catch (e) {
                store.errorText = Tr.tr("Invalid JSON: %1").arg(String(e));
                store.statusText = Tr.tr("Parse error — switch to Raw JSON");
            }
            store.exists = true;
            store.loaded = true;
        }

        onLoadFailed: err => {
            if (store.saving)
                return;
            store.loaded = true;
            if (err === FileViewError.FileNotFound) {
                store.doc = ({});
                store.rawText = "{}\n";
                store.exists = false;
                store.errorText = "";
                store.statusText = Tr.tr("No cli.json yet — Save to create it");
            } else {
                store.errorText = Tr.tr("Failed to read cli.json (%1)").arg(err);
                store.statusText = Tr.tr("Read error");
            }
        }

        onFileChanged: {
            if (!store.saving && !store.dirty)
                reload();
        }

        onSaved: {
            store.saving = false;
            store.dirty = false;
            store.exists = true;
            store.rawText = store.pendingText;
            store.errorText = "";
            store.statusText = Tr.tr("Saved");
        }

        onSaveFailed: err => {
            store.saving = false;
            store.errorText = Tr.tr("Save failed (%1)").arg(err);
            store.statusText = Tr.tr("Save failed");
        }
    }

    readonly property Process _backup: Process {
        onExited: code => {
            if (code !== 0) {
                store.saving = false;
                store.errorText = Tr.tr("Backup to cli.json.bak failed; save aborted.");
                store.statusText = Tr.tr("Save aborted");
                return;
            }
            store._file.setText(store.pendingText);
        }
    }

    function cloneDoc(): var {
        return JSON.parse(JSON.stringify(doc || {}));
    }

    function commit(nextDoc: var, msg: string): void {
        doc = nextDoc;
        dirty = true;
        errorText = "";
        statusText = msg || Tr.tr("Unsaved changes");
    }

    function themeFlagValue(key: string): bool {
        if (!doc || !doc.theme || typeof doc.theme !== "object")
            return true;
        return doc.theme[key] !== false;
    }

    function setThemeFlag(key: string, enabled: bool): void {
        const next = cloneDoc();
        if (!next.theme || typeof next.theme !== "object" || Array.isArray(next.theme))
            next.theme = {};
        next.theme[key] = enabled;
        commit(next, "");
    }

    function insertPreset(name: string): void {
        const next = cloneDoc();
        if (name === "theme") {
            if (!next.theme || typeof next.theme !== "object" || Array.isArray(next.theme))
                next.theme = {};
            for (let i = 0; i < themeFlags.length; i++) {
                const k = themeFlags[i].key;
                if (next.theme[k] === undefined)
                    next.theme[k] = true;
            }
        } else if (name === "record") {
            if (!next.record || typeof next.record !== "object" || Array.isArray(next.record))
                next.record = {};
            if (!Array.isArray(next.record.extraArgs))
                next.record.extraArgs = [];
        } else if (name === "wallpaper") {
            if (!next.wallpaper || typeof next.wallpaper !== "object" || Array.isArray(next.wallpaper))
                next.wallpaper = {};
            if (next.wallpaper.postHook === undefined)
                next.wallpaper.postHook = "";
        } else if (name === "toggles") {
            if (!next.toggles || typeof next.toggles !== "object" || Array.isArray(next.toggles))
                next.toggles = {};
        }
        commit(next, Tr.tr("Inserted %1 section").arg(name));
    }

    function applyRawJson(source: string): bool {
        try {
            const parsed = JSON.parse(source);
            if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
                errorText = Tr.tr("Root JSON value must be an object.");
                return false;
            }
            doc = parsed;
            rawText = source;
            dirty = true;
            errorText = "";
            statusText = Tr.tr("Raw JSON applied. Click Save to write.");
            return true;
        } catch (e) {
            errorText = Tr.tr("Invalid JSON: %1").arg(String(e));
            return false;
        }
    }

    function save(): void {
        if (!loaded || saving)
            return;
        pendingText = JSON.stringify(doc, null, 4) + "\n";
        saving = true;
        errorText = "";
        statusText = exists ? Tr.tr("Backing up & saving...") : Tr.tr("Saving...");
        if (exists) {
            _backup.command = ["cp", "-p", configPath, `${configPath}.bak`];
            _backup.running = true;
        } else {
            _file.setText(pendingText);
        }
    }

    function reload(): void {
        dirty = false;
        errorText = "";
        statusText = Tr.tr("Reloading...");
        _file.reload();
    }
}
