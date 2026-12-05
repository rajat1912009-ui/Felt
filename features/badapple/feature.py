from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from uriel.core.integration import IntegrationContext
from uriel.core.nexus import register_background_page


FEATURE_ID = "badapple"
PAYLOAD_ROOT = Path(__file__).resolve().parent / "payload"

PLUGIN_META = {
    "name": "Bad Apple",
    "version": "0.1.0",
    "description": "Bad Apple video-mask desktop overlay, utilities toggle, and Nexus Shaders page",
    "requires_build": False,
    "config_paths": [],
}

SHARED_FILES = (
    "modules/nexus/pages/background/ShadersPage.qml",
)

BUILD_ONLY_FILES = (
    "modules/background/badapple.frag",
)

UPSTREAM_FILES = (
    "shell.qml",
    "modules/nexus/PageRegistry.qml",
    "modules/nexus/PageCompRegistry.qml",
    "modules/nexus/pages/panels/UtilitiesPanel.qml",
    "modules/utilities/cards/Toggles.qml",
)

SHELL_ANCHOR = "    Background {}\n"
PANEL_ANCHOR = (
    '        ToggleRow {\n'
    '            last: true\n'
    '            text: Tr.tr("VPN")'
)
TOGGLES_IMPORT_ANCHOR = "import qs.modules.nexus\n"
TOGGLES_DELEGATE_ANCHOR = (
    "            }\n"
    "        }\n"
    "    }\n"
    "\n"
    "    component Toggle: IconButton {"
)


def _payload_files() -> tuple[str, ...]:
    if not PAYLOAD_ROOT.is_dir():
        return ()
    return tuple(
        path.relative_to(PAYLOAD_ROOT).as_posix()
        for path in sorted(PAYLOAD_ROOT.rglob("*"))
        if path.is_file()
    )


def _find_qsb() -> str:
    candidates: list[str] = []
    if os.environ.get("QSB"):
        candidates.append(os.environ["QSB"])

    found = shutil.which("qsb")
    if found:
        candidates.append(found)

    candidates.extend(
        (
            "/usr/lib/qt6/bin/qsb",
            "/usr/local/lib/qt6/bin/qsb",
            "/usr/lib/qt/bin/qsb",
        )
    )

    for candidate in candidates:
        resolved = shutil.which(candidate) if os.sep not in candidate else candidate
        if resolved and Path(resolved).is_file() and os.access(resolved, os.X_OK):
            return str(Path(resolved).resolve())

    raise RuntimeError(
        "Qt's qsb shader baker was not found. On Arch, install qt6-shadertools. "
        "You can also set QSB=/path/to/qsb. No workspace files were changed."
    )


def _compile_shader(qsb: str, output: Path) -> None:
    shader = PAYLOAD_ROOT / "modules/background/badapple.frag"
    command = [qsb, "--glsl", "300es,330", "-o", str(output), str(shader)]
    result = subprocess.run(command, text=True, capture_output=True)
    if result.returncode != 0:
        raise RuntimeError(
            "qsb failed to compile Bad Apple's fragment shader:\n"
            + (result.stderr or result.stdout or "(no diagnostic output)")
        )

    if not output.is_file() or output.stat().st_size == 0:
        raise RuntimeError("qsb succeeded but did not produce a shader package")

    check = subprocess.run([qsb, "-d", str(output)], text=True, capture_output=True)
    if check.returncode != 0:
        raise RuntimeError(
            "qsb could not read back its generated shader package:\n"
            + (check.stderr or check.stdout or "(no diagnostic output)")
        )


def _validate_payload(payload_files: tuple[str, ...]) -> None:
    if not payload_files:
        raise RuntimeError("Bad Apple payload is empty")

    required = (
        "modules/background/badapple.frag",
        "modules/nexus/pages/background/ShadersPage.qml",
    )
    missing = [
        rel
        for rel in set(payload_files).union(required)
        if not (PAYLOAD_ROOT / rel).is_file()
        or (PAYLOAD_ROOT / rel).stat().st_size == 0
    ]
    if missing:
        raise RuntimeError(
            "Bad Apple payload is incomplete:\n"
            + "\n".join(f"  {rel}" for rel in sorted(missing))
        )


def _validate_upstream(workspace: Path) -> None:
    missing = [rel for rel in UPSTREAM_FILES if not (workspace / rel).is_file()]
    if missing:
        raise RuntimeError(
            "This Caelestia workspace is missing required integration files:\n"
            + "\n".join(f"  {rel}" for rel in missing)
        )

    anchors = (
        ("shell.qml", SHELL_ANCHOR, "shell background component"),
        ("modules/nexus/pages/panels/UtilitiesPanel.qml", PANEL_ANCHOR, "Nexus VPN toggle row"),
        ("modules/utilities/cards/Toggles.qml", TOGGLES_IMPORT_ANCHOR, "quick-toggle module import"),
        ("modules/utilities/cards/Toggles.qml", TOGGLES_DELEGATE_ANCHOR, "quick-toggle delegate boundary"),
    )

    for rel, anchor, label in anchors:
        text = (workspace / rel).read_text(encoding="utf-8")
        count = text.count(anchor)
        if count != 1:
            raise RuntimeError(
                f"Caelestia integration point changed: expected one {label}, found {count}"
            )





def install(workspace: Path, *, state_home: Path | None = None) -> bool:
    """Install Bad Apple QML/shader, utilities drawer toggle, and Nexus Shaders page."""
    workspace = workspace.resolve()
    if not workspace.is_dir():
        raise FileNotFoundError(f"Workspace does not exist: {workspace}")

    payload_files = _payload_files()
    _validate_payload(payload_files)
    _validate_upstream(workspace)

    qsb = _find_qsb()
    ctx = IntegrationContext(workspace, FEATURE_ID, state_home=state_home)

    with tempfile.TemporaryDirectory(prefix="uriel-badapple-") as temp_name:
        shader_package = Path(temp_name) / "badapple.frag.qsb"
        _compile_shader(qsb, shader_package)

        for rel in payload_files:
            if rel in BUILD_ONLY_FILES:
                continue
            if rel in SHARED_FILES:
                ctx.ensure_shared_file(PAYLOAD_ROOT / rel, rel)
            else:
                ctx.add_file(PAYLOAD_ROOT / rel, rel)

        ctx.add_file(shader_package, "modules/background/badapple.frag.qsb")

        # 1. Host overlay in shell.qml
        ctx.add_block(
            "shell.qml",
            key="badapple.shell-overlay",
            anchor=SHELL_ANCHOR,
            body="    BadAppleOverlay {}\n",
            position="after",
            comment="//",
        )

        # 2. Nexus -> Panels -> Utilities toggle option
        ctx.add_block(
            "modules/nexus/pages/panels/UtilitiesPanel.qml",
            key="badapple.nexus-panel-toggle",
            anchor=PANEL_ANCHOR,
            body=(
                '        ToggleRow {\n'
                '            text: Tr.tr("Bad Apple")\n'
                '            subtext: Tr.tr("Show the Bad Apple quick toggle")\n'
                '            disabled: !Config.utilities.cards.quickToggles\n'
                '            checked: root.isToggleOn("badapple")\n'
                '            onToggled: root.setToggleOn("badapple", checked)\n'
                '        }\n'
            ),
            position="before",
            comment="//",
        )

        # 3. Side utilities drawer toggle
        ctx.add_block(
            "modules/utilities/cards/Toggles.qml",
            key="badapple.quick-toggle-import",
            anchor=TOGGLES_IMPORT_ANCHOR,
            body="import qs.modules.background\n",
            position="after",
            comment="//",
        )

        ctx.add_block(
            "modules/utilities/cards/Toggles.qml",
            key="badapple.quick-toggle-delegate",
            anchor=TOGGLES_DELEGATE_ANCHOR,
            body=(
                "                DelegateChoice {\n"
                '                    roleValue: "badapple"\n'
                "                    delegate: Toggle {\n"
                '                        icon: "nutrition"\n'
                "                        isToggle: true\n"
                "                        checked: BadApplePlayer.running\n"
                "                        onClicked: BadApplePlayer.toggle()\n"
                "                    }\n"
                "                }\n"
            ),
            position="before",
            comment="//",
        )

        # 4. Nexus -> Background elements -> Shaders
        register_background_page(
            ctx,
            workspace,
            feature_id=FEATURE_ID,
            component="ShadersPage",
            icon="auto_awesome",
            title='qsTr("Shaders")',
            subtext='BadApplePlayer.running ? qsTr("Enabled · Bad Apple") : qsTr("Disabled")',
            qml_import="import qs.modules.background",
        )

        ctx.install()

    print("[badapple] Installed successfully.")
    print("[badapple] Toggle via Nexus -> Background elements -> Shaders, or enable quick toggle in Nexus -> Panels -> Utilities.")
    return True


def verify(workspace: Path, *, state_home: Path | None = None) -> None:
    IntegrationContext(workspace.resolve(), FEATURE_ID, state_home=state_home).verify()


def remove(workspace: Path, *, state_home: Path | None = None) -> None:
    IntegrationContext(workspace.resolve(), FEATURE_ID, state_home=state_home).remove()


uninstall = remove
