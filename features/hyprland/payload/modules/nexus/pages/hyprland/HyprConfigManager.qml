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
    readonly property string systemBindsPath: hyprRoot + "/hyprland/keybinds.lua"

    // The manager reads only the two variable layers and the two binding files
    // used by this page. The system binding file is deliberately excluded from
    // the recursive scan and opened only when its Nexus section is expanded.
    property var files: []
    property var variables: []
    property var variableGroups: []
    property var customKeybinds: []
    property var customKeybindGroups: []
    property int customKeybindUnresolved: 0
    property var systemKeybinds: []
    property var systemKeybindGroups: []
    property bool systemKeybindsRequested: false
    property bool systemKeybindsLoaded: false
    property string systemKeybindError: ""
    property string systemFileContent: ""
    property var systemReader: null
    property bool loaded: false
    property bool busy: false
    property string lastError: ""
    property string lastMessage: ""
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

    // This is a focused configuration reader, not a general-purpose file
    // browser. Keeping the allow-list narrow avoids parsing scheme modules,
    // generated caches, and unrelated Lua files as user variables.
    function _isRelevantFile(path) {
        return path === variablesPath || path.endsWith("/variables.lua")
            || path === bindsPath || path === userPath;
    }

    function _collectEntries(model, rootPath, label, output) {
        for (const entry of model.entries) {
            if (!entry || entry.isDir || !_isRelevantFile(entry.path)) continue;
            if (entry.size > 524288) {
                skippedFiles++;
                continue;
            }
            output.push({
                path: entry.path,
                relativePath: label + "/" + entry.relativePath,
                root: label,
                size: entry.size,
                isLua: true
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
        if (systemReader) {
            systemReader.destroy();
            systemReader = null;
        }
        systemKeybindsLoaded = false;
        systemKeybindError = "";

        files = [];
        variables = [];
        variableGroups = [];
        customKeybinds = [];
        customKeybindGroups = [];
        customKeybindUnresolved = 0;
        systemKeybinds = [];
        systemKeybindGroups = [];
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
        variables = Lua.scanVariables(files);
        variableGroups = Lua.groupVariables(variables);
        const customFile = files.find(file => file.path === bindsPath) || {
            path: bindsPath, relativePath: "caelestia/hypr-binds.lua", content: ""
        };
        const parsed = Lua.parseKeybinds(customFile, variables, "custom");
        customKeybinds = parsed.items;
        customKeybindGroups = Lua.groupKeybinds(customKeybinds);
        customKeybindUnresolved = parsed.unresolved;
        loaded = true;
        if (systemKeybindsRequested) _createSystemReader();
    }

    function loadSystemKeybinds() {
        if (systemKeybindsRequested && (systemKeybindsLoaded || systemReader)) return;
        systemKeybindsRequested = true;
        if (loaded) _createSystemReader();
    }

    function unloadSystemKeybinds() {
        // Collapsing the system section releases its FileView and parsed model.
        // A later expansion performs a fresh read instead of retaining a hidden watcher.
        if (systemReader) systemReader.destroy();
        systemReader = null;
        systemKeybindsRequested = false;
        systemKeybindsLoaded = false;
        systemKeybinds = [];
        systemKeybindGroups = [];
        systemFileContent = "";
        systemKeybindError = "";
    }

    function _createSystemReader() {
        if (systemReader || systemKeybindsLoaded) return;
        systemReader = systemReaderComponent.createObject(root);
        if (!systemReader) {
            systemKeybindsLoaded = true;
            systemKeybindError = "Could not create the lazy Hyprland keybind reader.";
        }
    }

    function _systemReaderLoaded(reader, content) {
        if (reader !== systemReader) return;
        systemFileContent = content;
        const customFile = _fileForPath(bindsPath);
        const parsed = Lua.parseKeybinds({
            path: systemBindsPath,
            relativePath: "hypr/hyprland/keybinds.lua",
            content: content
        }, variables, "system", customFile ? [customFile] : []);
        systemKeybinds = parsed.items;
        systemKeybindGroups = Lua.groupKeybinds(systemKeybinds);
        systemKeybindError = parsed.unresolved > 0
            ? parsed.unresolved + " binding call(s) use dynamic expressions that the static reader cannot resolve."
            : "";
        systemKeybindsLoaded = true;
    }

    function _systemReaderFailed(reader, error) {
        if (reader !== systemReader) return;
        systemKeybinds = [];
        systemKeybindGroups = [];
        systemKeybindsLoaded = true;
        systemKeybindError = "Could not read " + systemBindsPath + ". Check that the file exists and is readable.";
    }

    function _systemFileChanged(reader) {
        if (reader !== systemReader) return;
        systemKeybindsLoaded = false;
        Qt.callLater(() => {
            if (reader === systemReader) reader.reload();
        });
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
        const known = customKeybinds.concat(systemKeybinds);
        while (known.some(item => item.id === id)) id = base + "-" + suffix++;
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
        const allKnownBinds = customKeybinds.concat(systemKeybinds);
        const conflict = allKnownBinds.find(item => _normaliseKey(item.key) === normalKey && item.id !== targetId);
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

    function updateDiscoveredKeybind(item, nextKey) {
        nextKey = String(nextKey).trim();
        if (!item || !nextKey) {
            lastError = "A shortcut is required.";
            return false;
        }
        if (!item.sourceEditable || item.loopGenerated) {
            lastError = "This binding is generated or dynamic and cannot be edited safely as one source entry.";
            return false;
        }
        const duplicate = customKeybinds.concat(systemKeybinds).find(other =>
            other.id !== item.id && _normaliseKey(other.key) === _normaliseKey(nextKey));
        if (duplicate) {
            lastError = "That shortcut is already used by “" + duplicate.name + "” in " + duplicate.source + ".";
            return false;
        }
        const editPath = item.editFilePath || item.filePath;
        let sourceContent = null;
        if (editPath === systemBindsPath) {
            sourceContent = systemFileContent;
        } else {
            const sourceFile = _fileForPath(editPath);
            if (sourceFile) sourceContent = sourceFile.content;
        }
        if (sourceContent === null) {
            lastError = "The source file is no longer available. Refresh and try again.";
            return false;
        }
        const changed = Lua.replaceKeyExpression(sourceContent, item, nextKey);
        if (!changed.ok) {
            lastError = changed.error;
            return false;
        }
        return _enqueueWriteBatch([{
            path: editPath,
            content: changed.content,
            expectedExists: true,
            expectedContent: sourceContent,
            rollbackExists: true,
            rollbackContent: sourceContent
        }], "Shortcut updated. Reload Hyprland to apply it.");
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

    // Created only after the user expands the System keybinds section. This
    // avoids reading/parsing the large upstream keybind file during page startup.
    Component {
        id: systemReaderComponent
        FileView {
            property var owner: root
            path: root.systemBindsPath
            printErrors: false
            watchChanges: true
            onLoaded: owner._systemReaderLoaded(this, text())
            onLoadFailed: error => owner._systemReaderFailed(this, error)
            onFileChanged: owner._systemFileChanged(this)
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

    // Recursive enumeration is retained for nested variables.lua files, but
    // _collectEntries admits only variables.lua and the two Caelestia support
    // files. The system keybind file is intentionally not part of this scan.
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
