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

# Replace functions
def _test_replace_text_lifecycle_and_multiple(tmp: Path) -> None:
    ws = tmp / "ws"
    state = tmp / "state"
    ws.mkdir()
    target = ws / "modules/dashboard/Wrapper.qml"
    target.parent.mkdir(parents=True)
    original = (
        "Loader {\n"
        "    active: visibilities.dashboard\n"
        "    property int closeDelay: 0\n"
        "}\n"
    )
    target.write_text(original, "utf-8")
    target.chmod(0o640)

    # Two non-overlapping replacements in the same file
    ctx = IntegrationContext(ws, "dashboard", state_home=state)
    ctx.replace_text(
        "modules/dashboard/Wrapper.qml",
        key="dashboard.keep-alive",
        before="    active: visibilities.dashboard\n",
        after="    active: root.initialized || visibilities.dashboard\n",
    )
    ctx.replace_text(
        "modules/dashboard/Wrapper.qml",
        key="dashboard.close-delay",
        before="    property int closeDelay: 0\n",
        after="    property int closeDelay: 250\n",
    )
    ctx.install()

    patched = target.read_text("utf-8")
    _assert("root.initialized || visibilities.dashboard" in patched, "First replacement missing")
    _assert("closeDelay: 250" in patched, "Second replacement missing")
    _assert((target.stat().st_mode & 0o777) == 0o640, "File permissions were not preserved")

    IntegrationContext(ws, "dashboard", state_home=state).verify()
    IntegrationContext(ws, "dashboard", state_home=state).remove()

    _assert(target.read_text("utf-8") == original, "Original file content was not restored")
    _assert((target.stat().st_mode & 0o777) == 0o640, "Permissions changed after removal")


def _test_replace_text_ambiguous_and_missing(tmp: Path) -> None:
    ws = tmp / "ws"
    state = tmp / "state"
    ws.mkdir()
    (ws / "test.qml").write_text("Item { x: 1 }\nItem { x: 1 }\n", "utf-8")

    # Missing match
    ctx = IntegrationContext(ws, "ambig", state_home=state)
    failed = False
    try:
        ctx.replace_text("test.qml", key="k1", before="missing", after="present")
    except IntegrationError:
        failed = True
    _assert(failed, "Missing 'before' fragment should fail")

    # Ambiguous match (2 occurrences)
    failed = False
    try:
        ctx.replace_text("test.qml", key="k2", before="x: 1", after="x: 2")
    except IntegrationError:
        failed = True
    _assert(failed, "Ambiguous 'before' fragment should fail")


def _test_replace_text_overlaps_rejected(tmp: Path) -> None:
    ws = tmp / "ws"
    state = tmp / "state"
    ws.mkdir()
    (ws / "file.qml").write_text("alpha beta gamma delta\n", "utf-8")

    # 1. Intra-feature overlap
    ctx = IntegrationContext(ws, "feat-a", state_home=state)
    ctx.replace_text("file.qml", key="r1", before="alpha beta", after="ALPHA BETA")
    failed = False
    try:
        ctx.replace_text("file.qml", key="r2", before="BETA gamma", after="BETA GAMMA")
    except IntegrationError:
        failed = True
    _assert(failed, "Overlapping intra-feature replacement should fail")
    ctx.install()

    # 2. Cross-feature overlap against committed replacement
    ctx_b = IntegrationContext(ws, "feat-b", state_home=state)
    ctx_b.replace_text("file.qml", key="r3", before="BETA gamma", after="OTHER")
    failed = False
    try:
        ctx_b.install()
    except IntegrationError:
        failed = True
    _assert(failed, "Overlapping cross-feature replacement should fail")

    # 3. Cross-feature non-overlapping replacement succeeds and removes independently
    ctx_c = IntegrationContext(ws, "feat-c", state_home=state)
    ctx_c.replace_text("file.qml", key="r4", before="delta", after="DELTA")
    ctx_c.install()

    IntegrationContext(ws, "feat-a", state_home=state).remove()
    _assert((ws / "file.qml").read_text("utf-8") == "alpha beta gamma DELTA\n", "feat-a removal clobbered feat-c")
    IntegrationContext(ws, "feat-c", state_home=state).verify()
    IntegrationContext(ws, "feat-c", state_home=state).remove()
    _assert((ws / "file.qml").read_text("utf-8") == "alpha beta gamma delta\n", "File not fully restored")


def _test_replace_text_external_modification(tmp: Path) -> None:
    ws = tmp / "ws"
    state = tmp / "state"
    ws.mkdir()
    target = ws / "Interactions.qml"
    target.write_text("Timer { interval: 0 }\n", "utf-8")

    ctx = IntegrationContext(ws, "dash-hover", state_home=state)
    ctx.replace_text("Interactions.qml", key="hover-grace", before="interval: 0", after="interval: 300")
    ctx.install()

    # Externally modify the managed replacement
    target.write_text("Timer { interval: 500 }\n", "utf-8")

    verify_failed = False
    try:
        IntegrationContext(ws, "dash-hover", state_home=state).verify()
    except IntegrationError:
        verify_failed = True
    _assert(verify_failed, "verify() should detect modified replacement")

    remove_failed = False
    try:
        IntegrationContext(ws, "dash-hover", state_home=state).remove()
    except IntegrationError:
        remove_failed = True
    _assert(remove_failed, "remove() should refuse to overwrite externally modified replacement")
    _assert(target.read_text("utf-8") == "Timer { interval: 500 }\n", "External edit was overwritten")


def run_engine_tests() -> bool:
    """Run all isolated core-engine tests in a temporary directory."""
    tests: list[tuple[str, Callable[[Path], None]]] = [
        ("exclusive_file_and_block", _test_exclusive_file_and_block),
        ("shared_territory_coownership", _test_shared_territory),
        ("fallback_and_regex_anchors", _test_fallback_and_regex_anchors),
        ("tamper_detection", _test_tamper_detection_blocks_removal),
        ("replace_text_lifecycle_and_multiple", _test_replace_text_lifecycle_and_multiple),
        ("replace_text_ambiguous_and_missing", _test_replace_text_ambiguous_and_missing),
        ("replace_text_overlaps_rejected", _test_replace_text_overlaps_rejected),
        ("replace_text_external_modification", _test_replace_text_external_modification),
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
