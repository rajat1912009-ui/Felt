from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Callable

from .integration import IntegrationContext, IntegrationError
from .plugins import install_plugin, remove_plugin, verify_plugin
from .sources import DEFAULT_SOURCES, SourceConfig, workspace_paths
from .upstream import acquire_upstream, verify_existing_source
from .workspace import prepare_workspace


def _assert(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def _test_exclusive_file_and_block(tmp: Path) -> None:
    ws = tmp / "ws"
    state = tmp / "state"
    ws.mkdir()
    (ws / "shell.qml").write_text("import qs.modules.background\nLock {}\n", "utf-8")

    payload = tmp / "Widget.qml"
    payload.write_text("Item {}\n", "utf-8")

    ctx = IntegrationContext(ws, "alpha", state_home=state)
    ctx.add_file(payload, "modules/alpha/Widget.qml")
    ctx.add_block(
        "shell.qml",
        key="alpha-import",
        anchor="import qs.modules.background\n",
        body="import qs.modules.alpha\n",
    )
    ctx.install()

    _assert((ws / "modules/alpha/Widget.qml").is_file(), "Exclusive file was not created")
    _assert("import qs.modules.alpha" in (ws / "shell.qml").read_text("utf-8"), "Block not inserted")

    IntegrationContext(ws, "alpha", state_home=state).verify()
    IntegrationContext(ws, "alpha", state_home=state).remove()

    _assert(not (ws / "modules/alpha/Widget.qml").exists(), "Exclusive file was not removed")
    _assert((ws / "shell.qml").read_text("utf-8") == "import qs.modules.background\nLock {}\n", "shell.qml not restored")


def _test_shared_territory(tmp: Path) -> None:
    ws = tmp / "ws"
    state = tmp / "state"
    ws.mkdir()

    shared_tpl = tmp / "BackgroundPage.qml"
    shared_tpl.write_text("PageBase {\n    // ANCHOR\n}\n", "utf-8")

    # Plugin A creates shared file + injects its block
    ctx_a = IntegrationContext(ws, "plug-a", state_home=state)
    ctx_a.ensure_shared_file(shared_tpl, "modules/nexus/BackgroundPage.qml")
    ctx_a.add_block(
        "modules/nexus/BackgroundPage.qml",
        key="entry-a",
        anchor="// ANCHOR\n",
        body="    NavRow { text: 'A' }\n",
    )
    ctx_a.install()

    # Plugin B co-owns the SAME shared file + injects its own block
    ctx_b = IntegrationContext(ws, "plug-b", state_home=state)
    ctx_b.ensure_shared_file(shared_tpl, "modules/nexus/BackgroundPage.qml")
    ctx_b.add_block(
        "modules/nexus/BackgroundPage.qml",
        key="entry-b",
        anchor="// ANCHOR\n",
        body="    NavRow { text: 'B' }\n",
    )
    ctx_b.install()

    # Both verify cleanly even though the shared file was modified by the other
    IntegrationContext(ws, "plug-a", state_home=state).verify()
    IntegrationContext(ws, "plug-b", state_home=state).verify()

    # Removing plug-a MUST keep the shared file and plug-b's block intact
    IntegrationContext(ws, "plug-a", state_home=state).remove()
    shared_path = ws / "modules/nexus/BackgroundPage.qml"
    _assert(shared_path.is_file(), "Shared file was prematurely deleted while plug-b still needs it")
    content = shared_path.read_text("utf-8")
    _assert("NavRow { text: 'A' }" not in content, "plug-a block was not removed")
    _assert("NavRow { text: 'B' }" in content, "plug-b block was clobbered")

    # Removing the last owner (plug-b) MUST delete the shared file
    IntegrationContext(ws, "plug-b", state_home=state).remove()
    _assert(not shared_path.exists(), "Shared file was left behind after last owner removed")


def _test_fallback_and_regex_anchors(tmp: Path) -> None:
    ws = tmp / "ws"
    state = tmp / "state"
    ws.mkdir()
    (ws / "shell.qml").write_text("    Lock   {\n        id: lock\n    }\n", "utf-8")

    ctx = IntegrationContext(ws, "regex-plug", state_home=state)
    ctx.add_block(
        "shell.qml",
        key="host",
        anchor=["NonExistentAnchor", r"Lock\s*\{\s*id:\s*lock\s*\}"],
        body="    Overlay {}\n",
        regex=True,
    )
    ctx.install()
    _assert("Overlay {}" in (ws / "shell.qml").read_text("utf-8"), "Fallback regex anchor failed")
    IntegrationContext(ws, "regex-plug", state_home=state).remove()


def _test_tamper_detection_blocks_removal(tmp: Path) -> None:
    ws = tmp / "ws"
    state = tmp / "state"
    ws.mkdir()
    (ws / "shell.qml").write_text("import qs.services\n", "utf-8")

    ctx = IntegrationContext(ws, "tamper-test", state_home=state)
    ctx.add_block(
        "shell.qml",
        key="imp",
        anchor="import qs.services\n",
        body="import qs.custom\n",
    )
    ctx.install()

    # Externally tamper with the managed block
    tampered = (ws / "shell.qml").read_text("utf-8").replace("qs.custom", "qs.hacked")
    (ws / "shell.qml").write_text(tampered, "utf-8")

    failed = False
    try:
        IntegrationContext(ws, "tamper-test", state_home=state).remove()
    except IntegrationError:
        failed = True
    _assert(failed, "remove() should have refused to delete a tampered block")


def run_engine_tests() -> bool:
    """Run all isolated core-engine tests in a temporary directory."""
    tests: list[tuple[str, Callable[[Path], None]]] = [
        ("exclusive_file_and_block", _test_exclusive_file_and_block),
        ("shared_territory_coownership", _test_shared_territory),
        ("fallback_and_regex_anchors", _test_fallback_and_regex_anchors),
        ("tamper_detection", _test_tamper_detection_blocks_removal),
    ]

    print("=== Uriel Engine Self-Tests ===")
    passed = 0
    for name, fn in tests:
        with tempfile.TemporaryDirectory(prefix=f"uriel-test-{name}-") as td:
            try:
                fn(Path(td))
                print(f"  [PASS] {name}")
                passed += 1
            except Exception as exc:
                print(f"  [FAIL] {name}: {exc}")

    print(f"\nResult: {passed}/{len(tests)} engine tests passed.")
    return passed == len(tests)


def run_live_workspace_test(
    workspace_name: str,
    *,
    feature_id: str | None = None,
    keep_installed: bool = False,
    config: SourceConfig = DEFAULT_SOURCES,
) -> bool:
    """
    Test against the real hash-verified pristine Caelestia upstream inside `tests/`.

    1. Acquires or strictly SHA-256-verifies `tests/upstream/caelestia`.
    2. Creates/reuses `tests/workspaces/<workspace_name>/caelestia`.
    3. If `feature_id` is given: installs -> verifies -> (optionally removes) it
       directly in that test workspace, then re-verifies pristine upstream is untouched.
    """
    paths = workspace_paths(workspace_name, config=config)
    paths["root"].mkdir(parents=True, exist_ok=True)

    print(f"\n=== Live Workspace Test: '{workspace_name}' ===")
    manifest = acquire_upstream(paths["upstream"], paths["upstream_manifest"])
    print(f"  [OK] Pristine upstream verified ({manifest['commit'][:12]}, {len(manifest['files'])} files)")

    created = prepare_workspace(paths)
    status = "created" if created else "reused"
    print(f"  [OK] Test workspace {status}: {paths['workspace']}")

    if feature_id:
        print(f"  -> Testing feature '{feature_id}' on workspace '{workspace_name}'...")
        info = install_plugin(feature_id, paths, sources=config)
        print(f"  [OK] Installed '{info.id}' (requires_build={info.requires_build})")

        verify_plugin(feature_id, paths, sources=config)
        print(f"  [OK] Verified '{info.id}'")

        if not keep_installed:
            remove_plugin(feature_id, paths, sources=config)
            print(f"  [OK] Cleanly removed '{info.id}'")

    # Final proof: pristine upstream was never mutated
    verify_existing_source(paths["upstream"], paths["upstream_manifest"])
    print("  [OK] Pristine upstream hash check passed after test.")
    return True
