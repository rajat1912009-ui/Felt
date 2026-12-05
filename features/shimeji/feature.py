from __future__ import annotations

from pathlib import Path

from uriel.core.integration import IntegrationContext
from uriel.core.nexus import register_background_page


FEATURE_ID = "shimeji"
PAYLOAD_ROOT = Path(__file__).resolve().parent / "payload"
ASSETS_ROOT = PAYLOAD_ROOT / "assets"

PLUGIN_META = {
    "name": "Shimeji",
    "version": "0.1.0",
    "description": "Desktop pets overlay and Nexus settings page",
    "requires_build": False,
    "config_paths": ["~/.config/caelestia/shimeji.json"],
}

UPSTREAM_FILES = (
    "shell.qml",
    "modules/nexus/PageRegistry.qml",
    "modules/nexus/PageCompRegistry.qml",
    "components/containers/StyledWindow.qml",
    "services/ShellState.qml",
    "services/Hypr.qml",
    "utils/Paths.qml",
    "utils/Strings.qml",
    "modules/nexus/common/PageBase.qml",
    "modules/nexus/common/ToggleRow.qml",
    "modules/nexus/common/SliderRow.qml",
    "modules/nexus/common/StepperRow.qml",
)


def _asset_payload_files() -> tuple[str, ...]:
    if not ASSETS_ROOT.is_dir():
        return ()
    return tuple(
        path.relative_to(PAYLOAD_ROOT).as_posix()
        for path in sorted(ASSETS_ROOT.rglob("*"))
        if path.is_file()
    )


def _all_payload_files() -> tuple[str, ...]:
    return (
        "modules/shimeji/qmldir",
        "modules/shimeji/Shimeji.qml",
        "modules/shimeji/ShimejiConfig.qml",
        "modules/shimeji/ShimejiSprite.qml",
        "modules/nexus/pages/background/ShimejiPage.qml",
        *_asset_payload_files(),
    )


def _check_payload(payload_files: tuple[str, ...]) -> list[str]:
    return [
        relative
        for relative in payload_files
        if not (PAYLOAD_ROOT / relative).is_file()
        or (PAYLOAD_ROOT / relative).stat().st_size == 0
    ]


def _check_upstream(workspace: Path) -> list[str]:
    return [
        relative
        for relative in UPSTREAM_FILES
        if not (workspace / relative).is_file()
    ]


def install(workspace: Path, *, state_home: Path | None = None) -> bool:
    """Install Shimeji QML files, assets, and Nexus settings page."""
    workspace = workspace.resolve()
    payload_files = _all_payload_files()

    missing_payload = _check_payload(payload_files)
    if missing_payload:
        print("[shimeji] Payload incomplete. Nothing was installed.")
        for relative in missing_payload:
            print(f"  Missing: {relative}")
        return False

    if not workspace.is_dir():
        raise FileNotFoundError(f"Workspace does not exist: {workspace}")

    missing_upstream = _check_upstream(workspace)
    if missing_upstream:
        raise RuntimeError(
            "This Caelestia workspace is missing required interfaces:\n"
            + "\n".join(f"  {path}" for path in missing_upstream)
        )

    ctx = IntegrationContext(workspace, FEATURE_ID, state_home=state_home)

    for relative in payload_files:
        ctx.add_file(PAYLOAD_ROOT / relative, relative)

    ctx.add_block(
        "shell.qml",
        key="shell.shimeji-module-import",
        anchor="import qs.modules.background\n",
        body="import qs.modules.shimeji\n",
        position="after",
        comment="//",
    )

    ctx.add_block(
        "shell.qml",
        key="shell.shimeji-utils-import",
        anchor="import qs.services\n",
        body="import qs.utils\n",
        position="after",
        comment="//",
    )

    ctx.add_block(
        "shell.qml",
        key="shell.shimeji-host",
        anchor=(
            "    Lock {\n"
            "        id: lock\n"
            "    }\n"
        ),
        body=(
            "    Variants {\n"
            "        model: Quickshell.screens.filter(s => "
            "ShimejiConfig.loaded && ShimejiConfig.enabled && "
            "!Strings.testRegexList(ShimejiConfig.excludedScreens, s.name))\n"
            "\n"
            "        Shimeji {\n"
            "            shimejiCount: ShimejiConfig.count\n"
            "        }\n"
            "    }\n"
        ),
        position="after",
        comment="//",
    )

    register_background_page(
        ctx,
        workspace,
        feature_id=FEATURE_ID,
        component="ShimejiPage",
        icon="pets",
        title='qsTr("Shimeji characters")',
        subtext='ShimejiConfig.enabled ? qsTr("Enabled · %1").arg(ShimejiConfig.activeName) : qsTr("Disabled")',
        qml_import="import qs.modules.shimeji",
    )

    ctx.install()

    print("[shimeji] Installed successfully.")
    print("[shimeji] Config: ~/.config/caelestia/shimeji.json")
    return True


def verify(workspace: Path, *, state_home: Path | None = None) -> None:
    """Verify Shimeji contributions in the workspace using the ledger."""
    IntegrationContext(workspace.resolve(), FEATURE_ID, state_home=state_home).verify()


def remove(workspace: Path, *, state_home: Path | None = None) -> None:
    """Remove Shimeji contributions while leaving user config untouched."""
    IntegrationContext(workspace.resolve(), FEATURE_ID, state_home=state_home).remove()


uninstall = remove
