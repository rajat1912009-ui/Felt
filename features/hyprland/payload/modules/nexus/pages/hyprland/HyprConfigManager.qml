pragma Singleton

import QtQuick
import Quickshell
import Quickshell.Io
import Caelestia.Models
import qs.utils
import "HyprLua.js" as Lua

Singleton {
    id: root

    // These are the two configuration trees the manager is allowed to inspect.
    // They are user-owned runtime files, never installer payload destinations.
    readonly property string home: Quickshell.env("HOME")
    readonly property string hyprRoot: home + "/.config/hypr"
    readonly property string caelestiaRoot: home + "/.config/caelestia"

    // Caelestia's Lua config convention: defaults live under ~/.config/hypr,
    // user overrides and custom bindings live under ~/.config/caelestia.
    readonly property string variablesPath: caelestiaRoot + "/hypr-vars.lua"
    readonly property string bindsPath: caelestiaRoot + "/hypr-binds.lua"
    readonly property string userPath: caelestiaRoot + "/hypr-user.lua"

    // Public models consumed by the three Nexus subpages.
    property var files: []
    property var variables: []
    property var variableGroups: []
    property var keybinds: []
    property var keybindGroups: []
    property bool loaded: false
    property bool busy: false
    property string lastError: ""
    property string lastMessage: ""
    // Exposed so the raw editor can advance its compare-and-save snapshot only
    // after FileView confirms that its write completed successfully.
    property string lastWrittenPath: ""
    property string lastWrittenContent: ""
    property int skippedFiles: 0
    property int unreadableFiles: 0

    // Scanner state. scanGeneration invalidates asynchronous reads from an older
    // scan if a directory changes while FileViews are still loading.
    property int scanGeneration: 0
    property int pendingReads: 0
    property var scanResults: []
    property var readerObjects: []

    // Writer state. FileView performs atomic writes; the batch layer serialises
    // writes and rolls back already-written files if a later write in the same
    // operation fails (for example, adding a keybind and its require() loader).
    property string writePath: ""
    property var writeBatch: []
    property var completedWrites: []
    property var rollbackBatch: []
    property int writeIndex: 0
    property int rollbackIndex: 0
    property bool rollingBack: false
    property var activeWrite: null
    property string batchSuccessMessage: ""
    property string batchFailureMessage: ""
    property string rollbackWarning: ""

    // Supported text suffixes. The scanner also rejects NUL-containing content
    // after reading, because a filename suffix alone cannot prove text encoding.
    readonly property var textSuffixes: [
        ".lua", ".conf", ".json", ".toml", ".ini", ".yaml", ".yml", ".sh",
        ".fish", ".txt", ".cfg", ".env", ".rules", ".xml", ".css", ".js",
        ".py", ".service", ".desktop", ".properties"
    ]

    function _isSupportedTextFile(path) {
        const lower = String(path).toLowerCase();
        const name = lower.slice(lower.lastIndexOf("/") + 1);
        // A few common extensionless dot/config files are useful in the editor.
        if (["config", "makefile", ".env", ".profile", ".bashrc", ".zshrc"].includes(name))
            return true;
        return textSuffixes.some(suffix => lower.endsWith(suffix));
    }

    function _isInsideConfigRoots(path) {
        // The trailing slash prevents sibling paths such as ~/.config/hypr-old
        // from passing this lexical containment check. A separate `test -L`
        // preflight rejects a symlink at the final path component before writes.
        // Parent-directory symlinks are not canonicalised by this QML-only layer.
        return path.startsWith(hyprRoot + "/") || path.startsWith(caelestiaRoot + "/");
    }

    function _collectEntries(model, rootPath, label, output) {
        // FileSystemModel.entries is a flat list when recursive=true. Directories
        // are filtered by FileSystemModel.Files; size protects FileView from
        // accidentally loading large logs, caches, or binary blobs.
        const entries = model.entries;
        for (const entry of entries) {
            if (!entry || entry.isDir || !_isSupportedTextFile(entry.path))
                continue;
            if (entry.size > 524288) {
                skippedFiles++;
                continue;
            }
            output.push({
                path: entry.path,
                relativePath: label + "/" + entry.relativePath,
                root: label,
                size: entry.size,
                isLua: entry.path.toLowerCase().endsWith(".lua")
            });
        }
    }

    function scheduleRefresh() {
        // Coalesce bursts from both recursive FileSystemModels into one scan.
        refreshTimer.restart();
    }

    function refresh() {
        scheduleRefresh();
    }

    function _refreshNow() {
        scanGeneration++;
        const generation = scanGeneration;

        // Retire old FileViews after invalidating their callbacks. Current readers
        // stay alive after loading so watchChanges can notice external edits.
        for (const reader of readerObjects)
            if (reader) reader.destroy();
        readerObjects = [];

        files = [];
        variables = [];
        variableGroups = [];
        keybinds = [];
        keybindGroups = [];
        loaded = false;
        skippedFiles = 0;
        unreadableFiles = 0;
        scanResults = [];

        const candidates = [];
        _collectEntries(hyprFiles, hyprRoot, "hypr", candidates);
        _collectEntries(caelestiaFiles, caelestiaRoot, "caelestia", candidates);
        candidates.sort((a, b) => a.relativePath.localeCompare(b.relativePath));

        pendingReads = candidates.length;
        if (pendingReads === 0) {
            _finishScan(generation);
            return;
        }

        for (const candidate of candidates) {
            const reader = fileReader.createObject(root, {
                owner: root,
                sourcePath: candidate.path,
                relativePath: candidate.relativePath,
                sourceRoot: candidate.root,
                sourceSize: candidate.size,
                isLua: candidate.isLua,
                generation: generation
            });
            if (reader) {
                readerObjects.push(reader);
            } else {
                unreadableFiles++;
                pendingReads--;
            }
        }

        if (pendingReads === 0)
            _finishScan(generation);
    }

    function _readerLoaded(reader, content, generation) {
        if (generation !== scanGeneration) {
            reader.destroy();
            return;
        }
        // FileView returns text. A NUL byte is a conservative binary-file signal.
        if (content.indexOf("\u0000") >= 0) {
            skippedFiles++;
        } else {
            scanResults.push({
                path: reader.sourcePath,
                relativePath: reader.relativePath,
                root: reader.sourceRoot,
                size: reader.sourceSize,
                content: content,
                isLua: reader.isLua
            });
        }
        pendingReads--;
        if (pendingReads === 0)
            _finishScan(generation);
    }

    function _readerFailed(reader, generation, error) {
        if (generation !== scanGeneration) {
            reader.destroy();
            return;
        }
        unreadableFiles++;
        pendingReads--;
        if (pendingReads === 0)
            _finishScan(generation);
    }

    function _finishScan(generation) {
        if (generation !== scanGeneration) return;
        scanResults.sort((a, b) => a.relativePath.localeCompare(b.relativePath));
        files = scanResults.slice();
        const luaFiles = files.filter(file => file.isLua);
        variables = Lua.scanVariables(luaFiles);
        variableGroups = Lua.groupVariables(variables);
        keybinds = Lua.parseKeybinds(luaFiles, variables);
        keybindGroups = Lua.groupKeybinds(keybinds);
        loaded = true;
    }

    function _fileForPath(path) {
        return files.find(file => file.path === path) || null;
    }

    function _enqueueWriteBatch(operations, successMessage) {
        if (busy) {
            lastError = "Another configuration write is still in progress.";
            return false;
        }
        if (!operations.length) {
            lastError = "There is nothing to write.";
            return false;
        }

        busy = true;
        lastError = "";
        lastMessage = "";
        writeBatch = operations;
        completedWrites = [];
        rollbackBatch = [];
        writeIndex = 0;
        rollbackIndex = 0;
        rollingBack = false;
        activeWrite = null;
        batchSuccessMessage = successMessage;
        batchFailureMessage = "";
        rollbackWarning = "";
        _startNextWrite();
        return true;
    }

    function _startNextWrite() {
        if (rollingBack) {
            if (rollbackIndex >= rollbackBatch.length) {
                _finishWriteBatch(false);
                return;
            }
            activeWrite = rollbackBatch[rollbackIndex];
        } else {
            if (writeIndex >= writeBatch.length) {
                _finishWriteBatch(true);
                return;
            }
            activeWrite = writeBatch[writeIndex];
        }

        // QDir's FileSystemModel does not expose a symlink flag. Check the final
        // path component explicitly so FileView's atomic rename cannot replace a
        // user's symlink with a regular file.
        symlinkCheck.command = ["test", "-L", activeWrite.path];
        symlinkCheck.running = true;
    }

    function _loadActiveWrite() {
        const nextPath = activeWrite.path;
        const samePath = writePath === nextPath;
        writePath = nextPath;
        // Changing path starts a load. Re-loading is required when two queued
        // operations target the same path or when a previous batch left it loaded.
        if (samePath)
            Qt.callLater(() => writer.reload());
    }

    function _writerLoaded() {
        if (!activeWrite) return;
        const actual = writer.text();
        if (!activeWrite.expectedExists) {
            _writeFailed("The file appeared after the scan; refusing to overwrite it: " + activeWrite.path);
            return;
        }
        if (actual !== activeWrite.expectedContent) {
            _writeFailed("The file changed outside Nexus; refresh and try again: " + activeWrite.path);
            return;
        }
        writer.setText(activeWrite.content);
    }

    function _writerLoadFailed(error) {
        if (!activeWrite) return;
        if (error === FileViewError.FileNotFound && !activeWrite.expectedExists) {
            // FileView can create a new file when its parent directory exists.
            writer.setText(activeWrite.content);
            return;
        }
        _writeFailed("Could not read " + activeWrite.path + ". Check the path and permissions.");
    }

    function _writerSaved() {
        if (!activeWrite) return;
        if (rollingBack) {
            rollbackIndex++;
            activeWrite = null;
            _startNextWrite();
            return;
        }
        completedWrites.push(activeWrite);
        activeWrite = null;
        writeIndex++;
        _startNextWrite();
    }

    function _writerSaveFailed(error) {
        if (!activeWrite) return;
        _writeFailed("Could not write " + activeWrite.path + ". Check its permissions.");
    }

    function _writeFailed(reason) {
        if (rollingBack) {
            rollbackWarning = " Rollback was incomplete for " + (activeWrite ? activeWrite.path : "a configuration file") + ".";
            rollbackIndex++;
            activeWrite = null;
            _startNextWrite();
            return;
        }

        batchFailureMessage = reason;
        // Restore only files already written by this batch, in reverse order.
        // Every restore is guarded by the exact content this batch wrote.
        rollbackBatch = completedWrites.slice().reverse().map(operation => {
            if (!operation.expectedExists) {
                // Keep rollback simple and symlink-safe: clear a newly created
                // file instead of unlinking it. An empty dormant hypr-binds.lua
                // is harmless and avoids deleting a path replaced externally.
                return {
                    path: operation.path,
                    content: "",
                    expectedExists: true,
                    expectedContent: operation.content,
                    rollback: true
                };
            }
            return {
                path: operation.path,
                content: operation.expectedContent,
                expectedExists: true,
                expectedContent: operation.content,
                rollback: true
            };
        });
        rollingBack = true;
        rollbackIndex = 0;
        activeWrite = null;
        _startNextWrite();
    }

    function _finishWriteBatch(success) {
        const message = batchSuccessMessage;
        const failure = batchFailureMessage;
        const finishedOperations = writeBatch.slice();
        busy = false;
        activeWrite = null;
        writeBatch = [];
        completedWrites = [];
        rollbackBatch = [];
        writeIndex = 0;
        rollbackIndex = 0;
        rollingBack = false;
        writePath = "";

        if (success) {
            lastError = "";
            lastMessage = message;
            if (finishedOperations.length === 1) {
                lastWrittenPath = finishedOperations[0].path;
                lastWrittenContent = finishedOperations[0].content;
            }
        } else {
            lastMessage = "";
            lastError = failure + rollbackWarning;
        }
        // Refresh after the atomic write/rollback has completed. The file
        // watchers also schedule a refresh, and the timer coalesces both paths.
        scheduleRefresh();
    }

    function saveVariable(key, input) {
        if (!/^[A-Za-z_][A-Za-z0-9_]*$/.test(key)) {
            lastError = "Variable names must start with a letter or underscore and contain only letters, digits, and underscores.";
            return false;
        }
        const encodedValue = Lua.encodeLuaValue(input);
        if (!encodedValue.trim()) {
            lastError = "A raw Lua expression must contain a value after '='.";
            return false;
        }
        const existing = _fileForPath(variablesPath);
        const oldContent = existing ? existing.content : "";
        const result = Lua.setRootVariable(oldContent, key, encodedValue);
        if (!result.ok) {
            lastError = result.error;
            return false;
        }
        return _enqueueWriteBatch([{
            path: variablesPath,
            content: result.content,
            expectedExists: !!existing,
            expectedContent: oldContent,
            rollbackExists: !!existing,
            rollbackContent: oldContent
        }], "Variable saved. Reload Hyprland to apply it.");
    }

    function resetVariable(key) {
        const existing = _fileForPath(variablesPath);
        if (!existing) {
            lastError = "There is no Caelestia override file to reset.";
            return false;
        }
        // A nil entry removes the override from Lua's returned table, allowing
        // the lower-priority value from variables.lua to become effective again.
        const result = Lua.setRootVariable(existing.content, key, "nil");
        if (!result.ok) {
            lastError = result.error;
            return false;
        }
        return _enqueueWriteBatch([{
            path: variablesPath,
            content: result.content,
            expectedExists: true,
            expectedContent: existing.content,
            rollbackExists: true,
            rollbackContent: existing.content
        }], "Variable override reset. Reload Hyprland to apply it.");
    }

    function _normaliseKey(key) {
        return String(key).toLowerCase().replace(/\s+/g, "");
    }

    function _makeId(name) {
        // Managed IDs are comment-marker identifiers, not Lua variable names.
        let base = String(name).toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "");
        if (!base) base = "custom-keybind";
        let id = base;
        let suffix = 2;
        while (keybinds.some(item => item.id === id)) id = base + "-" + suffix++;
        return id;
    }

    function saveKeybind(name, key, command, id = "") {
        name = String(name).trim();
        key = String(key).trim();
        command = String(command).trim();
        if (!name || !key || !command) {
            lastError = "Name, shortcut, and command are all required.";
            return false;
        }
        if (name.indexOf("\n") >= 0 || name.indexOf("\r") >= 0) {
            lastError = "Keybind names must fit on one line.";
            return false;
        }

        const targetId = id || _makeId(name);
        const normalKey = _normaliseKey(key);
        const conflict = keybinds.find(item => _normaliseKey(item.key) === normalKey && item.id !== targetId);
        if (conflict) {
            lastError = "That shortcut is already used by “" + conflict.name + "” in " + conflict.source + ".";
            return false;
        }

        const bindsFile = _fileForPath(bindsPath);
        const userFile = _fileForPath(userPath);
        const oldBinds = bindsFile ? bindsFile.content : "";
        const oldUser = userFile ? userFile.content : "";
        const block = Lua.makeKeybindBlock(targetId, name, key, command);
        let nextBinds;

        if (id) {
            const replaced = Lua.replaceManagedBlock(oldBinds, targetId, block);
            if (!replaced.ok) {
                lastError = replaced.error;
                return false;
            }
            nextBinds = replaced.content;
        } else {
            // Append a sibling managed block. Existing hand-written Lua and
            // comments are not parsed-and-rewritten or reformatted.
            nextBinds = oldBinds.trim().length ? oldBinds.replace(/\s*$/, "\n\n") + block + "\n" : block + "\n";
        }

        const loader = Lua.appendBindLoader(oldUser);
        const operations = [{
            path: bindsPath,
            content: nextBinds,
            expectedExists: !!bindsFile,
            expectedContent: oldBinds,
            rollbackExists: !!bindsFile,
            rollbackContent: oldBinds
        }];

        if (loader.changed) {
            operations.push({
                path: userPath,
                content: loader.content,
                expectedExists: !!userFile,
                expectedContent: oldUser,
                rollbackExists: !!userFile,
                rollbackContent: oldUser
            });
        }

        return _enqueueWriteBatch(operations, id ? "Keybind updated. Reload Hyprland to apply it." : "Keybind created. Reload Hyprland to apply it.");
    }

    function deleteKeybind(id) {
        if (!id) return false;
        const existing = _fileForPath(bindsPath);
        if (!existing) {
            lastError = "The keybind file no longer exists.";
            return false;
        }
        const result = Lua.removeManagedBlock(existing.content, id);
        if (!result.ok) {
            lastError = result.error;
            return false;
        }
        return _enqueueWriteBatch([{
            path: bindsPath,
            content: result.content,
            expectedExists: true,
            expectedContent: existing.content,
            rollbackExists: true,
            rollbackContent: existing.content
        }], "Keybind deleted. Reload Hyprland to apply it.");
    }

    function saveFile(path, content, expectedContent) {
        const existing = _fileForPath(path);
        if (!existing || !_isSupportedTextFile(path) || !_isInsideConfigRoots(path)) {
            lastError = "This file is outside the scanned configuration roots or is not a supported text file.";
            return false;
        }
        if (String(content).indexOf("\u0000") >= 0) {
            lastError = "Binary-looking content cannot be saved through the text editor.";
            return false;
        }
        return _enqueueWriteBatch([{
            path: path,
            content: String(content),
            expectedExists: true,
            expectedContent: expectedContent === undefined ? existing.content : String(expectedContent),
            rollbackExists: true,
            rollbackContent: existing.content
        }], "Configuration file saved.");
    }

    function reloadHyprland() {
        // Reload is explicit rather than automatic so a multi-file edit cannot
        // interrupt the current session before the user is ready.
        Quickshell.execDetached(["hyprctl", "reload"]);
    }

    // FileView readers are created once per scanned file and retained as change
    // watchers until the next scan. Their callbacks are generation-guarded.
    Component {
        id: fileReader

        FileView {
            property var owner
            property string sourcePath
            property string relativePath
            property string sourceRoot
            property int sourceSize
            property bool isLua
            property int generation

            path: sourcePath
            printErrors: false
            watchChanges: true

            onLoaded: owner._readerLoaded(this, text(), generation)
            onLoadFailed: error => owner._readerFailed(this, generation, error)
            onFileChanged: owner.scheduleRefresh()
        }
    }

    // A single writer serialises writes. It compares the freshly loaded bytes
    // with the scan snapshot before saving, preventing silent external clobbers.
    FileView {
        id: writer
        path: root.writePath
        printErrors: false
        atomicWrites: true

        onLoaded: root._writerLoaded()
        onLoadFailed: error => root._writerLoadFailed(error)
        onSaved: root._writerSaved()
        onSaveFailed: error => root._writerSaveFailed(error)
    }

    Process {
        id: symlinkCheck
        command: ["test", "-L", root.activeWrite ? root.activeWrite.path : ""]
        onExited: code => {
            if (code === 0)
                root._writeFailed("Refusing to replace a symlinked configuration file: " + (root.activeWrite ? root.activeWrite.path : ""));
            else if (code === 1)
                root._loadActiveWrite();
            else
                root._writeFailed("Could not verify whether the configuration path is a symlink.");
        }
    }

    // Recursive models enumerate both roots. Hidden files are included because
    // dotfiles such as .env can be meaningful configuration.
    FileSystemModel {
        id: hyprFiles
        path: root.hyprRoot
        recursive: true
        watchChanges: true
        showHidden: true
        filter: FileSystemModel.Files
    }

    FileSystemModel {
        id: caelestiaFiles
        path: root.caelestiaRoot
        recursive: true
        watchChanges: true
        showHidden: true
        filter: FileSystemModel.Files
    }

    Timer {
        id: refreshTimer
        interval: 180
        repeat: false
        onTriggered: root._refreshNow()
    }

    Connections {
        target: hyprFiles
        function onEntriesChanged() { root.scheduleRefresh(); }
    }

    Connections {
        target: caelestiaFiles
        function onEntriesChanged() { root.scheduleRefresh(); }
    }

    Component.onCompleted: scheduleRefresh()
}
