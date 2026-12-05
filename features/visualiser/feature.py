from __future__ import annotations

from pathlib import Path

from uriel.core.integration import IntegrationContext
from uriel.core.nexus import register_background_page

FEATURE_ID = "visualiser"
PLUGIN_META = {
    "name": "Background visualiser",
    "version": "0.1.0",
    "description": "Nexus settings page for the upstream CPU background visualiser.",
    "requires_build": False,
    "config_paths": [],
}

_FEATURE_DIR = Path(__file__).resolve().parent
_PAYLOAD = _FEATURE_DIR / "payload"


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
        raise RuntimeError(f"Empty payload for {FEATURE_ID}")
    return files


def install(workspace: Path, *, state_home: Path | None = None) -> bool:
    workspace = workspace.resolve(strict=True)
    if not workspace.is_dir() or not (workspace / "shell.qml").is_file():
        raise RuntimeError(f"Not a Caelestia workspace: {workspace}")

    required = [
        "modules/nexus/PageRegistry.qml",
        "modules/nexus/PageCompRegistry.qml",
    ]
    missing = [rel for rel in required if not (workspace / rel).is_file()]
    if missing:
        raise RuntimeError("Unsupported Caelestia workspace; missing: " + ", ".join(missing))

    payload = _payload_files()
    ctx = IntegrationContext(workspace, FEATURE_ID, state_home=state_home)
    for source, rel_dest in payload:
        ctx.add_file(source, rel_dest)

    register_background_page(
        ctx,
        workspace,
        feature_id=FEATURE_ID,
        component="VisualiserPage",
        icon="graphic_eq",
        title='qsTr("Background visualiser")',
        subtext='Config.background.visualiser.enabled ? qsTr("Enabled") : qsTr("Disabled")',
        qml_import=None,
    )

    ctx.install()
    return True


def verify(workspace: Path, *, state_home: Path | None = None) -> None:
    IntegrationContext(workspace.resolve(), FEATURE_ID, state_home=state_home).verify()


def remove(workspace: Path, *, state_home: Path | None = None) -> None:
    IntegrationContext(workspace.resolve(), FEATURE_ID, state_home=state_home).remove()


uninstall = remove
