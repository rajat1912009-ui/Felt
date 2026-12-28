
from __future__ import annotations

import tempfile

from pathlib import Path
from typing import Callable

from .config import UrielConfig, load_config
from .integration import IntegrationContext, IntegrationError
from .paths import resolve_paths, workspace_paths
from .plugins import install_plugin, remove_plugin, verify_plugin
from .upstream import acquire_upstream, verify_existing_source
from .workspace import prepare_workspace


def _assert(condition: bool, message: str) -> None:
    """Raise AssertionError when a test condition is false."""
    if not condition:
        raise AssertionError(message)


def _test_exclusive_file_and_block(tmp: Path) -> None:
    """Test exclusive file ownership and reversible block insertion."""
    workspace = tmp / "ws"
    state_home = tmp / "state"
    workspace.mkdir()
    (workspace / "shell.qml").write_text(
        "import qs.modules.background\nLock {}\n",
        "utf-8",
    )

    payload = tmp / "Widget.qml"
    payload.write_text("Item {}\n", "utf-8")

    context = IntegrationContext(workspace, "alpha", state_home=state_home)
    context.add_file(payload, "modules/alpha/Widget.qml")
    context.add_block(
        "shell.qml",
        key="alpha-import",
        anchor="import qs.modules.background\n",
        body="import qs.modules.alpha\n",
    )
    context.install()

    _assert(
        (workspace / "modules/alpha/Widget.qml").is_file(),
        "Exclusive file was not created",
    )
    _assert(
        "import qs.modules.alpha" in (workspace / "shell.qml").read_text("utf-8"),
        "Block was not inserted",
    )

    IntegrationContext(
        workspace, "alpha", state_home=state_home
    ).verify()
    IntegrationContext(
        workspace, "alpha", state_home=state_home
    ).remove()

    _assert(
        not (workspace / "modules/alpha/Widget.qml").exists(),
        "Exclusive file was not removed",
    )
    _assert(
        (workspace / "shell.qml").read_text("utf-8")
        == "import qs.modules.background\nLock {}\n",
        "shell.qml was not restored",
    )


def _test_shared_territory(tmp: Path) -> None:
    """Test shared-file co-ownership and independent feature removal."""
    workspace = tmp / "ws"
    state_home = tmp / "state"
    workspace.mkdir()

    shared_template = tmp / "BackgroundPage.qml"
    shared_template.write_text("PageBase {\n    // ANCHOR\n}\n", "utf-8")

    context_a = IntegrationContext(
        workspace, "plug-a", state_home=state_home
    )
    context_a.ensure_shared_file(
        shared_template,
        "modules/nexus/BackgroundPage.qml",
    )
    context_a.add_block(
        "modules/nexus/BackgroundPage.qml",
        key="entry-a",
        anchor="// ANCHOR\n",
        body="    NavRow { text: 'A' }\n",
    )
    context_a.install()

    context_b = IntegrationContext(
        workspace, "plug-b", state_home=state_home
    )
    context_b.ensure_shared_file(
        shared_template,
        "modules/nexus/BackgroundPage.qml",
    )
    context_b.add_block(
        "modules/nexus/BackgroundPage.qml",
        key="entry-b",
        anchor="// ANCHOR\n",
        body="    NavRow { text: 'B' }\n",
    )
    context_b.install()

    IntegrationContext(
        workspace, "plug-a", state_home=state_home
    ).verify()
    IntegrationContext(
        workspace, "plug-b", state_home=state_home
    ).verify()

    IntegrationContext(
        workspace, "plug-a", state_home=state_home
    ).remove()

    shared_path = workspace / "modules/nexus/BackgroundPage.qml"
    _assert(
        shared_path.is_file(),
        "Shared file was deleted while plug-b still owns it",
    )

    content = shared_path.read_text("utf-8")
    _assert(
        "NavRow { text: 'A' }" not in content,
        "plug-a block was not removed",
    )
    _assert(
        "NavRow { text: 'B' }" in content,
        "plug-b block was clobbered",
    )

    IntegrationContext(
        workspace, "plug-b", state_home=state_home
    ).remove()

    _assert(
        not shared_path.exists(),
        "Shared file remained after its last owner was removed",
    )


def _test_fallback_and_regex_anchors(tmp: Path) -> None:
    """Test fallback anchor selection using regular expressions."""
    workspace = tmp / "ws"
    state_home = tmp / "state"
    workspace.mkdir()
    (workspace / "shell.qml").write_text(
        "    Lock   {\n        id: lock\n    }\n",
        "utf-8",
    )

    context = IntegrationContext(
        workspace, "regex-plug", state_home=state_home
    )
    context.add_block(
        "shell.qml",
        key="host",
        anchor=[
            "NonExistentAnchor",
            r"Lock\s*\{\s*id:\s*lock\s*\}",
        ],
        body="    Overlay {}\n",
        regex=True,
    )
    context.install()

    _assert(
        "Overlay {}" in (workspace / "shell.qml").read_text("utf-8"),
        "Fallback regex anchor failed",
    )

    IntegrationContext(
        workspace, "regex-plug", state_home=state_home
    ).remove()


def _test_tamper_detection_blocks_removal(tmp: Path) -> None:
    """Ensure removal refuses to overwrite externally modified blocks."""
    workspace = tmp / "ws"
    state_home = tmp / "state"
    workspace.mkdir()
    (workspace / "shell.qml").write_text(
        "import qs.services\n",
        "utf-8",
    )

    context = IntegrationContext(
        workspace, "tamper-test", state_home=state_home
    )
    context.add_block(
        "shell.qml",
        key="imp",
        anchor="import qs.services\n",
        body="import qs.custom\n",
    )
    context.install()

    target = workspace / "shell.qml"
    tampered = target.read_text("utf-8").replace(
        "qs.custom",
        "qs.hacked",
    )
    target.write_text(tampered, "utf-8")

    removal_failed = False
    try:
        IntegrationContext(
            workspace, "tamper-test", state_home=state_home
        ).remove()
    except IntegrationError:
        removal_failed = True

    _assert(
        removal_failed,
        "remove() should have refused to delete a tampered block",
    )


def _test_replace_text_lifecycle_and_multiple(tmp: Path) -> None:
    """Test multiple independent replacements and exact restoration."""
    workspace = tmp / "ws"
    state_home = tmp / "state"
    workspace.mkdir()

    target = workspace / "modules/dashboard/Wrapper.qml"
    target.parent.mkdir(parents=True)

    original = (
        "Loader {\n"
        "    active: visibilities.dashboard\n"
        "    property int closeDelay: 0\n"
        "}\n"
    )
    target.write_text(original, "utf-8")
    target.chmod(0o640)

    context = IntegrationContext(
        workspace, "dashboard", state_home=state_home
    )
    context.replace_text(
        "modules/dashboard/Wrapper.qml",
        key="dashboard.keep-alive",
        before="    active: visibilities.dashboard\n",
        after="    active: root.initialized || visibilities.dashboard\n",
    )
    context.replace_text(
        "modules/dashboard/Wrapper.qml",
        key="dashboard.close-delay",
        before="    property int closeDelay: 0\n",
        after="    property int closeDelay: 250\n",
    )
    context.install()

    patched = target.read_text("utf-8")
    _assert(
        "root.initialized || visibilities.dashboard" in patched,
        "First replacement is missing",
    )
    _assert(
        "closeDelay: 250" in patched,
        "Second replacement is missing",
    )
    _assert(
        (target.stat().st_mode & 0o777) == 0o640,
        "File permissions were not preserved",
    )

    IntegrationContext(
        workspace, "dashboard", state_home=state_home
    ).verify()
    IntegrationContext(
        workspace, "dashboard", state_home=state_home
    ).remove()

    _assert(
        target.read_text("utf-8") == original,
        "Original file content was not restored",
    )
    _assert(
        (target.stat().st_mode & 0o777) == 0o640,
        "Permissions changed after removal",
    )


def _test_replace_text_ambiguous_and_missing(tmp: Path) -> None:
    """Test rejection of missing and ambiguous replacement fragments."""
    workspace = tmp / "ws"
    state_home = tmp / "state"
    workspace.mkdir()
    (workspace / "test.qml").write_text(
        "Item { x: 1 }\nItem { x: 1 }\n",
        "utf-8",
    )

    context = IntegrationContext(
        workspace, "ambig", state_home=state_home
    )

    missing_failed = False
    try:
        context.replace_text(
            "test.qml",
            key="k1",
            before="missing",
            after="present",
        )
    except IntegrationError:
        missing_failed = True

    _assert(
        missing_failed,
        "Missing 'before' fragment should fail",
    )

    ambiguous_failed = False
    try:
        context.replace_text(
            "test.qml",
            key="k2",
            before="x: 1",
            after="x: 2",
        )
    except IntegrationError:
        ambiguous_failed = True

    _assert(
        ambiguous_failed,
        "Ambiguous 'before' fragment should fail",
    )


def _test_replace_text_overlaps_rejected(tmp: Path) -> None:
    """Test rejection of overlapping replacements across features."""
    workspace = tmp / "ws"
    state_home = tmp / "state"
    workspace.mkdir()
    (workspace / "file.qml").write_text(
        "alpha beta gamma delta\n",
        "utf-8",
    )

    context_a = IntegrationContext(
        workspace, "feat-a", state_home=state_home
    )
    context_a.replace_text(
        "file.qml",
        key="r1",
        before="alpha beta",
        after="ALPHA BETA",
    )

    intra_feature_failed = False
    try:
        context_a.replace_text(
            "file.qml",
            key="r2",
            before="BETA gamma",
            after="BETA GAMMA",
        )
    except IntegrationError:
        intra_feature_failed = True

    _assert(
        intra_feature_failed,
        "Overlapping intra-feature replacement should fail",
    )
    context_a.install()

    context_b = IntegrationContext(
        workspace, "feat-b", state_home=state_home
    )
    context_b.replace_text(
        "file.qml",
        key="r3",
        before="BETA gamma",
        after="OTHER",
    )

    cross_feature_failed = False
    try:
        context_b.install()
    except IntegrationError:
        cross_feature_failed = True

    _assert(
        cross_feature_failed,
        "Overlapping cross-feature replacement should fail",
    )

    context_c = IntegrationContext(
        workspace, "feat-c", state_home=state_home
    )
    context_c.replace_text(
        "file.qml",
        key="r4",
        before="delta",
        after="DELTA",
    )
    context_c.install()

    IntegrationContext(
        workspace, "feat-a", state_home=state_home
    ).remove()

    _assert(
        (workspace / "file.qml").read_text("utf-8")
        == "alpha beta gamma DELTA\n",
        "feat-a removal clobbered feat-c",
    )

    IntegrationContext(
        workspace, "feat-c", state_home=state_home
    ).verify()
    IntegrationContext(
        workspace, "feat-c", state_home=state_home
    ).remove()

    _assert(
        (workspace / "file.qml").read_text("utf-8")
        == "alpha beta gamma delta\n",
        "File was not fully restored",
    )


def _test_replace_text_external_modification(tmp: Path) -> None:
    """Test detection and preservation of external replacement edits."""
    workspace = tmp / "ws"
    state_home = tmp / "state"
    workspace.mkdir()

    target = workspace / "Interactions.qml"
    target.write_text("Timer { interval: 0 }\n", "utf-8")

    context = IntegrationContext(
        workspace, "dash-hover", state_home=state_home
    )
    context.replace_text(
        "Interactions.qml",
        key="hover-grace",
        before="interval: 0",
        after="interval: 300",
    )
    context.install()

    target.write_text("Timer { interval: 500 }\n", "utf-8")

    verify_failed = False
    try:
        IntegrationContext(
            workspace, "dash-hover", state_home=state_home
        ).verify()
    except IntegrationError:
        verify_failed = True

    _assert(
        verify_failed,
        "verify() should detect a modified replacement",
    )

    remove_failed = False
    try:
        IntegrationContext(
            workspace, "dash-hover", state_home=state_home
        ).remove()
    except IntegrationError:
        remove_failed = True

    _assert(
        remove_failed,
        "remove() should refuse to overwrite an external modification",
    )
    _assert(
        target.read_text("utf-8") == "Timer { interval: 500 }\n",
        "External edit was overwritten",
    )


def run_engine_tests() -> bool:
    """Run all isolated engine tests in temporary directories."""
    tests: list[tuple[str, Callable[[Path], None]]] = [
        ("exclusive_file_and_block", _test_exclusive_file_and_block),
        ("shared_territory_coownership", _test_shared_territory),
        ("fallback_and_regex_anchors", _test_fallback_and_regex_anchors),
        ("tamper_detection", _test_tamper_detection_blocks_removal),
        (
            "replace_text_lifecycle_and_multiple",
            _test_replace_text_lifecycle_and_multiple,
        ),
        (
            "replace_text_ambiguous_and_missing",
            _test_replace_text_ambiguous_and_missing,
        ),
        (
            "replace_text_overlaps_rejected",
            _test_replace_text_overlaps_rejected,
        ),
        (
            "replace_text_external_modification",
            _test_replace_text_external_modification,
        ),
    ]

    print("=== Uriel Engine Self-Tests ===")
    passed = 0

    for name, test_function in tests:
        with tempfile.TemporaryDirectory(
            prefix=f"uriel-test-{name}-"
        ) as temporary_directory:
            try:
                test_function(Path(temporary_directory))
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
    config: UrielConfig | None = None,
) -> bool:
    """
    Test feature integration against hash-verified pristine Caelestia.

    Input:
        workspace_name: Isolated workspace identifier.
        feature_id: Optional feature to install, verify, and remove.
        keep_installed: Preserve the tested feature when true.
        config: Validated configuration, or load the default when omitted.

    Output:
        True when upstream verification and the requested feature lifecycle
        complete successfully.

    Failures:
        Propagates configuration, upstream, workspace, and plugin errors.
        Does not silently reuse an unverified upstream checkout.

    Side effects:
        May acquire pristine upstream, create an isolated workspace, and
        install/remove a feature. Never modifies pristine upstream.
    """
    active_config = config if config is not None else load_config()
    resolved_paths = resolve_paths(active_config)
    paths = workspace_paths(
        workspace_name,
        paths=resolved_paths,
    )
    feature_root = resolved_paths.features

    paths["root"].mkdir(parents=True, exist_ok=True)

    print(f"\n=== Live Workspace Test: '{workspace_name}' ===")

    manifest = acquire_upstream(
        paths["upstream"],
        paths["upstream_manifest"],
        config=active_config,
    )

    print(
        "  [OK] Pristine upstream verified "
        f"({manifest['commit'][:12]}, {len(manifest['files'])} files)"
    )

    created = prepare_workspace(
        paths,
        config=active_config,
    )

    status = "created" if created else "reused"
    print(f"  [OK] Test workspace {status}: {paths['workspace']}")

    if feature_id is not None:
        print(
            f"  -> Testing feature '{feature_id}' "
            f"on workspace '{workspace_name}'..."
        )

        plugin = install_plugin(
            feature_id,
            paths,
            feature_root=feature_root,
        )

        print(
            f"  [OK] Installed '{plugin.id}' "
            f"(requires_build={plugin.requires_build})"
        )

        verify_plugin(
            feature_id,
            paths,
            feature_root=feature_root,
        )

        print(f"  [OK] Verified '{plugin.id}'")

        if not keep_installed:
            remove_plugin(
                feature_id,
                paths,
                feature_root=feature_root,
            )
            print(f"  [OK] Cleanly removed '{plugin.id}'")

    verify_existing_source(
        paths["upstream"],
        paths["upstream_manifest"],
        config=active_config,
    )

    print("  [OK] Pristine upstream hash check passed after test.")

    return True

