pragma Singleton

import QtQuick
import Quickshell
import Quickshell.Io
import qs.utils

Singleton {
    id: root

    readonly property string configPath: `${Paths.config}/shimeji.json`
    property bool loaded: false
    property bool enabled: true
    property bool autoHide: true
    property bool hideDuringGameMode: true
    property real scale: 1.0
    property int count: 1
    property string character: "pusheen"
    property var excludedScreens: []
    // Optional per-monitor overrides, keyed by the Hyprland monitor name.
    // Supported keys: autoHide, scale, path.
    property var screenSettings: ({})
    property var characters: [{
        id: "pusheen",
        name: "Pusheen",
        path: "root:/assets/shimeji/pusheen/"
    }]

    readonly property var activeCharacter: characters.find(c => c.id === character) ?? characters[0] ?? null
    readonly property string activePath: activeCharacter?.path ?? ""
    readonly property string activeName: activeCharacter?.name ?? character

    function screenOverride(screenName: string): var {
        return screenSettings[screenName] ?? ({})
    }

    function autoHideFor(screenName: string): bool {
        const value = screenOverride(screenName).autoHide;
        return typeof value === "boolean" ? value : autoHide;
    }

    function scaleFor(screenName: string): real {
        const value = Number(screenOverride(screenName).scale);
        return Number.isFinite(value) ? Math.max(0.25, Math.min(4, value)) : scale;
    }

    function pathFor(screenName: string): string {
        const value = screenOverride(screenName).path;
        return typeof value === "string" && value.length > 0 ? value : activePath;
    }

    function save(): void {
        if (!loaded)
            return;

        storage.setText(JSON.stringify({
            enabled: enabled,
            autoHide: autoHide,
            hideDuringGameMode: hideDuringGameMode,
            scale: scale,
            count: count,
            character: character,
            excludedScreens: excludedScreens,
            screenSettings: screenSettings,
            characters: characters
        }, null, 4));
    }

    function applyConfig(data: var): void {
        if (typeof data !== "object" || data === null || Array.isArray(data))
            throw new Error("Shimeji config must be a JSON object");

        if (typeof data.enabled === "boolean") enabled = data.enabled;
        if (typeof data.autoHide === "boolean") autoHide = data.autoHide;
        if (typeof data.hideDuringGameMode === "boolean") hideDuringGameMode = data.hideDuringGameMode;
        if (Number.isFinite(Number(data.scale))) scale = Math.max(0.5, Math.min(2.0, Number(data.scale)));
        if (Number.isFinite(Number(data.count))) count = Math.max(1, Math.min(9999, Math.round(Number(data.count))));
        if (typeof data.character === "string") character = data.character;
        if (Array.isArray(data.excludedScreens)) excludedScreens = data.excludedScreens.filter(v => typeof v === "string");
        if (typeof data.screenSettings === "object" && data.screenSettings !== null && !Array.isArray(data.screenSettings)) screenSettings = data.screenSettings;
        if (Array.isArray(data.characters) && data.characters.length > 0) {
            const packs = data.characters.filter(c => c && typeof c.id === "string" && typeof c.path === "string");
            if (packs.length > 0)
                characters = packs;
        }

        if (characters.length > 0 && !characters.some(c => c.id === character))
            character = characters[0].id;
    }

    FileView {
        id: storage
        path: root.configPath
        printErrors: false

        onLoaded: {
            try {
                root.applyConfig(JSON.parse(text()));
            } catch (error) {
                console.warn("[Shimeji] Invalid configuration:", error);
            }
            root.loaded = true;
        }

        onLoadFailed: error => {
            root.loaded = true;
            if (error === FileViewError.FileNotFound) {
                Qt.callLater(() => root.save());
            } else {
                console.warn("[Shimeji] Unable to load configuration:", error);
            }
        }
    }
}
