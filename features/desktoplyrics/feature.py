from __future__ import annotations

from pathlib import Path

from uriel.core.integration import IntegrationContext
from uriel.core.nexus import register_background_page

FEATURE_ID = "desktoplyrics"
PLUGIN_META = {
    "name": "Desktop lyrics",
    "version": "0.1.0",
    "description": "Desktop lyrics display and Nexus settings, using a feature-owned QML settings singleton.",
    "requires_build": False,
    "config_paths": [],
}

_FEATURE_DIR = Path(__file__).resolve().parent
_PAYLOAD = _FEATURE_DIR / "payload"
_BACKGROUND_ANCHOR = '            Visualiser {\n                anchors.fill: parent\n                screen: win.modelData\n                wallpaper: wallpaper\n            }'
_BACKGROUND_BODY = '\n\n            Loader {\n                id: desktopLyricsLoader\n                asynchronous: true\n                active: DesktopLyricsConfig.enabled\n                z: 3\n                anchors.horizontalCenter: parent.horizontalCenter\n                anchors.bottom: parent.bottom\n                anchors.bottomMargin: Tokens.padding.large * 2\n                sourceComponent: DesktopLyrics {\n                    screen: win.modelData\n                    wallpaper: behindClock\n                    absX: desktopLyricsLoader.x\n                    absY: desktopLyricsLoader.y\n                }\n            }'


def _payload_files() -> list[tuple[Path, str]]:
    if not _PAYLOAD.is_dir():
        raise RuntimeError(f"Missing {FEATURE_ID} payload: {_PAYLOAD}")
    files: list[tuple[Path, str]] = []
    for source in sorted(_PAYLOAD.rglob("*")):
        if source.is_symlink():
            raise RuntimeError(f"Symlinks are not allowed in feature payload: {source}")
        if source.is_file():
            files.append((source, source.relative_to(_PAYLOAD).as_posix()))
    if not files:
        raise RuntimeError("Empty desktop lyrics payload")
    return files


def install(workspace: Path, *, state_home: Path | None = None) -> bool:
    workspace = workspace.resolve(strict=True)
    if not workspace.is_dir() or not (workspace / "shell.qml").is_file():
        raise RuntimeError(f"Not a Caelestia workspace: {workspace}")
    required = [
        "modules/background/Background.qml",
        "modules/nexus/PageRegistry.qml",
        "modules/nexus/PageCompRegistry.qml",
        "services/Players.qml",
    ]
    missing = [rel for rel in required if not (workspace / rel).is_file()]
    if missing:
        raise RuntimeError("Unsupported Caelestia workspace; missing: " + ", ".join(missing))
    background = (workspace / "modules/background/Background.qml").read_text(encoding="utf-8")
    if background.count(_BACKGROUND_ANCHOR) != 1:
        raise RuntimeError("Upstream Background.qml compatibility check failed: expected one Visualiser anchor")
    # Fail early if the upstream Lyrics service API or Players metadata contract has changed.
    players = (workspace / "services/Players.qml").read_text(encoding="utf-8")
    if "property var active" not in players and "property MprisPlayer active" not in players:
        if "active:" not in players:
            raise RuntimeError("Unsupported Players.qml: active player property not found")

    ctx = IntegrationContext(workspace, FEATURE_ID, state_home=state_home)
    for source, rel_dest in _payload_files():
        ctx.add_file(source, rel_dest)
    register_background_page(
        ctx, workspace,
        feature_id=FEATURE_ID,
        component="DesktopLyricsPage",
        icon="lyrics",
        title='qsTr("Desktop lyrics")',
        subtext='DesktopLyricsConfig.enabled ? qsTr("Enabled") : qsTr("Disabled")',
        qml_import="import qs.modules.background",
    )
    ctx.add_block(
        "modules/background/Background.qml",
        key="desktoplyrics-loader",
        anchor=_BACKGROUND_ANCHOR,
        body=_BACKGROUND_BODY,
        position="after",
        comment="//",
    )
    ctx.install()
    return True


def verify(workspace: Path, *, state_home: Path | None = None) -> None:
    IntegrationContext(workspace.resolve(), FEATURE_ID, state_home=state_home).verify()


def remove(workspace: Path, *, state_home: Path | None = None) -> None:
    IntegrationContext(workspace.resolve(), FEATURE_ID, state_home=state_home).remove()


uninstall = remove
