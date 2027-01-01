
local vars = require("variables")

local locked = { locked = true }

local function bind(key, command, flags)
    hl.bind(key, hl.dsp.exec_cmd(command), flags)
end

-- Sleep
bind(vars.kbSleep, vars.sleepGestureCmd, locked)


-- Clipboard and Emoji
bind(vars.kbClipboard, "pkill -x fuzzel || clipboard-picker copy")
bind(vars.kbClipboardDel, "pkill -x fuzzel || clipboard-picker delete")
bind(vars.kbEmoji, "pkill -x fuzzel || emoji-picker")

bind(
    vars.kbClipboardPasteLatest,
    'sleep 0.5s && ydotool type -d 1 "$(cliphist list | head -1 | cliphist decode)"',
    locked
)


-- ========= Custom Shortcuts ===========
--
--workspace quick starters
bind("SUPER + ALT + I", "/home/ciel/.config/hypr/launch_workspace1.fish")
bind("SUPER + ALT + O", "/home/ciel/.config/hypr/launch_workspace2.fish")

--skwd wall launcher
bind("ALT + SPACE", "skwd-wall-v2")

--sklauncher, removed for now
bind("SUPER + ALT + M", "/usr/lib/jvm/java-21-openjdk/bin/java -jar /home/ciel/.local/share/sklauncher/sklauncher.jar")

--kill
bind("SUPER + D", "hyprctl kill")

-- Waifuland toggle
bind(
    "CTRL + SUPER + ALT + P",
    "pkill -x waifuland || /home/ciel/waifuland/./build/bin/waifuland --models_dir /home/ciel/waifuland/models"
)

--rzi battle loop
--bind("SUPER + ALT + B", "/home/ciel/.local/bin/battle-toggle")

-- shutdown
bind("SUPER + ALT + END", "shutdown -h now")

-- Cursor magnification: hold SUPER + ALT

local start = hl.dsp.exec_cmd("~/.local/bin/cursor-magnify-loop")
local stop = hl.dsp.exec_cmd("pkill -f '[c]ursor-magnify-loop'")

-- Start when either modifier is pressed second
hl.bind("SUPER + ALT_L", start, { repeating = false })

-- Stop when ALT is released
hl.bind("ALT + ALT_L", stop, { release = true })

