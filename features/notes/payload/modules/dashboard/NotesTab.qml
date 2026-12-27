import QtQuick
import QtQuick.Layouts
import Quickshell
import Quickshell.Io
import Caelestia.Config
import Caelestia.I18n
import Caelestia.Scheme
import qs.components
import qs.components.controls
import qs.components.effects
import qs.services
import qs.utils

Item {
    id: root

    implicitWidth: 940
    implicitHeight: 630

    property var notes: []
    property int selectedIndex: -1
    readonly property var selectedNote: root.selectedIndex >= 0 && root.selectedIndex < root.notes.length ? root.notes[root.selectedIndex] : null

    // Search: every word in the query has to appear in the title or body.
    property string query: ""
    readonly property var visibleIdx: {
        const words = root.query.toLowerCase().split(/\s+/).filter(w => w.length > 0);
        const out = [];
        for (let i = 0; i < root.notes.length; i++) {
            const n = root.notes[i];
            const hay = `${n.title}\n${n.body}`.toLowerCase();
            if (words.every(w => hay.includes(w)))
                out.push(i);
        }
        // Pinned notes float to the top, otherwise newest first.
        return out.filter(i => root.notes[i].pinned).concat(out.filter(i => !root.notes[i].pinned));
    }
    readonly property var queryWords: root.query.toLowerCase().split(/\s+/).filter(w => w.length > 0)

    // Note colours are M3 roles, so they follow the wallpaper scheme. "" is no colour.
    readonly property var noteColours: ["", "primary", "secondary", "tertiary", "error"]

    function containerOf(c: string): color {
        switch (c) {
        case "primary":
            return Colours.palette.primaryContainer;
        case "secondary":
            return Colours.palette.secondaryContainer;
        case "tertiary":
            return Colours.palette.tertiaryContainer;
        case "error":
            return Colours.palette.errorContainer;
        }
        return Colours.tPalette.surfaceContainerHighest;
    }

    // The role's main colour, for swatches: containers are too dark to tell apart on a
    // dark scheme.
    function accentOf(c: string): color {
        switch (c) {
        case "primary":
            return Colours.palette.primary;
        case "secondary":
            return Colours.palette.secondary;
        case "tertiary":
            return Colours.palette.tertiary;
        case "error":
            return Colours.palette.error;
        }
        return "transparent";
    }

    function onContainerOf(c: string): color {
        switch (c) {
        case "primary":
            return Colours.palette.onPrimaryContainer;
        case "secondary":
            return Colours.palette.onSecondaryContainer;
        case "tertiary":
            return Colours.palette.onTertiaryContainer;
        case "error":
            return Colours.palette.onErrorContainer;
        }
        return Colours.palette.onSurface;
    }

    // Wraps search matches in bold + underline for the list (Text.StyledText).
    function mark(str: string): string {
        const esc = t => t.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
        const low = str.toLowerCase();
        const hit = new Array(str.length).fill(false);
        for (const w of root.queryWords) {
            let i = low.indexOf(w);
            while (i >= 0) {
                for (let k = i; k < i + w.length; k++)
                    hit[k] = true;
                i = low.indexOf(w, i + w.length);
            }
        }
        let out = "";
        let i = 0;
        while (i < str.length) {
            let j = i + 1;
            while (j < str.length && hit[j] === hit[i])
                j++;
            const seg = esc(str.slice(i, j));
            out += hit[i] ? `<b><u>${seg}</u></b>` : seg;
            i = j;
        }
        return out;
    }

    // While searching, the list snippet starts near the first match in the body.
    function searchSnippet(body: string): string {
        const text = root.snippet(body);
        const low = text.toLowerCase();
        let at = -1;
        for (const w of root.queryWords) {
            const i = low.indexOf(w);
            if (i >= 0 && (at < 0 || i < at))
                at = i;
        }
        if (at <= 20)
            return text;
        const from = text.lastIndexOf(" ", at - 15);
        return "\u2026" + text.slice(from < 0 ? at - 15 : from + 1);
    }

    // A deleted note waits here for a few seconds so it can be undone before its file goes.
    property var pendingDelete: null

    function clearSearch(): void {
        root.query = "";
        searchInput.text = "";
    }

    // Display helpers for the list and editor. They only format text for the view.
    function stamp(ms: real): string {
        const d = new Date(ms);
        const now = new Date();
        if (d.toDateString() === now.toDateString())
            return d.toLocaleTimeString(Qt.locale(), "hh:mm");
        return d.toLocaleDateString(Qt.locale(), d.getFullYear() === now.getFullYear() ? "d MMM" : "d MMM yyyy");
    }

    // The body as one line of plain text, without markdown markers, for list previews.
    function snippet(body: string): string {
        return body.replace(/^\s*```.*$/gm, "").replace(/^\s{0,3}(#{1,6}|>+|[-*+]\s\[[ xX]\]|[-*+]|\d+[.)])\s+/gm, "").replace(/!?\[([^\]]*)\]\([^)]*\)/g, "$1").replace(/[*_~`]/g, "").replace(/\s+/g, " ").trim();
    }

    function wordCount(body: string): int {
        const t = body.trim();
        return t ? t.split(/\s+/).length : 0;
    }

    // Each note is its own markdown file, named by its id, with a small frontmatter block:
    //
    //   ---
    //   title: "Shopping"
    //   created: 2026-12-08T10:00:00.000Z
    //   updated: 2026-12-08T10:05:00.000Z
    //   ---
    //   body...
    //
    // Frontmatter keys we don't use (tags from Obsidian, say) are kept as they are.
    readonly property string stateDir: Paths.state
    readonly property string notesDir: `${root.stateDir}/notes`
    readonly property string legacyFile: `${root.stateDir}/notes_tab.json`

    // Ids of notes with changes not yet written to disk.
    property var dirty: ({})

    // Prints every note as <RS>name<US>mtime<US>contents. With no notes but a v1
    // notes_tab.json present, prints <GS> and the JSON instead so it can be migrated.
    readonly property string loadScript: 'mkdir -p "$1" || exit 1\n'
        + 'n=0\n'
        + 'for f in "$1"/*.md; do\n'
        + '  [ -f "$f" ] || continue\n'
        + '  n=1\n'
        + '  printf "\\036%s\\037%s\\037" "${f##*/}" "$(stat -c %Y "$f")"\n'
        + '  cat "$f"\n'
        + 'done\n'
        + 'if [ "$n" = 0 ] && [ -f "$2" ]; then printf "\\035"; cat "$2"; fi\n'

    function unquote(v: string): string {
        v = v.trim();
        if (v.startsWith('"')) {
            try {
                return JSON.parse(v);
            } catch (e) {
                return v.slice(1, -1);
            }
        }
        if (v.length >= 2 && v.startsWith("'") && v.endsWith("'"))
            return v.slice(1, -1).replace(/''/g, "'");
        return v;
    }

    function parseNote(name: string, mtime: real, raw: string): var {
        const text = raw.replace(/\r\n/g, "\n");
        const id = name.replace(/\.md$/, "");
        const extra = [];
        let body = text;
        let title = "";
        let hasTitle = false;
        let created = 0;
        let updated = 0;
        let pinned = false;
        let colour = "";

        const m = /^---\n([\s\S]*?)\n---(?:\n|$)/.exec(text);
        if (m) {
            body = text.slice(m[0].length);
            for (const line of m[1].split("\n")) {
                const kv = /^(\w+):\s*(.*)$/.exec(line);
                if (kv && kv[1] === "title") {
                    title = root.unquote(kv[2]);
                    hasTitle = true;
                } else if (kv && kv[1] === "created") {
                    created = Date.parse(root.unquote(kv[2])) || 0;
                } else if (kv && kv[1] === "updated") {
                    updated = Date.parse(root.unquote(kv[2])) || 0;
                } else if (kv && kv[1] === "pinned") {
                    pinned = /^true$/i.test(root.unquote(kv[2]));
                } else if (kv && kv[1] === "colour") {
                    colour = root.noteColours.includes(root.unquote(kv[2])) ? root.unquote(kv[2]) : "";
                } else {
                    extra.push(line);
                }
            }
        }

        // Files written by hand: take the first heading as the title, else the file name.
        if (!hasTitle) {
            const h = /^#{1,6}\s+(.+)$/m.exec(body);
            title = h ? h[1].trim() : id;
        }
        if (!updated)
            updated = mtime || Date.now();
        if (!created)
            created = /^\d{12,}$/.test(id) ? Number(id) : updated;

        return {
            id,
            title,
            body,
            created,
            updated,
            pinned,
            colour,
            extra
        };
    }

    function serialise(note: var): string {
        const head = [`title: ${JSON.stringify(note.title)}`, `created: ${new Date(note.created).toISOString()}`, `updated: ${new Date(note.updated).toISOString()}`];
        if (note.pinned)
            head.push("pinned: true");
        if (note.colour)
            head.push(`colour: ${note.colour}`);
        head.push(...(note.extra || []));
        return `---\n${head.join("\n")}\n---\n${note.body}`;
    }

    function notePath(id: string): string {
        return `${root.notesDir}/${id}.md`;
    }

    function writeNote(note: var): void {
        const w = writerComponent.createObject(root, {
            path: root.notePath(note.id)
        });
        w.setText(root.serialise(note));
        w.destroy();
    }

    function markDirty(id: string): void {
        root.dirty[id] = true;
        saveTimer.restart();
    }

    function flush(): void {
        saveTimer.stop();
        const ids = Object.keys(root.dirty);
        root.dirty = {};
        for (const id of ids) {
            const note = root.notes.find(n => n.id === id);
            if (note)
                root.writeNote(note);
        }
    }

    function applyNotes(list: var): void {
        const selId = root.selectedNote ? root.selectedNote.id : null;
        root.notes = list;
        root.selectedIndex = selId === null ? -1 : list.findIndex(n => n.id === selId);
    }

    function parseDump(out: string): void {
        if (out.charAt(0) === "\x1d") {
            root.migrate(out.slice(1));
            return;
        }
        const list = [];
        for (const rec of out.split("\x1e")) {
            const a = rec.indexOf("\x1f");
            const b = a < 0 ? -1 : rec.indexOf("\x1f", a + 1);
            if (b < 0)
                continue;
            list.push(root.parseNote(rec.slice(0, a), Number(rec.slice(a + 1, b)) * 1000, rec.slice(b + 1)));
        }
        list.sort((x, y) => y.created - x.created);
        root.applyNotes(list);
    }

    // One-off move from v1's notes_tab.json. The JSON is kept as notes_tab.json.bak.
    function migrate(json: string): void {
        let data;
        try {
            data = JSON.parse(json);
        } catch (e) {
            root.applyNotes([]);
            return;
        }
        if (!Array.isArray(data)) {
            root.applyNotes([]);
            return;
        }
        const now = Date.now();
        const list = data.map((n, i) => {
            const id = n.id !== undefined && n.id !== null ? String(n.id) : String(now + i);
            const updated = Number(n.updated) || now;
            return {
                id,
                title: n.title !== undefined ? String(n.title) : "",
                body: n.body !== undefined ? String(n.body) : "",
                created: Number(n.id) || updated,
                updated,
                pinned: false,
                colour: "",
                extra: []
            };
        });
        for (const note of list)
            root.writeNote(note);
        Quickshell.execDetached(["mv", "-n", root.legacyFile, `${root.legacyFile}.bak`]);
        root.applyNotes(list);
    }

    // Re-reads the folder, unless there are unsaved edits that a reload would clobber.
    function reload(): void {
        if (loader.running || root.pendingDelete || Object.keys(root.dirty).length > 0)
            return;
        loader.running = true;
    }

    function newNote(): void {
        const now = Date.now();
        const note = {
            id: String(now),
            title: Tr.tr("Untitled"),
            body: "",
            created: now,
            updated: now,
            pinned: false,
            colour: "",
            extra: []
        };
        root.clearSearch();
        root.notes = [note, ...root.notes];
        root.selectedIndex = 0;
        root.markDirty(note.id);
    }

    function deleteNote(index: int): void {
        if (index < 0 || index >= root.notes.length)
            return;
        root.finishDelete();
        const note = root.notes[index];
        const arr = root.notes.slice();
        arr.splice(index, 1);
        root.notes = arr;
        root.selectedIndex = arr.length > 0 ? Math.min(index, arr.length - 1) : -1;
        delete root.dirty[note.id];
        root.pendingDelete = {
            note,
            index
        };
        deleteTimer.restart();
    }

    function finishDelete(): void {
        deleteTimer.stop();
        if (!root.pendingDelete)
            return;
        Quickshell.execDetached(["rm", "-f", root.notePath(root.pendingDelete.note.id)]);
        root.pendingDelete = null;
    }

    function undoDelete(): void {
        deleteTimer.stop();
        const p = root.pendingDelete;
        if (!p)
            return;
        root.pendingDelete = null;
        const arr = root.notes.slice();
        const i = Math.min(p.index, arr.length);
        arr.splice(i, 0, p.note);
        root.notes = arr;
        root.selectedIndex = i;
        // Edits made just before the delete may not have reached the file yet.
        root.markDirty(p.note.id);
    }

    function updateSelected(field: string, value: string): void {
        if (root.selectedIndex < 0)
            return;
        const arr = root.notes.slice();
        arr[root.selectedIndex] = Object.assign({}, arr[root.selectedIndex], {
            [field]: value,
            updated: Date.now()
        });
        root.notes = arr;
        root.markDirty(arr[root.selectedIndex].id);
    }

    // For pin and colour: saved, but doesn't count as an edit.
    function setField(index: int, field: string, value: var): void {
        if (index < 0 || index >= root.notes.length)
            return;
        const arr = root.notes.slice();
        arr[index] = Object.assign({}, arr[index], {
            [field]: value
        });
        root.notes = arr;
        root.markDirty(arr[index].id);
    }

    Process {
        id: loader

        command: ["sh", "-c", root.loadScript, "sh", root.notesDir, root.legacyFile]
        stdout: StdioCollector {
            onStreamFinished: root.parseDump(text)
        }
    }

    Component {
        id: writerComponent

        FileView {
            preload: false
            blockWrites: true
            printErrors: false
        }
    }

    Timer {
        id: saveTimer

        interval: 400
        onTriggered: root.flush()
    }

    onVisibleChanged: {
        if (visible)
            root.reload();
    }

    Timer {
        id: deleteTimer

        interval: 5000
        onTriggered: root.finishDelete()
    }

    Shortcut {
        sequence: StandardKey.Find
        onActivated: {
            searchInput.forceActiveFocus();
            searchInput.selectAll();
        }
    }

    Component.onCompleted: root.reload()
    Component.onDestruction: {
        root.flush();
        root.finishDelete();
    }

    RowLayout {
        id: layout

        anchors.fill: parent
        spacing: Tokens.spacing.medium

        // ── Note list ────────────────────────────────────────────────────────────
        StyledRect {
            id: listPane

            // Segmented list items take this radius on the group's outer corners so they nest
            // inside the pane (inner = outer - padding).
            readonly property real groupRadius: Math.max(Tokens.rounding.extraSmall, radius - Tokens.padding.large)

            Layout.preferredWidth: 300
            Layout.fillHeight: true

            radius: Tokens.rounding.extraLarge
            color: Colours.tPalette.surfaceContainer

            ColumnLayout {
                anchors.fill: parent
                anchors.margins: Tokens.padding.large
                spacing: Tokens.spacing.medium

                ColumnLayout {
                    Layout.fillWidth: true
                    Layout.leftMargin: Tokens.padding.small
                    Layout.topMargin: Tokens.padding.small
                    spacing: 0

                    StyledText {
                        Layout.fillWidth: true
                        text: Tr.tr("Notes")
                        font: Tokens.font.headline.builders.medium.weight(Font.DemiBold).build()
                        color: Colours.palette.onSurface
                    }

                    StyledText {
                        Layout.fillWidth: true
                        text: root.query.length > 0 ? Tr.tr("%1 of %2").arg(root.visibleIdx.length).arg(root.notes.length) : root.notes.length === 1 ? Tr.tr("1 note") : Tr.tr("%1 notes").arg(root.notes.length)
                        font: Tokens.font.label.large
                        color: Colours.palette.onSurfaceVariant
                    }
                }

                // Search pill. Ctrl+F focuses it, Esc clears it, Enter opens the top match.
                StyledRect {
                    Layout.fillWidth: true
                    implicitHeight: 44
                    radius: Tokens.rounding.full
                    color: searchInput.activeFocus ? Colours.tPalette.surfaceContainerHighest : Colours.tPalette.surfaceContainerHigh

                    Behavior on color {
                        CAnim {}
                    }

                    RowLayout {
                        anchors.fill: parent
                        anchors.leftMargin: Tokens.padding.large
                        anchors.rightMargin: Tokens.padding.medium
                        spacing: Tokens.spacing.small

                        MaterialIcon {
                            text: "search"
                            fontStyle: Tokens.font.icon.medium
                            color: searchInput.activeFocus ? Colours.palette.primary : Colours.palette.onSurfaceVariant

                            Behavior on color {
                                CAnim {}
                            }
                        }

                        TextInput {
                            id: searchInput

                            Layout.fillWidth: true
                            clip: true
                            font: Tokens.font.body.medium
                            color: Colours.palette.onSurface
                            selectByMouse: true
                            selectionColor: Qt.alpha(Colours.palette.primary, 0.4)
                            selectedTextColor: color
                            renderType: TextInput.NativeRendering
                            onTextEdited: root.query = text

                            Keys.onEscapePressed: root.clearSearch()
                            Keys.onReturnPressed: {
                                if (root.visibleIdx.length > 0) {
                                    root.selectedIndex = root.visibleIdx[0];
                                    bodyField.forceActiveFocus();
                                }
                            }

                            StyledText {
                                anchors.verticalCenter: parent.verticalCenter
                                visible: searchInput.text.length === 0
                                text: Tr.tr("Search notes")
                                font: searchInput.font
                                color: Colours.palette.onSurfaceVariant
                            }
                        }

                        MaterialIcon {
                            visible: root.query.length > 0
                            text: "close"
                            fontStyle: Tokens.font.icon.small
                            color: Colours.palette.onSurfaceVariant

                            CustomMouseArea {
                                anchors.fill: parent
                                anchors.margins: -Tokens.padding.small
                                cursorShape: Qt.PointingHandCursor
                                onClicked: root.clearSearch()
                            }
                        }
                    }
                }

                Flickable {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    contentWidth: width
                    // Room under the last note so the FAB never sits on top of it.
                    contentHeight: list.implicitHeight + fab.height + Tokens.padding.large
                    clip: true
                    boundsBehavior: Flickable.StopAtBounds

                    ColumnLayout {
                        id: list
                        width: parent.width
                        spacing: Tokens.spacing.extraSmall

                        Repeater {
                            model: root.visibleIdx

                            delegate: StyledRect {
                                id: noteItem

                                // modelData is the note's index in root.notes; index is its
                                // position in the filtered list.
                                required property int modelData
                                required property int index

                                readonly property int noteIndex: modelData
                                readonly property var note: root.notes[noteIndex] ?? {}
                                readonly property bool selected: noteIndex === root.selectedIndex
                                readonly property bool first: index === 0
                                readonly property bool last: index === root.visibleIdx.length - 1
                                readonly property bool active: itemArea.containsMouse || deleteArea.containsMouse
                                readonly property string tone: note.colour || ""
                                // Text colour that sits on this item's background.
                                readonly property color fg: selected ? (tone ? root.onContainerOf(tone) : Colours.palette.onSecondaryContainer) : Colours.palette.onSurface
                                readonly property color fgVariant: selected ? fg : Colours.palette.onSurfaceVariant

                                // Expressive list shapes: extra small at rest, medium on hover,
                                // large when pressed or selected.
                                readonly property real shapeRadius: selected || itemArea.pressed ? Tokens.rounding.large : active ? Tokens.rounding.medium : Tokens.rounding.extraSmall
                                readonly property real outerRadius: selected ? shapeRadius : Math.max(shapeRadius, listPane.groupRadius)

                                Layout.fillWidth: true
                                implicitHeight: itemCol.implicitHeight + Tokens.padding.medium * 2

                                topLeftRadius: first ? outerRadius : shapeRadius
                                topRightRadius: first ? outerRadius : shapeRadius
                                bottomLeftRadius: last ? outerRadius : shapeRadius
                                bottomRightRadius: last ? outerRadius : shapeRadius

                                color: {
                                    const base = selected ? Colours.palette.secondaryContainer : active ? Colours.tPalette.surfaceContainerHighest : Colours.tPalette.surfaceContainerHigh;
                                    if (!tone)
                                        return base;
                                    return selected ? root.containerOf(tone) : Qt.tint(base, Qt.alpha(root.containerOf(tone), active ? 0.6 : 0.45));
                                }

                                Behavior on color {
                                    CAnim {}
                                }
                                scale: itemArea.pressed ? 0.97 : 1

                                Behavior on topLeftRadius {
                                    Anim {
                                        type: Anim.FastSpatial
                                    }
                                }

                                Behavior on topRightRadius {
                                    Anim {
                                        type: Anim.FastSpatial
                                    }
                                }

                                Behavior on bottomLeftRadius {
                                    Anim {
                                        type: Anim.FastSpatial
                                    }
                                }

                                Behavior on bottomRightRadius {
                                    Anim {
                                        type: Anim.FastSpatial
                                    }
                                }

                                Behavior on scale {
                                    Anim {
                                        type: Anim.FastSpatial
                                    }
                                }

                                ColumnLayout {
                                    id: itemCol
                                    anchors.left: parent.left
                                    anchors.right: parent.right
                                    anchors.verticalCenter: parent.verticalCenter
                                    anchors.leftMargin: Tokens.padding.large
                                    anchors.rightMargin: Tokens.padding.medium
                                    spacing: Tokens.spacing.extraSmall

                                    RowLayout {
                                        Layout.fillWidth: true
                                        spacing: Tokens.spacing.small

                                        MaterialIcon {
                                            visible: noteItem.note.pinned === true
                                            text: "push_pin"
                                            fill: 1
                                            fontStyle: Tokens.font.icon.small
                                            color: noteItem.selected ? noteItem.fg : Colours.palette.primary
                                        }

                                        StyledText {
                                            Layout.fillWidth: true
                                            elide: Text.ElideRight
                                            textFormat: root.queryWords.length > 0 ? Text.StyledText : Text.PlainText
                                            text: root.queryWords.length > 0 ? root.mark(noteItem.note.title || Tr.tr("Untitled")) : (noteItem.note.title || Tr.tr("Untitled"))
                                            // Emphasized type marks the selected note.
                                            font: Tokens.font.body.builders.large.weight(noteItem.selected ? Font.DemiBold : Font.Normal).build()
                                            color: noteItem.fg
                                        }

                                        // The date and the delete button share a slot: the date at
                                        // rest, delete on hover or when selected.
                                        Item {
                                            implicitWidth: Math.max(stamp.implicitWidth, deleteIcon.implicitWidth)
                                            implicitHeight: Math.max(stamp.implicitHeight, deleteIcon.implicitHeight)

                                            StyledText {
                                                id: stamp

                                                anchors.right: parent.right
                                                anchors.verticalCenter: parent.verticalCenter
                                                text: root.stamp(noteItem.note.updated)
                                                font: Tokens.font.label.medium
                                                color: Colours.palette.onSurfaceVariant
                                                opacity: noteItem.active || noteItem.selected ? 0 : 1

                                                Behavior on opacity {
                                                    Anim {
                                                        type: Anim.FastEffects
                                                    }
                                                }
                                            }

                                            MaterialIcon {
                                                id: deleteIcon

                                                anchors.right: parent.right
                                                anchors.verticalCenter: parent.verticalCenter
                                                opacity: noteItem.active || noteItem.selected ? 1 : 0
                                                scale: opacity === 1 ? 1 : 0.6
                                                text: "close"
                                                fontStyle: Tokens.font.icon.medium
                                                color: deleteArea.containsMouse ? Colours.palette.error : noteItem.fgVariant

                                                Behavior on opacity {
                                                    Anim {
                                                        type: Anim.FastEffects
                                                    }
                                                }

                                                Behavior on scale {
                                                    Anim {
                                                        type: Anim.FastSpatial
                                                    }
                                                }

                                                Behavior on color {
                                                    CAnim {}
                                                }

                                                CustomMouseArea {
                                                    id: deleteArea
                                                    anchors.fill: parent
                                                    anchors.margins: -Tokens.padding.small
                                                    hoverEnabled: true
                                                    cursorShape: Qt.PointingHandCursor
                                                    onClicked: root.deleteNote(noteItem.noteIndex)
                                                }
                                            }
                                        }
                                    }

                                    StyledText {
                                        Layout.fillWidth: true
                                        elide: Text.ElideRight
                                        wrapMode: Text.WordWrap
                                        maximumLineCount: 2
                                        textFormat: root.queryWords.length > 0 ? Text.StyledText : Text.PlainText
                                        text: {
                                            if (root.queryWords.length === 0)
                                                return root.snippet(noteItem.note.body) || Tr.tr("No additional text");
                                            const t = root.searchSnippet(noteItem.note.body);
                                            return t ? root.mark(t) : Tr.tr("No additional text");
                                        }
                                        font: Tokens.font.body.small
                                        color: noteItem.fgVariant
                                    }
                                }

                                CustomMouseArea {
                                    id: itemArea
                                    anchors.fill: parent
                                    hoverEnabled: true
                                    cursorShape: Qt.PointingHandCursor
                                    z: -1
                                    onClicked: root.selectedIndex = noteItem.noteIndex
                                }
                            }
                        }

                        ColumnLayout {
                            Layout.fillWidth: true
                            Layout.topMargin: Tokens.spacing.extraLarge
                            visible: root.notes.length === 0
                            spacing: Tokens.spacing.small

                            MaterialIcon {
                                Layout.alignment: Qt.AlignHCenter
                                text: "note_add"
                                fontStyle: Tokens.font.icon.extraLarge
                                color: Colours.palette.onSurfaceVariant
                            }

                            StyledText {
                                Layout.fillWidth: true
                                horizontalAlignment: Text.AlignHCenter
                                wrapMode: Text.WordWrap
                                text: Tr.tr("No notes yet. Tap + to add one.")
                                font: Tokens.font.body.medium
                                color: Colours.palette.onSurfaceVariant
                            }
                        }

                        StyledText {
                            Layout.fillWidth: true
                            Layout.topMargin: Tokens.spacing.extraLarge
                            visible: root.notes.length > 0 && root.visibleIdx.length === 0
                            horizontalAlignment: Text.AlignHCenter
                            wrapMode: Text.WordWrap
                            text: Tr.tr("Nothing matches \u201c%1\u201d").arg(root.query)
                            font: Tokens.font.body.medium
                            color: Colours.palette.onSurfaceVariant
                        }
                    }
                }
            }

            // Primary FAB: 56dp, large corners, elevation 3 (4 on hover). Squares up when
            // pressed and the + turns a quarter on each new note.
            StyledRect {
                id: fab

                property bool shown: false
                property real spin: 0

                anchors.right: parent.right
                anchors.bottom: parent.bottom
                anchors.margins: Tokens.padding.large

                implicitWidth: 56
                implicitHeight: 56
                radius: fabArea.pressed ? Tokens.rounding.medium : Tokens.rounding.large
                color: Colours.palette.primary
                scale: !shown ? 0 : fabArea.pressed ? 0.92 : 1

                activeFocusOnTab: true
                Accessible.role: Accessible.Button
                Accessible.name: Tr.tr("New note")
                Keys.onReturnPressed: fabArea.activate()
                Keys.onSpacePressed: fabArea.activate()

                Component.onCompleted: shown = true

                Behavior on radius {
                    Anim {
                        type: Anim.FastSpatial
                    }
                }

                Behavior on scale {
                    Anim {
                        type: Anim.DefaultSpatial
                    }
                }

                Elevation {
                    anchors.fill: parent
                    radius: fab.radius
                    z: -1
                    level: fabArea.containsMouse ? 4 : 3
                }

                StateLayer {
                    id: fabArea

                    function activate(): void {
                        fab.spin += 90;
                        root.newNote();
                    }

                    color: Colours.palette.onPrimary
                    stateOpacity: fab.activeFocus ? 0.1 : containsMouse ? 0.08 : 0
                    onClicked: activate()
                }

                MaterialIcon {
                    anchors.centerIn: parent
                    text: "add"
                    fill: 1
                    rotation: fab.spin
                    color: Colours.palette.onPrimary
                    fontStyle: Tokens.font.icon.builders.large.weight(Font.DemiBold).build()

                    Behavior on rotation {
                        Anim {
                            type: Anim.DefaultSpatial
                        }
                    }
                }
            }
        }

        // ── Editor ───────────────────────────────────────────────────────────────
        StyledRect {
            Layout.fillWidth: true
            Layout.fillHeight: true

            radius: Tokens.rounding.extraLarge
            color: root.selectedNote && root.selectedNote.colour ? Qt.tint(Colours.tPalette.surfaceContainerLowest, Qt.alpha(root.containerOf(root.selectedNote.colour), 0.3)) : Colours.tPalette.surfaceContainerLowest

            Behavior on color {
                CAnim {}
            }

            ColumnLayout {
                id: editorCol

                transform: Translate {
                    id: editorShift
                }

                anchors.fill: parent
                anchors.margins: Tokens.padding.extraLarge
                spacing: Tokens.spacing.medium
                visible: root.selectedNote !== null

                property var trackedId: root.selectedNote ? root.selectedNote.id : null
                onTrackedIdChanged: {
                    switchAnim.restart();
                    overline.picking = false;
                }

                SequentialAnimation {
                    id: switchAnim

                    ParallelAnimation {
                        Anim {
                            target: editorCol
                            property: "opacity"
                            to: 0.35
                            type: Anim.FastEffects
                        }
                        Anim {
                            target: editorShift
                            property: "y"
                            to: Tokens.padding.medium
                            type: Anim.FastSpatial
                        }
                    }
                    ParallelAnimation {
                        Anim {
                            target: editorCol
                            property: "opacity"
                            to: 1
                            type: Anim.DefaultEffects
                        }
                        Anim {
                            target: editorShift
                            property: "y"
                            to: 0
                            type: Anim.DefaultSpatial
                        }
                    }
                }

                // Overline: when it was edited, then colour and pin controls.
                RowLayout {
                    id: overline

                    property bool picking: false

                    Layout.fillWidth: true
                    spacing: Tokens.spacing.extraSmall

                    StyledText {
                        Layout.fillWidth: true
                        elide: Text.ElideRight
                        text: root.selectedNote ? Tr.tr("Edited %1").arg(root.stamp(root.selectedNote.updated)) : ""
                        font: Tokens.font.label.builders.large.weight(Font.Bold).capitalisation(Font.AllUppercase).letterSpacing(1).build()
                        color: Colours.palette.tertiary
                    }

                    // Swatches slide out to the left of the palette button.
                    Row {
                        spacing: Tokens.spacing.extraSmall
                        visible: opacity > 0
                        opacity: overline.picking ? 1 : 0
                        scale: overline.picking ? 1 : 0.8
                        transformOrigin: Item.Right

                        Behavior on opacity {
                            Anim {
                                type: Anim.FastEffects
                            }
                        }

                        Behavior on scale {
                            Anim {
                                type: Anim.FastSpatial
                            }
                        }

                        Repeater {
                            model: root.noteColours

                            delegate: Item {
                                id: swatch

                                required property string modelData
                                readonly property bool current: root.selectedNote !== null && (root.selectedNote.colour || "") === modelData

                                implicitWidth: 28
                                implicitHeight: 28

                                StyledRect {
                                    anchors.centerIn: parent
                                    width: swatchArea.containsMouse ? 26 : 22
                                    height: width
                                    radius: swatch.current ? Tokens.rounding.small : width / 2
                                    color: root.accentOf(swatch.modelData)
                                    border.width: swatch.modelData && !swatch.current ? 0 : 2
                                    border.color: swatch.current ? Colours.palette.onSurface : Colours.palette.outline

                                    Behavior on width {
                                        Anim {
                                            type: Anim.FastSpatial
                                        }
                                    }

                                    Behavior on radius {
                                        Anim {
                                            type: Anim.FastSpatial
                                        }
                                    }

                                    MaterialIcon {
                                        anchors.centerIn: parent
                                        visible: swatch.modelData === ""
                                        text: "format_color_reset"
                                        fontStyle: Tokens.font.icon.small
                                        color: Colours.palette.onSurfaceVariant
                                    }
                                }

                                CustomMouseArea {
                                    id: swatchArea

                                    anchors.fill: parent
                                    hoverEnabled: true
                                    cursorShape: Qt.PointingHandCursor
                                    onClicked: {
                                        root.setField(root.selectedIndex, "colour", swatch.modelData);
                                        overline.picking = false;
                                    }
                                }
                            }
                        }
                    }

                    ToggleIcon {
                        icon: "palette"
                        on: overline.picking
                        onClicked: overline.picking = !overline.picking
                    }

                    ToggleIcon {
                        icon: "push_pin"
                        on: root.selectedNote !== null && root.selectedNote.pinned === true
                        onClicked: root.setField(root.selectedIndex, "pinned", !(root.selectedNote && root.selectedNote.pinned))
                    }
                }

                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: Tokens.spacing.small

                    TextInput {
                        id: titleField

                        Layout.fillWidth: true
                        clip: true
                        text: root.selectedNote ? root.selectedNote.title : ""
                        font: Tokens.font.headline.builders.large.weight(Font.DemiBold).build()
                        color: Colours.palette.onSurface
                        selectByMouse: true
                        selectionColor: Qt.alpha(Colours.palette.primary, 0.4)
                        selectedTextColor: color
                        renderType: TextInput.NativeRendering
                        onTextEdited: root.updateSelected("title", text)

                        Keys.onReturnPressed: bodyField.forceActiveFocus()

                        StyledText {
                            anchors.verticalCenter: parent.verticalCenter
                            visible: titleField.text.length === 0
                            text: Tr.tr("Title")
                            font: titleField.font
                            color: Colours.palette.onSurfaceVariant
                        }
                    }

                    // Editorial rule under the title. Grows to full width while the title has
                    // focus, so it doubles as the focus indicator. The wrapper has no implicit
                    // width, so the rule can't feed its own width back into the layout.
                    Item {
                        Layout.fillWidth: true
                        implicitHeight: Tokens.padding.extraSmall

                        StyledRect {
                            height: parent.height
                            width: titleField.activeFocus ? parent.width : Tokens.spacing.extraLarge * 2
                            radius: Tokens.rounding.full
                            color: titleField.activeFocus ? Colours.palette.primary : Colours.palette.outlineVariant

                            Behavior on width {
                                Anim {
                                    type: Anim.DefaultSpatial
                                }
                            }
                        }
                    }
                }

                StyledRect {
                    Layout.topMargin: Tokens.spacing.small
                    implicitWidth: toolRow.implicitWidth + Tokens.padding.small * 2
                    implicitHeight: toolRow.implicitHeight + Tokens.padding.extraSmall * 2
                    radius: Tokens.rounding.full
                    color: Colours.tPalette.surfaceContainer
                    Row {
                        id: toolRow

                        anchors.centerIn: parent
                        spacing: 0

                        FormatButton {
                            icon: "format_bold"
                            onClicked: bodyField.mdFormat("bold")
                        }

                        FormatButton {
                            icon: "format_italic"
                            onClicked: bodyField.mdFormat("italic")
                        }

                        FormatButton {
                            icon: "format_strikethrough"
                            onClicked: bodyField.mdFormat("strike")
                        }

                        FormatButton {
                            icon: "code"
                            onClicked: bodyField.mdFormat("code")
                        }

                        FormatButton {
                            icon: "title"
                            onClicked: bodyField.mdHeading()
                        }

                        FormatButton {
                            icon: "format_list_bulleted"
                            onClicked: bodyField.mdLines("bullet")
                        }

                        FormatButton {
                            icon: "format_list_numbered"
                            onClicked: bodyField.mdLines("numbered")
                        }

                        FormatButton {
                            icon: "checklist"
                            onClicked: bodyField.mdLines("task")
                        }

                        FormatButton {
                            icon: "format_quote"
                            onClicked: bodyField.mdLines("quote")
                        }

                        FormatButton {
                            icon: "link"
                            onClicked: bodyField.mdLink()
                        }
                    }
                }

                Flickable {
                    id: bodyFlick

                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    contentWidth: width
                    contentHeight: bodyField.implicitHeight
                    clip: true
                    boundsBehavior: Flickable.StopAtBounds

                    LiveEdit {
                        id: bodyField

                        width: parent.width
                        source: root.selectedNote ? root.selectedNote.body : ""
                        noteId: root.selectedNote ? root.selectedNote.id : null
                        dimColour: Colours.palette.outline
                        accentColour: Colours.palette.primary
                        codeColour: Colours.palette.surfaceContainerHigh
                        wrapMode: TextEdit.Wrap
                        font: Tokens.font.body.large
                        color: Colours.palette.onSurface
                        selectByMouse: true
                        selectionColor: Qt.alpha(Colours.palette.primary, 0.4)
                        selectedTextColor: color
                        renderType: TextEdit.NativeRendering
                        persistentSelection: true
                        highlightWords: root.queryWords
                        onEdited: text => root.updateSelected("body", text)

                        onCursorRectangleChanged: {
                            const r = cursorRectangle;
                            if (r.y < bodyFlick.contentY)
                                bodyFlick.contentY = r.y;
                            else if (r.y + r.height > bodyFlick.contentY + bodyFlick.height)
                                bodyFlick.contentY = r.y + r.height - bodyFlick.height;
                        }

                        StyledText {
                            anchors.left: parent.left
                            anchors.top: parent.top
                            visible: bodyField.length === 0
                            text: Tr.tr("Start writing...")
                            font: bodyField.font
                            color: Colours.palette.onSurfaceVariant
                        }
                    }
                }

                StyledText {
                    Layout.alignment: Qt.AlignRight
                    visible: root.selectedNote !== null
                    text: {
                        const n = root.selectedNote ? root.wordCount(root.selectedNote.body) : 0;
                        return n === 1 ? Tr.tr("1 word") : Tr.tr("%1 words").arg(n);
                    }
                    font: Tokens.font.label.medium
                    color: Colours.palette.onSurfaceVariant
                }
            }

            ColumnLayout {
                anchors.centerIn: parent
                spacing: Tokens.spacing.large
                visible: root.selectedNote === null

                // Decorative shape that slowly morphs between a circle and a turned
                // rounded square.
                StyledRect {
                    id: emptyShape

                    Layout.alignment: Qt.AlignHCenter
                    implicitWidth: 112
                    implicitHeight: 112
                    radius: width / 2
                    color: Colours.palette.secondaryContainer

                    SequentialAnimation {
                        loops: Animation.Infinite
                        running: root.selectedNote === null && root.visible

                        ParallelAnimation {
                            Anim {
                                target: emptyShape
                                property: "radius"
                                to: Tokens.rounding.extraLarge
                                type: Anim.SlowSpatial
                            }
                            Anim {
                                target: emptyShape
                                property: "rotation"
                                to: 45
                                type: Anim.SlowSpatial
                            }
                        }
                        PauseAnimation {
                            duration: Tokens.anim.durations.expressiveSlowEffects
                        }
                        ParallelAnimation {
                            Anim {
                                target: emptyShape
                                property: "radius"
                                to: emptyShape.width / 2
                                type: Anim.SlowSpatial
                            }
                            Anim {
                                target: emptyShape
                                property: "rotation"
                                to: 0
                                type: Anim.SlowSpatial
                            }
                        }
                        PauseAnimation {
                            duration: Tokens.anim.durations.expressiveSlowEffects
                        }
                    }

                    MaterialIcon {
                        anchors.centerIn: parent
                        // Counter-rotate so the glyph stays upright while the shape turns.
                        rotation: -emptyShape.rotation
                        text: "sticky_note_2"
                        fill: 1
                        fontStyle: Tokens.font.icon.builders.extraLarge.scale(1.5).build()
                        color: Colours.palette.onSecondaryContainer
                    }
                }

                StyledText {
                    Layout.alignment: Qt.AlignHCenter
                    text: Tr.tr("Select a note or create one")
                    font: Tokens.font.title.builders.medium.weight(Font.DemiBold).build()
                    color: Colours.palette.onSurface
                }

                StyledText {
                    Layout.alignment: Qt.AlignHCenter
                    text: Tr.tr("Your notes are saved as markdown files")
                    font: Tokens.font.body.medium
                    color: Colours.palette.onSurfaceVariant
                }
            }
        }
    }

    // Snackbar for undoing a delete. Slides up from the bottom edge.
    StyledRect {
        id: snackbar

        readonly property bool shown: root.pendingDelete !== null

        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottom: parent.bottom
        anchors.bottomMargin: shown ? Tokens.padding.large : -height
        z: 10
        visible: opacity > 0
        opacity: shown ? 1 : 0

        implicitWidth: snackRow.implicitWidth + Tokens.padding.large + Tokens.padding.small
        implicitHeight: 48
        radius: Tokens.rounding.medium
        color: Colours.palette.inverseSurface

        Behavior on anchors.bottomMargin {
            Anim {
                type: Anim.DefaultSpatial
            }
        }

        Behavior on opacity {
            Anim {
                type: Anim.FastEffects
            }
        }

        Elevation {
            anchors.fill: parent
            radius: snackbar.radius
            z: -1
            level: 3
        }

        RowLayout {
            id: snackRow

            anchors.left: parent.left
            anchors.leftMargin: Tokens.padding.large
            anchors.verticalCenter: parent.verticalCenter
            spacing: Tokens.spacing.large

            StyledText {
                text: Tr.tr("Note deleted")
                font: Tokens.font.body.medium
                color: Colours.palette.inverseOnSurface
            }

            Item {
                implicitWidth: undoLabel.implicitWidth + Tokens.padding.medium * 2
                implicitHeight: 36

                StateLayer {
                    radius: Tokens.rounding.full
                    color: Colours.palette.inversePrimary
                    onClicked: root.undoDelete()
                }

                StyledText {
                    id: undoLabel

                    anchors.centerIn: parent
                    text: Tr.tr("Undo")
                    font: Tokens.font.label.builders.large.weight(Font.DemiBold).build()
                    color: Colours.palette.inversePrimary
                }
            }
        }
    }

    // Round icon button that fills in and takes the primary colour while on.
    component ToggleIcon: Item {
        id: ti

        required property string icon
        property bool on: false

        signal clicked

        implicitWidth: 36
        implicitHeight: 36

        StyledRect {
            anchors.fill: parent
            radius: ti.on ? Tokens.rounding.medium : height / 2
            color: ti.on ? Colours.palette.primaryContainer : "transparent"

            Behavior on radius {
                Anim {
                    type: Anim.FastSpatial
                }
            }
        }

        StateLayer {
            radius: ti.on ? Tokens.rounding.medium : ti.height / 2
            color: ti.on ? Colours.palette.onPrimaryContainer : Colours.palette.onSurface
            onClicked: ti.clicked()
        }

        MaterialIcon {
            anchors.centerIn: parent
            text: ti.icon
            fill: ti.on ? 1 : 0
            color: ti.on ? Colours.palette.onPrimaryContainer : Colours.palette.onSurfaceVariant
            fontStyle: Tokens.font.icon.medium
        }
    }

    component FormatButton: Item {
        id: fb

        required property string icon

        signal clicked

        implicitWidth: 36
        implicitHeight: 36

        StateLayer {
            id: fbLayer

            // Squares up a little while pressed.
            radius: pressed ? Tokens.rounding.small : fb.height / 2
            color: Colours.palette.onSurface
            onClicked: fb.clicked()

            Behavior on radius {
                Anim {
                    type: Anim.FastSpatial
                }
            }
        }

        MaterialIcon {
            anchors.centerIn: parent
            text: fb.icon
            color: fbLayer.containsMouse ? Colours.palette.onSurface : Colours.palette.onSurfaceVariant
            fontStyle: Tokens.font.icon.medium
        }
    }

    // A TextEdit that keeps the note as plain markdown but shows it styled while you type:
    // markers stay visible but dimmed, bold looks bold, and so on.
    component LiveEdit: TextEdit {
        id: ed

        property string source
        property var noteId
        property color dimColour
        property color accentColour
        property color codeColour

        // Switches itself off if Qt's rich text doesn't round-trip the note exactly.
        property bool live: true

        property bool ready: false
        property bool busy: false
        property string current: ""
        property real lastEdit: 0
        property int lastPos: 0
        property var undoStack: []
        property var redoStack: []

        // Decorations drawn over hidden markers (bullets, checkboxes, quote bars, rules),
        // and which lines were shown raw in the last render.
        property var marks: []
        property int shownA: -1
        property int shownB: -1
        // Search words to highlight, and where they are in the note (capped).
        property var highlightWords: []
        readonly property var hits: {
            const out = [];
            const low = current.toLowerCase();
            for (const w of highlightWords) {
                let i = low.indexOf(w);
                while (i >= 0 && out.length < 200) {
                    out.push({
                        s: i,
                        e: i + w.length
                    });
                    i = low.indexOf(w, i + w.length);
                }
            }
            return out;
        }
        // Hanging indent for bullet and checkbox lines; the bullet dot sits in it.
        property real listIndent: 20

        signal edited(string text)

        // <pure>
        function runBefore(src, i, ch) {
            let n = 0;
            while (i - 1 - n >= 0 && src[i - 1 - n] === ch)
                n++;
            return n;
        }

        function runAfter(src, i, ch) {
            let n = 0;
            while (i + n < src.length && src[i + n] === ch)
                n++;
            return n;
        }

        // Adds or removes bold, italic, strikethrough or code around the selection.
        function toggleInline(src, s, e, kind) {
            const ch = {
                bold: "*",
                italic: "*",
                strike: "~",
                code: "`"
            }[kind];
            const len = {
                bold: 2,
                italic: 1,
                strike: 2,
                code: 1
            }[kind];
            const mark = ch.repeat(len);

            // Content between any markers the selection already includes.
            let a = s;
            let b = e;
            while (a < b && src[a] === ch)
                a++;
            while (b > a && src[b - 1] === ch)
                b--;
            if (a >= b && s !== e) {
                a = s;
                b = s;
            }

            const run = Math.min(runBefore(src, a, ch), runAfter(src, b, ch));
            const on = kind === "bold" ? run >= 2 : kind === "italic" ? run % 2 === 1 : run >= len;
            if (on)
                return {
                    src: src.slice(0, a - len) + src.slice(a, b) + src.slice(b + len),
                    s: a - len,
                    e: b - len
                };
            return {
                src: src.slice(0, a) + mark + src.slice(a, b) + mark + src.slice(b),
                s: a + len,
                e: b + len
            };
        }

        // Adds or removes a list or quote prefix on every line the selection touches.
        function toggleLines(src, s, e, kind) {
            const ls = s === 0 ? 0 : src.lastIndexOf("\n", s - 1) + 1;
            const endRef = e > s && src[e - 1] === "\n" ? e - 1 : e;
            let le = src.indexOf("\n", endRef);
            if (le < 0)
                le = src.length;
            const lines = src.slice(ls, le).split("\n");

            const any = /^(\s*)(?:[-*+]\s\[[ xX]\]\s|[-*+]\s|\d+[.)]\s)/;
            const own = {
                bullet: /^(\s*)[-*+]\s(?!\[[ xX]\]\s)/,
                task: /^(\s*)[-*+]\s\[[ xX]\]\s/,
                numbered: /^(\s*)\d+[.)]\s/,
                quote: /^(\s*)>\s?/
            }[kind];

            const filled = lines.filter(l => l.trim() !== "");
            const allOn = filled.length > 0 && filled.every(l => own.test(l));
            let n = 0;
            const out = lines.map(l => {
                if (l.trim() === "")
                    return l;
                if (allOn)
                    return l.replace(own, "$1");
                const indent = /^\s*/.exec(l)[0];
                const base = kind === "quote" ? l.slice(indent.length) : l.replace(any, "$1").slice(indent.length);
                n++;
                const prefix = kind === "bullet" ? "- " : kind === "task" ? "- [ ] " : kind === "numbered" ? n + ". " : "> ";
                return indent + prefix + base;
            });

            const joined = out.join("\n");
            const next = src.slice(0, ls) + joined + src.slice(le);
            if (s === e) {
                const pos = Math.max(ls, s + out[0].length - lines[0].length);
                return {
                    src: next,
                    s: pos,
                    e: pos
                };
            }
            return {
                src: next,
                s: ls,
                e: ls + joined.length
            };
        }

        // None, #, ##, ### on the line the caret is in.
        function cycleHeading(src, s, e) {
            const ls = s === 0 ? 0 : src.lastIndexOf("\n", s - 1) + 1;
            let le = src.indexOf("\n", ls);
            if (le < 0)
                le = src.length;
            const line = src.slice(ls, le);
            const m = /^(#{1,6})\s+/.exec(line);
            const level = m ? Math.min(m[1].length, 3) : 0;
            const next = (level + 1) % 4;
            const out = (next ? "#".repeat(next) + " " : "") + line.slice(m ? m[0].length : 0);
            const delta = out.length - line.length;
            return {
                src: src.slice(0, ls) + out + src.slice(le),
                s: Math.max(ls, s + delta),
                e: Math.max(ls, e + delta)
            };
        }

        // [selection](url) with "url" selected, or [text](url) with "text" selected.
        function makeLink(src, s, e) {
            const sel = src.slice(s, e);
            const label = sel || "text";
            const next = src.slice(0, s) + "[" + label + "](url)" + src.slice(e);
            if (sel)
                return {
                    src: next,
                    s: s + label.length + 3,
                    e: s + label.length + 6
                };
            return {
                src: next,
                s: s + 1,
                e: s + 5
            };
        }

        // Per-character style flags for one line.
        function styleLine(line, inFence) {
            const BOLD = 1, ITALIC = 2, STRIKE = 4, CODE = 8, DIM = 16, ACCENT = 32, HEAD = 64;
            const n = line.length;
            const f = new Array(n).fill(0);
            let level = 0;
            if (inFence) {
                f.fill(CODE);
                return {
                    f: f,
                    level: 0
                };
            }

            let start = 0;
            let m;
            if ((m = /^(#{1,6})(\s+)/.exec(line))) {
                level = Math.min(m[1].length, 3);
                start = m[0].length;
                for (let i = 0; i < n; i++)
                    f[i] = i < start ? DIM | HEAD : HEAD;
            } else if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(line)) {
                f.fill(DIM);
                return {
                    f: f,
                    level: 0
                };
            } else {
                if ((m = /^(\s*>+\s?)/.exec(line))) {
                    for (let i = 0; i < m[0].length; i++)
                        f[i] = DIM;
                    start = m[0].length;
                }
                const l = /^(\s*)([-*+]|\d+[.)])(\s+)(\[[ xX]\]\s+)?/.exec(line.slice(start));
                if (l) {
                    const a = start + l[1].length;
                    for (let i = a; i < a + l[2].length; i++)
                        f[i] = ACCENT;
                    if (l[4]) {
                        const c = a + l[2].length + l[3].length;
                        for (let i = c; i < c + 3; i++)
                            f[i] = ACCENT;
                    }
                    start += l[0].length;
                }
            }

            // Inline styles. Consumed characters are masked so later patterns skip them.
            let work = line.slice(0, start).replace(/[\s\S]/g, "\u0001") + line.slice(start);
            const mask = (a, b) => {
                work = work.slice(0, a) + "\u0001".repeat(b - a) + work.slice(b);
            };
            const flag = (a, b, v) => {
                for (let i = a; i < b; i++)
                    f[i] |= v;
            };
            const wordChar = i => i >= 0 && i < n && /\w/.test(line[i]);
            let r;

            const code = /`([^`]+)`/g;
            while ((r = code.exec(work))) {
                const a = r.index, b = a + r[0].length;
                flag(a, b, CODE);
                flag(a, a + 1, DIM);
                flag(b - 1, b, DIM);
                mask(a, b);
            }

            const bold = /(\*\*|__)(\S(?:.*?\S)?)\1/g;
            while ((r = bold.exec(work))) {
                const a = r.index, len = r[1].length, b = a + r[0].length;
                if (r[1] === "__" && (wordChar(a - 1) || wordChar(b)))
                    continue;
                flag(a, a + len, DIM);
                flag(b - len, b, DIM);
                flag(a + len, b - len, BOLD);
                mask(a, a + len);
                mask(b - len, b);
            }

            const strike = /~~(\S(?:.*?\S)?)~~/g;
            while ((r = strike.exec(work))) {
                const a = r.index, b = a + r[0].length;
                flag(a, a + 2, DIM);
                flag(b - 2, b, DIM);
                flag(a + 2, b - 2, STRIKE);
                mask(a, a + 2);
                mask(b - 2, b);
            }

            const star = /\*([^\s*](?:[^*]*[^\s*])?)\*/g;
            while ((r = star.exec(work))) {
                const a = r.index, b = a + r[0].length;
                flag(a, a + 1, DIM);
                flag(b - 1, b, DIM);
                flag(a + 1, b - 1, ITALIC);
            }

            const under = /_([^\s_](?:[^_]*[^\s_])?)_/g;
            while ((r = under.exec(work))) {
                const a = r.index, b = a + r[0].length;
                if (wordChar(a - 1) || wordChar(b))
                    continue;
                flag(a, a + 1, DIM);
                flag(b - 1, b, DIM);
                flag(a + 1, b - 1, ITALIC);
            }

            return {
                f: f,
                level: level
            };
        }

        // Turns a line and its flags into rich text runs.
        function runs(line, f, level, col) {
            const BOLD = 1, ITALIC = 2, STRIKE = 4, CODE = 8, DIM = 16, ACCENT = 32, HEAD = 64, HIDE = 128, GHOST = 256, MUTED = 512;
            const esc = s => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
            const size = level === 1 ? "x-large" : level === 2 ? "large" : "";
            let out = "";
            let i = 0;
            while (i < line.length) {
                let j = i + 1;
                while (j < line.length && f[j] === f[i])
                    j++;
                const fl = f[i];
                let css = [];
                if (fl & HIDE) {
                    // Still in the document so positions line up, just not visible.
                    css = ["font-size:1px", "color:transparent"];
                } else {
                    let colour = "";
                    if (fl & CODE)
                        css.push("font-family:monospace", "background-color:" + col.codeBg);
                    if (fl & ACCENT) {
                        colour = col.accent;
                        css.push("font-weight:600");
                    }
                    if (fl & (DIM | MUTED))
                        colour = col.dim;
                    if (fl & GHOST)
                        colour = "transparent";
                    if (colour)
                        css.push("color:" + colour);
                    if (fl & (BOLD | HEAD))
                        css.push("font-weight:700");
                    if (fl & ITALIC)
                        css.push("font-style:italic");
                    if (fl & STRIKE)
                        css.push("text-decoration: line-through");
                    if ((fl & HEAD) && size)
                        css.push("font-size:" + size);
                }
                const text = esc(line.slice(i, j));
                out += css.length ? '<span style="' + css.join("; ") + '">' + text + "</span>" : text;
                i = j;
            }
            return out;
        }

        // Live preview for lines the cursor isn't on: markers are hidden, and bullets,
        // checkboxes, quotes and rules get drawn over their (invisible) source characters.
        // Returns those decorations as offsets into the line.
        function decorate(line, f) {
            const STRIKE = 4, DIM = 16, HIDE = 128, GHOST = 256, MUTED = 512;
            const marks = [];

            if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(line)) {
                f.fill(GHOST);
                marks.push({
                    kind: "rule",
                    at: 0
                });
                return marks;
            }

            // Dimmed characters are the syntax markers. Leave the line alone if that's all it is.
            const g = f.map(v => (v & DIM) ? HIDE : v);
            if (g.every(v => v === HIDE))
                return marks;
            for (let i = 0; i < f.length; i++)
                f[i] = g[i];

            let start = 0;
            let m;
            if ((m = /^(\s*)(>+\s?)/.exec(line))) {
                // Keep the quote marker's width so the bar has room.
                for (let i = m[1].length; i < m[0].length; i++)
                    f[i] = GHOST;
                marks.push({
                    kind: "quote",
                    at: m[1].length,
                    end: line.length
                });
                start = m[0].length;
            }

            const l = /^(\s*)([-*+])(\s+)(\[([ xX])\]\s+)?/.exec(line.slice(start));
            if (l) {
                const a = start + l[1].length;
                if (l[4]) {
                    const c = a + l[2].length + l[3].length;
                    for (let i = a; i < c; i++)
                        f[i] = HIDE;
                    for (let i = c; i < c + 3; i++)
                        f[i] = GHOST;
                    const done = l[5] !== " ";
                    if (done) {
                        for (let i = start + l[0].length; i < line.length; i++)
                            if (f[i] !== HIDE)
                                f[i] |= STRIKE | MUTED;
                    }
                    marks.push({
                        kind: done ? "done" : "todo",
                        at: c
                    });
                } else {
                    // Hide "- " entirely; the dot is drawn in the paragraph's indent,
                    // lined up with the first word.
                    const c = a + l[2].length + l[3].length;
                    if (c < line.length) {
                        for (let i = a; i < c; i++)
                            f[i] = HIDE;
                        marks.push({
                            kind: "bullet",
                            at: c
                        });
                    }
                }
            }
            return marks;
        }

        // Which line a position falls on.
        function lineAt(src, pos) {
            let n = 0;
            for (let i = 0; i < pos && i < src.length; i++)
                if (src[i] === "\n")
                    n++;
            return n;
        }

        // The whole note as rich text. Every source character stays exactly one character,
        // so positions in the editor are positions in the markdown. Lines activeA..activeB
        // are shown raw; the rest get the live preview treatment.
        function htmlFor(src, col, activeA, activeB) {
            const margins = "margin-top:0px; margin-bottom:0px; margin-left:0px; margin-right:0px; -qt-block-indent:0; text-indent:0px;";
            let out = '<html><head><meta name="qrichtext" content="1" /><style type="text/css">p, li { white-space: pre-wrap; }</style></head><body>';
            const marks = [];
            let fence = false;
            let off = 0;
            let idx = 0;
            for (const line of src.split("\n")) {
                if (line === "") {
                    out += '<p style="-qt-paragraph-type:empty; ' + margins + '"><br /></p>';
                } else {
                    let st;
                    const fenceLine = /^\s*```/.test(line);
                    if (fenceLine) {
                        st = {
                            f: new Array(line.length).fill(16),
                            level: 0
                        };
                    } else {
                        st = styleLine(line, fence);
                        if (!fence && (idx < activeA || idx > activeB)) {
                            for (const mk of decorate(line, st.f))
                                marks.push({
                                    kind: mk.kind,
                                    pos: off + mk.at,
                                    end: off + (mk.end !== undefined ? mk.end : mk.at)
                                });
                        }
                    }
                    if (fenceLine)
                        fence = !fence;
                    // Bullet and checkbox lines get a hanging indent, raw or not, so wrapped
                    // lines line up and the text barely moves when the cursor lands on it.
                    const listy = !fence && !fenceLine && /^\s*(>+\s?)?\s*[-*+]\s+/.test(line);
                    const pm = listy ? margins.replace("margin-left:0px", "margin-left:" + col.indent + "px") : margins;
                    out += '<p style="' + pm + '">' + runs(line, st.f, st.level, col) + "</p>";
                }
                off += line.length + 1;
                idx++;
            }
            return {
                html: out + "</body></html>",
                marks: marks
            };
        }
        // </pure>

        function hex(c) {
            if (!c)
                return "#808080";
            const p = v => Math.round(v * 255).toString(16).padStart(2, "0");
            return "#" + p(c.r) + p(c.g) + p(c.b);
        }

        function plain() {
            if (!live)
                return text;
            return getText(0, length).replace(/[\u2028\u2029]/g, "\n");
        }

        // Shows src, styled, with the selection from..to.
        function render(src, from, to) {
            busy = true;
            // The cursor's lines (none if the editor isn't focused) are shown raw.
            const la = activeFocus ? lineAt(src, Math.min(from, to)) : -1;
            const lb = activeFocus ? lineAt(src, Math.max(from, to)) : -1;
            shownA = la;
            shownB = lb;
            marks = [];
            if (live) {
                const out = htmlFor(src, {
                    dim: hex(dimColour),
                    accent: hex(accentColour),
                    codeBg: hex(codeColour),
                    indent: listIndent
                }, la, lb);
                text = out.html;
                const back = plain();
                if (back !== src) {
                    let at = 0;
                    while (at < src.length && src[at] === back[at])
                        at++;
                    console.warn(`NotesTab: styled editing switched off, rich text changed the note (first difference at ${at}, lengths ${src.length} vs ${back.length})`);
                    live = false;
                } else {
                    marks = out.marks;
                }
            }
            if (!live)
                text = src;
            const a = Math.min(from, length);
            const b = Math.min(to, length);
            if (a === b)
                cursorPosition = a;
            else
                select(a, b);
            busy = false;
        }

        function load(src) {
            if (!ready)
                return;
            current = src;
            undoStack = [];
            redoStack = [];
            lastEdit = 0;
            render(src, 0, 0);
            lastPos = 0;
        }

        // Called after every change the user makes.
        function sync() {
            if (!ready || busy || inputMethodComposing)
                return;
            const src = plain();
            if (src === current)
                return;
            if (undoStack.length === 0 || Date.now() - lastEdit > 700) {
                undoStack.push({
                    src: current,
                    pos: lastPos
                });
                if (undoStack.length > 200)
                    undoStack.shift();
            }
            redoStack = [];
            lastEdit = Date.now();
            current = src;
            edited(src);
            if (live)
                regen.restart();
            lastPos = cursorPosition;
        }

        // Restyles after typing. Runs just after the keystroke so Qt has finished with it.
        function regenerate() {
            if (!live || busy || inputMethodComposing)
                return;
            if (plain() !== current) {
                sync();
                return;
            }
            render(current, cursorPosition, cursorPosition);
            lastPos = cursorPosition;
        }

        // Applies a toolbar change as one undo step.
        function commit(r, keepFocus) {
            undoStack.push({
                src: current,
                pos: lastPos
            });
            if (undoStack.length > 200)
                undoStack.shift();
            redoStack = [];
            lastEdit = 0;
            current = r.src;
            edited(r.src);
            render(r.src, r.s, r.e);
            lastPos = r.e;
            if (!keepFocus)
                forceActiveFocus();
        }

        function restore(snap) {
            current = snap.src;
            edited(snap.src);
            render(snap.src, snap.pos, snap.pos);
            lastPos = snap.pos;
            lastEdit = 0;
        }

        function undoEdit() {
            if (undoStack.length === 0)
                return;
            const snap = undoStack.pop();
            redoStack.push({
                src: current,
                pos: cursorPosition
            });
            restore(snap);
        }

        function redoEdit() {
            if (redoStack.length === 0)
                return;
            const snap = redoStack.pop();
            undoStack.push({
                src: current,
                pos: cursorPosition
            });
            restore(snap);
        }

        function mdFormat(kind) {
            commit(toggleInline(current, selectionStart, selectionEnd, kind));
        }

        function mdLines(kind) {
            commit(toggleLines(current, selectionStart, selectionEnd, kind));
        }

        function mdHeading() {
            commit(cycleHeading(current, selectionStart, selectionEnd));
        }

        function mdLink() {
            commit(makeLink(current, selectionStart, selectionEnd));
        }

        // Ticks or unticks the checkbox whose "[" is at pos.
        function toggleTask(pos) {
            const ch = current[pos + 1];
            const src = current.slice(0, pos + 1) + (ch === " " ? "x" : " ") + current.slice(pos + 2);
            commit({
                src: src,
                s: selectionStart,
                e: selectionEnd
            }, true);
        }

        // Re-renders when the cursor moves to another line, so the old line goes back to
        // preview and the new one shows its markers. Skipped mid-selection so dragging and
        // shift-selecting aren't interrupted.
        function checkLines() {
            if (!ready || !live || busy || inputMethodComposing || selectionStart !== selectionEnd)
                return;
            if (plain() !== current)
                return;
            const l = activeFocus ? lineAt(current, cursorPosition) : -1;
            if (l === shownA && l === shownB)
                return;
            render(current, cursorPosition, cursorPosition);
            lastPos = cursorPosition;
        }

        textFormat: live ? TextEdit.RichText : TextEdit.PlainText

        onTextChanged: sync()
        onInputMethodComposingChanged: {
            if (!inputMethodComposing)
                sync();
        }
        onSourceChanged: {
            if (ready && source !== current)
                load(source);
        }
        onNoteIdChanged: load(source)
        onCursorPositionChanged: lineCheck.restart()
        onSelectionEndChanged: lineCheck.restart()
        onActiveFocusChanged: lineCheck.restart()

        Component.onCompleted: {
            ready = true;
            load(source);
        }

        Keys.onPressed: event => {
            if (!(event.modifiers & Qt.ControlModifier))
                return;
            if (event.key === Qt.Key_Z) {
                event.accepted = true;
                if (event.modifiers & Qt.ShiftModifier)
                    redoEdit();
                else
                    undoEdit();
            } else if (event.key === Qt.Key_Y) {
                event.accepted = true;
                redoEdit();
            } else if (event.key === Qt.Key_B) {
                event.accepted = true;
                mdFormat("bold");
            } else if (event.key === Qt.Key_I) {
                event.accepted = true;
                mdFormat("italic");
            }
        }

        Timer {
            id: regen

            interval: 0
            onTriggered: ed.regenerate()
        }

        Timer {
            id: lineCheck

            interval: 0
            onTriggered: ed.checkLines()
        }

        // Search highlights, drawn as a tint over the matched text. Re-measured after every
        // render too, since revealing or hiding markers moves text sideways.
        Repeater {
            model: ed.hits

            delegate: Rectangle {
                required property var modelData

                readonly property rect a: {
                    ed.width;
                    ed.contentHeight;
                    ed.marks;
                    return ed.positionToRectangle(modelData.s);
                }
                readonly property rect b: {
                    ed.width;
                    ed.contentHeight;
                    ed.marks;
                    return ed.positionToRectangle(modelData.e);
                }

                visible: a.y === b.y && b.x > a.x
                x: a.x
                y: a.y
                width: b.x - a.x
                height: a.height
                radius: 3
                color: Qt.alpha(ed.accentColour, 0.28)
            }
        }

        Repeater {
            model: ed.marks

            delegate: Item {
                id: mk

                required property var modelData

                readonly property string kind: modelData.kind
                readonly property int span: kind === "todo" || kind === "done" ? 3 : 0
                // Re-measured whenever the editor reflows.
                readonly property rect r: {
                    ed.width;
                    ed.contentHeight;
                    return ed.positionToRectangle(modelData.pos);
                }
                readonly property rect rSpan: {
                    ed.width;
                    ed.contentHeight;
                    return ed.positionToRectangle(modelData.pos + span);
                }
                readonly property rect rEnd: {
                    ed.width;
                    ed.contentHeight;
                    return ed.positionToRectangle(modelData.end);
                }

                x: kind === "rule" ? 0 : kind === "bullet" ? r.x - ed.listIndent : r.x
                y: r.y
                width: kind === "rule" ? ed.width : kind === "quote" ? 3 : kind === "bullet" ? ed.listIndent : Math.max(rSpan.x - r.x, r.height)
                height: kind === "quote" ? rEnd.y + rEnd.height - r.y : r.height

                Rectangle {
                    visible: mk.kind === "bullet"
                    anchors.centerIn: parent
                    width: 6
                    height: 6
                    radius: 3
                    color: ed.accentColour
                }

                Rectangle {
                    visible: mk.kind === "quote"
                    anchors.fill: parent
                    radius: width / 2
                    color: ed.dimColour
                }

                Rectangle {
                    visible: mk.kind === "rule"
                    anchors.verticalCenter: parent.verticalCenter
                    width: parent.width
                    height: 1
                    color: ed.dimColour
                }

                MaterialIcon {
                    visible: mk.kind === "todo" || mk.kind === "done"
                    anchors.centerIn: parent
                    text: mk.kind === "done" ? "check_box" : "check_box_outline_blank"
                    fill: mk.kind === "done" ? 1 : 0
                    color: ed.accentColour
                    fontStyle: Tokens.font.icon.small

                    CustomMouseArea {
                        anchors.fill: parent
                        anchors.margins: -Tokens.padding.extraSmall
                        cursorShape: Qt.PointingHandCursor
                        onClicked: ed.toggleTask(mk.modelData.pos)
                    }
                }
            }
        }
    }
}

