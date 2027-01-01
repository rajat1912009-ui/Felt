
from __future__ import annotations

import fcntl
import json
import re
import shutil
import uuid
import stat
from contextlib import contextmanager
from pathlib import Path, PurePosixPath
from typing import Iterator, Sequence

from .ledger import (
    LedgerError,
    atomic_write,
    decode_ledger,
    empty_ledger,
    encode_ledger,
    sha256,
)


class IntegrationError(RuntimeError):
    """An integration operation cannot be completed safely."""


_FEATURE_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
_KEY_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_.-]*$")


class IntegrationContext:
    """
    Stage and manage one feature's contributions to an assembled workspace.

    Ownership model:
    - add_file() / add_bytes()   -> Exclusive file (owned by one feature).
    - ensure_shared_file()       -> Shared territory (created if absent, ref-counted across features, accepts blocks).
    - add_block()                -> Marked contribution inside any upstream or shared_file target.
    - replace_text()             -> Exact, reversible fragment replacement inside an existing file.
    """


    def __init__(
        self,
        target: str | Path,
        feature: str,
        *,
        state_home: str | Path,
    ) -> None:
        """
        Bind one integration context to an explicit target and state directory.

        Input:
            target: Existing workspace directory receiving feature contributions.
            feature: Lowercase feature identifier recorded in the ledger.
            state_home: Exact per-target state directory supplied by UrielPaths.
                       Despite the legacy name, this is no longer a parent
                       directory that IntegrationContext appends paths to.

        Output:
            An IntegrationContext with ledger, lock, and transaction paths
            rooted directly in state_home.

        Failures:
            Raises IntegrationError for invalid identifiers, missing targets,
            invalid directories, or overlapping target/state locations.

        Side effects:
            Resolves paths only. The state directory is created when an operation
            acquires the integration lock.
        """
        if not isinstance(feature, str) or not _FEATURE_RE.fullmatch(feature):
            raise IntegrationError(f"Invalid feature identifier: {feature!r}")

        try:
            self.target = Path(target).expanduser().resolve(strict=True)
        except (OSError, RuntimeError) as exc:
            raise IntegrationError(
                f"Could not resolve workspace: {target}"
            ) from exc

        if not self.target.is_dir():
            raise IntegrationError(f"Workspace is not a directory: {self.target}")

        if state_home is None:
            raise IntegrationError("An explicit target state directory is required.")

        try:
            self.state_home = Path(state_home).expanduser().resolve(strict=False)
        except (OSError, RuntimeError) as exc:
            raise IntegrationError(
                f"Could not resolve target state directory: {state_home}"
            ) from exc

        if (
            self.state_home == self.target
            or self.state_home in self.target.parents
            or self.target in self.state_home.parents
        ):
            raise IntegrationError(
                "Target workspace and integration state directory must not overlap: "
                f"workspace={self.target}, state={self.state_home}"
            )

        if self.state_home.exists() and not self.state_home.is_dir():
            raise IntegrationError(
                f"Integration state path is not a directory: {self.state_home}"
            )

        self.feature = feature
        self.ledger_path = self.state_home / "ledger.json"
        self.transactions_dir = self.state_home / "transactions"
        self.lock_path = self.state_home / "lock"

        self._staged: dict[str, bytes | None] = {}
        self._staged_modes: dict[str, int] = {}
        self._originals: dict[str, tuple[bool, bytes, int]] = {}
        self._original_times: dict[str, tuple[int, int] | None] = {}
        self._entries: list[dict] = []
        self._entry_ids: set[str] = set()
        self._exclusive_file_paths: set[str] = set()
        self._staged_replacements: dict[str, list[tuple[int, int, str, str]]] = {}


    # ------------------------------------------------------------------
    # Staging API
    # ------------------------------------------------------------------

    def add_file(
        self,
        source: str | Path,
        relative_path: str | Path,
    ) -> None:
        """Stage a feature-exclusive file from disk."""
        source_path = Path(source)

        if source_path.is_symlink() or not source_path.is_file():
            raise IntegrationError(
                f"Payload source must be a regular file: {source_path}"
            )

        data = source_path.read_bytes()
        mode = source_path.stat().st_mode & 0o777
        self.add_bytes(relative_path, data, mode=mode)

    def add_bytes(
        self,
        relative_path: str | Path,
        data: bytes,
        *,
        mode: int = 0o644,
    ) -> None:
        """Stage a feature-exclusive file from raw bytes."""
        if not isinstance(data, bytes):
            raise IntegrationError("add_bytes() expects bytes.")

        if not isinstance(mode, int) or mode < 0 or mode > 0o777:
            raise IntegrationError(f"Invalid file mode: {mode!r}")

        relative = self._relative(relative_path)

        if relative in self._staged:
            raise IntegrationError(f"Path has already been staged: {relative}")

        snapshot = self._snapshot(relative)

        if snapshot[0]:
            raise IntegrationError(
                f"Refusing to overwrite an existing file: {relative}"
            )

        self._originals[relative] = snapshot
        self._staged[relative] = data
        self._staged_modes[relative] = mode
        self._exclusive_file_paths.add(relative)

        self._add_entry({
            "id": f"{self.feature}:file:{relative}",
            "feature": self.feature,
            "path": relative,
            "kind": "file",
            "sha256": sha256(data),
        })

    def ensure_shared_file(
        self,
        source: str | Path,
        relative_path: str | Path,
    ) -> None:
        """
        Ensure a shared-territory file exists from a template payload.

        If the file does not exist yet, it is created. If it already exists
        (created by another plugin or upstream), it is left untouched and
        this feature registers as a co-owner. Other features may freely
        `add_block()` into shared files.
        """
        source_path = Path(source)

        if source_path.is_symlink() or not source_path.is_file():
            raise IntegrationError(
                f"Shared template payload must be a regular file: {source_path}"
            )

        data = source_path.read_bytes()
        mode = source_path.stat().st_mode & 0o777
        self.ensure_shared_bytes(relative_path, data, mode=mode)

    def ensure_shared_bytes(
        self,
        relative_path: str | Path,
        data: bytes,
        *,
        mode: int = 0o644,
    ) -> None:
        """Ensure a shared-territory file exists from raw bytes."""
        if not isinstance(data, bytes):
            raise IntegrationError("ensure_shared_bytes() expects bytes.")

        if not isinstance(mode, int) or mode < 0 or mode > 0o777:
            raise IntegrationError(f"Invalid file mode: {mode!r}")

        relative = self._relative(relative_path)
        snapshot = self._snapshot(relative)

        if relative not in self._originals:
            self._originals[relative] = snapshot

        # Only stage creation if the file does not exist on disk or in staging.
        if not snapshot[0] and relative not in self._staged:
            self._staged[relative] = data
            self._staged_modes[relative] = mode

        self._add_entry({
            "id": f"{self.feature}:shared_file:{relative}",
            "feature": self.feature,
            "path": relative,
            "kind": "shared_file",
            "sha256": sha256(data),
        })

    def add_block(
        self,
        relative_path: str | Path,
        *,
        key: str,
        anchor: str | Sequence[str],
        body: str,
        position: str = "after",
        comment: str = "//",
        regex: bool = False,
    ) -> None:
        """Stage a uniquely marked, independently removable text block."""
        if not _KEY_RE.fullmatch(key):
            raise IntegrationError(f"Invalid block key: {key!r}")

        if position not in {"before", "after"}:
            raise IntegrationError(
                f"position must be 'before' or 'after', got {position!r}"
            )

        if not isinstance(body, str) or not body:
            raise IntegrationError("Block body must be a non-empty string.")

        if not isinstance(comment, str) or not comment or "\n" in comment or "\r" in comment:
            raise IntegrationError(f"Invalid comment prefix: {comment!r}")

        anchors = [anchor] if isinstance(anchor, str) else list(anchor)
        if not anchors or not all(isinstance(a, str) and a for a in anchors):
            raise IntegrationError("Anchor must be a non-empty string or sequence of strings.")

        relative = self._relative(relative_path)

        if relative in self._exclusive_file_paths:
            raise IntegrationError(
                f"Cannot insert a block into a staged exclusive file: {relative}"
            )

        working_bytes = self._working_bytes(relative)
        try:
            text = working_bytes.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise IntegrationError(f"Target file is not valid UTF-8: {relative}") from exc

        start_marker = f"{comment} >>> URIEL:{self.feature}:{key} >>>"
        end_marker = f"{comment} <<< URIEL:{self.feature}:{key} <<<"

        if start_marker in text or end_marker in text:
            raise IntegrationError(
                f"Managed block markers already exist in {relative}: {key}"
            )

        anchor_start, anchor_end = self._locate_anchor(
            text, anchors, relative, regex=regex
        )

        normalized_body = body if body.endswith("\n") else f"{body}\n"
        block = f"{start_marker}\n{normalized_body}{end_marker}\n"

        if position == "before":
            line_start = text.rfind("\n", 0, anchor_start)
            insertion_point = 0 if line_start == -1 else line_start + 1
            updated = text[:insertion_point] + block + text[insertion_point:]
        else:
            if text[:anchor_end].endswith(("\n", "\r")):
                insertion_point = anchor_end
            elif text[anchor_end:].startswith("\r\n"):
                insertion_point = anchor_end + 2
            elif text[anchor_end:].startswith("\n"):
                insertion_point = anchor_end + 1
            else:
                next_newline = text.find("\n", anchor_end)
                if next_newline == -1:
                    insertion_point = len(text)
                    block = f"\n{block}"
                else:
                    insertion_point = next_newline + 1
            updated = text[:insertion_point] + block + text[insertion_point:]

        self._staged[relative] = updated.encode("utf-8")
        self._add_entry({
            "id": f"{self.feature}:block:{relative}:{key}",
            "feature": self.feature,
            "path": relative,
            "kind": "block",
            "start": start_marker,
            "end": end_marker,
            "sha256": sha256(block.lstrip("\n").encode("utf-8")),
        })

    def replace_text(
        self,
        relative_path: str | Path,
        *,
        key: str,
        before: str,
        after: str,
    ) -> None:
        """
        Stage a transactional, reversible exact-fragment replacement.

        Requirements:
        - `before` must match exactly once in the working file.
        - `after` must be non-empty and unique in the resulting file so
          verification and removal remain unambiguous.
        - Must not overlap any other staged or committed replacement/block.
        """
        if not _KEY_RE.fullmatch(key):
            raise IntegrationError(f"Invalid replacement key: {key!r}")

        if not isinstance(before, str) or not before:
            raise IntegrationError(
                "Replacement 'before' fragment must be a non-empty string."
            )

        if not isinstance(after, str) or not after:
            raise IntegrationError(
                "Replacement 'after' fragment must be a non-empty string; "
                "include surrounding context if deleting a sub-expression."
            )

        if before == after:
            raise IntegrationError(
                f"Replacement 'before' and 'after' are identical for key {key!r}."
            )

        relative = self._relative(relative_path)

        if relative in self._exclusive_file_paths:
            raise IntegrationError(
                f"Cannot apply replace_text to a staged exclusive file: {relative}"
            )

        working_bytes = self._working_bytes(relative)
        try:
            text = working_bytes.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise IntegrationError(f"Target file is not valid UTF-8: {relative}") from exc

        match_count = text.count(before)
        if match_count != 1:
            raise IntegrationError(
                f"Expected exactly one match for replacement {key!r} in {relative}; "
                f"found {match_count}."
            )

        start = text.index(before)
        end = start + len(before)

        # Reject overlap with any replacement already staged in this context.
        spans = self._staged_replacements.setdefault(relative, [])
        for existing_start, existing_end, _, _ in spans:
            if start < existing_end and existing_start < end:
                raise IntegrationError(
                    f"Overlapping replacement {key!r} in {relative}."
                )

        updated = text[:start] + after + text[end:]

        if updated.count(after) != 1:
            raise IntegrationError(
                f"Replacement 'after' fragment for {key!r} in {relative} is not unique "
                f"(found {updated.count(after)} matches); include more surrounding context."
            )

        # Shift previously recorded spans that lie after this edit, then record ours.
        delta = len(after) - len(before)
        shifted: list[tuple[int, int, str, str]] = []
        for s, e, old_b, old_a in spans:
            if s >= end:
                shifted.append((s + delta, e + delta, old_b, old_a))
            else:
                shifted.append((s, e, old_b, old_a))
        shifted.append((start, start + len(after), before, after))
        self._staged_replacements[relative] = shifted

        self._staged[relative] = updated.encode("utf-8")
        self._add_entry({
            "id": f"{self.feature}:replace:{relative}:{key}",
            "feature": self.feature,
            "path": relative,
            "kind": "replace",
            "before": before,
            "after": after,
            "sha256": sha256(after.encode("utf-8")),
        })

    # ------------------------------------------------------------------
    # Lifecycle API
    # ------------------------------------------------------------------

    def install(self) -> None:
        """Apply all staged contributions as one atomic transaction."""
        if not self._entries:
            raise IntegrationError("Nothing has been staged for installation.")

        with self._lock():
            self._recover_locked()

            ledger, ledger_exists = self._read_ledger()
            existing = ledger["contributions"]

            if any(item["feature"] == self.feature for item in existing):
                raise IntegrationError(
                    f"Feature is already installed: {self.feature}"
                )

            existing_ids = {item["id"] for item in existing}
            collisions = self._entry_ids & existing_ids
            if collisions:
                raise IntegrationError(
                    "Contribution ID collision: " + ", ".join(sorted(collisions))
                )

            # Exclusive files cannot be patched or claimed as shared by another feature.
            exclusive_files = {
                item["path"]
                for item in existing
                if item["kind"] == "file"
            }

            for item in self._entries:
                if (
                    item["kind"] in {"block", "shared_file", "replace"}
                    and item["path"] in exclusive_files
                ):
                    raise IntegrationError(
                        "Cannot modify or share another feature's exclusively "
                        f"owned file: {item['path']}"
                    )

            self._check_replacement_overlaps(existing)

            operations = self._build_operations()

            after_ledger = {
                "schema": ledger["schema"],
                "contributions": existing + self._entries,
            }

            self._commit_locked(
                operations,
                ledger_before_exists=ledger_exists,
                ledger_before=(
                    self.ledger_path.read_bytes() if ledger_exists else b""
                ),
                ledger_after=encode_ledger(after_ledger),
            )

    def verify(self) -> None:
        """Verify this feature's contributions or raise IntegrationError."""
        with self._lock():
            self._recover_locked()

            ledger, _ = self._read_ledger()
            entries = [
                item
                for item in ledger["contributions"]
                if item["feature"] == self.feature
            ]

            if not entries:
                raise IntegrationError(f"Feature is not installed: {self.feature}")

            self._verify_entries(entries, context="Integrity verification failed")

    def remove(self) -> None:
        """
        Remove this feature's contributions.

        Modified contributions are never silently overwritten or removed.
        Shared-territory files are only deleted if no other feature references them.
        """
        with self._lock():
            self._recover_locked()

            ledger, ledger_exists = self._read_ledger()

            owned = [
                item
                for item in ledger["contributions"]
                if item["feature"] == self.feature
            ]

            if not owned:
                raise IntegrationError(f"Feature is not installed: {self.feature}")

            self._verify_entries(
                owned, context="Refusing to remove modified contributions"
            )

            working: dict[str, bytes | None] = {}
            modes: dict[str, int] = {}
            originals: dict[str, tuple[bool, bytes, int]] = {}
            times_map: dict[str, tuple[int, int] | None] = {}

            for item in owned:
                relative = item["path"]
                if relative in originals:
                    continue

                snapshot = self._snapshot(relative)
                if not snapshot[0]:
                    raise IntegrationError(
                        f"Contribution target disappeared: {relative}"
                    )

                originals[relative] = snapshot
                working[relative] = snapshot[1]
                modes[relative] = snapshot[2]
                times_map[relative] = self._original_times.get(relative)

            # Process blocks and replacements first so that if a feature both created
            # a shared_file and edited it, edits are cleanly reverted before deciding
            # whether the shared_file itself should be deleted.
            block_items = [i for i in owned if i["kind"] == "block"]
            replace_items = [i for i in owned if i["kind"] == "replace"]
            file_items = [i for i in owned if i["kind"] in {"file", "shared_file"}]

            for item in block_items:
                relative = item["path"]
                current = working[relative]
                assert current is not None

                try:
                    text = current.decode("utf-8")
                except UnicodeDecodeError as exc:
                    raise IntegrationError(
                        f"Cannot remove block from non-UTF-8 file: {relative}"
                    ) from exc

                text = self._remove_block(text, item["start"], item["end"])
                working[relative] = text.encode("utf-8")

            for item in reversed(replace_items):
                relative = item["path"]
                current = working[relative]
                assert current is not None

                try:
                    text = current.decode("utf-8")
                except UnicodeDecodeError as exc:
                    raise IntegrationError(
                        f"Cannot revert replacement in non-UTF-8 file: {relative}"
                    ) from exc

                if text.count(item["after"]) != 1:
                    raise IntegrationError(
                        f"Refusing to revert replacement {item['id']} in {relative}: "
                        "replacement region is missing or ambiguous."
                    )

                restored = text.replace(item["after"], item["before"], 1)
                working[relative] = restored.encode("utf-8")

            for item in file_items:
                relative = item["path"]
                other_refs = [
                    other
                    for other in ledger["contributions"]
                    if (
                        other["path"] == relative
                        and other["feature"] != self.feature
                    )
                ]

                if item["kind"] == "file":
                    if other_refs:
                        raise IntegrationError(
                            f"Cannot remove {relative}: other contributions "
                            "still reference this feature-owned file."
                        )
                    working[relative] = None
                else:
                    # shared_file: delete only if nobody else still needs it
                    if not other_refs:
                        working[relative] = None

            operations = []
            for relative, after in working.items():
                before_exists, before, before_mode = originals[relative]
                # Skip no-op writes (e.g., shared_file kept untouched for another plugin)
                if after is not None and after == before:
                    continue

                operations.append({
                    "path": relative,
                    "before_exists": before_exists,
                    "before": before,
                    "before_mode": before_mode,
                    "before_times": times_map.get(relative),
                    "after_exists": after is not None,
                    "after": after if after is not None else b"",
                    "after_mode": modes[relative],
                })

            remaining = [
                item
                for item in ledger["contributions"]
                if item["feature"] != self.feature
            ]

            after_ledger = {
                "schema": ledger["schema"],
                "contributions": remaining,
            }

            self._commit_locked(
                operations,
                ledger_before_exists=ledger_exists,
                ledger_before=(
                    self.ledger_path.read_bytes() if ledger_exists else b""
                ),
                ledger_after=encode_ledger(after_ledger),
            )

    def recover(self) -> None:
        """Recover or clean up interrupted transactions."""
        with self._lock():
            self._recover_locked()

    def list_installed_features(self) -> list[str]:
        """Return sorted list of feature IDs currently recorded in the ledger."""
        with self._lock():
            self._recover_locked()
            ledger, _ = self._read_ledger()
            return sorted({item["feature"] for item in ledger["contributions"]})

    # ------------------------------------------------------------------
    # Validation & path helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _locate_anchor(
        text: str,
        anchors: list[str],
        relative: str,
        *,
        regex: bool,
    ) -> tuple[int, int]:
        attempts: list[str] = []

        for pattern in anchors:
            if regex:
                try:
                    matches = list(re.finditer(pattern, text, re.MULTILINE))
                except re.error as exc:
                    raise IntegrationError(
                        f"Invalid regex anchor in {relative}: {pattern!r} ({exc})"
                    ) from exc

                if len(matches) == 1:
                    return matches[0].start(), matches[0].end()
                attempts.append(f"{pattern!r} (found {len(matches)})")
            else:
                count = text.count(pattern)
                if count == 1:
                    idx = text.index(pattern)
                    return idx, idx + len(pattern)
                attempts.append(f"{pattern!r} (found {count})")

        raise IntegrationError(
            f"Expected exactly one anchor match in {relative}; "
            "tried: " + "; ".join(attempts)
        )

    def _check_replacement_overlaps(self, existing: list[dict]) -> None:
        """Ensure staged replacements do not overlap or invalidate committed entries."""
        staged_by_path: dict[str, list[dict]] = {}
        for item in self._entries:
            if item["kind"] == "replace":
                staged_by_path.setdefault(item["path"], []).append(item)

        for relative, new_items in staged_by_path.items():
            other_entries = [
                item
                for item in existing
                if item["path"] == relative and item["kind"] in {"block", "replace"}
            ]
            if not other_entries:
                continue

            orig_text = self._originals[relative][1].decode("utf-8")
            staged_bytes = self._staged[relative]
            assert staged_bytes is not None
            final_text = staged_bytes.decode("utf-8")

            for other in other_entries:
                if other["kind"] == "replace":
                    if orig_text.count(other["after"]) != 1:
                        raise IntegrationError(
                            f"Existing replacement {other['id']} in {relative} is damaged."
                        )
                    o_start = orig_text.index(other["after"])
                    o_end = o_start + len(other["after"])
                else:
                    blk = self._extract_block(orig_text, other["start"], other["end"])
                    o_start = orig_text.index(blk)
                    o_end = o_start + len(blk)

                for new_item in new_items:
                    if orig_text.count(new_item["before"]) == 1:
                        n_start = orig_text.index(new_item["before"])
                        n_end = n_start + len(new_item["before"])
                        if n_start < o_end and o_start < n_end:
                            raise IntegrationError(
                                f"Replacement {new_item['id']} overlaps existing "
                                f"contribution {other['id']} in {relative}."
                            )

                # Confirm the existing contribution still verifies cleanly after our edit.
                if other["kind"] == "replace":
                    if final_text.count(other["after"]) != 1:
                        raise IntegrationError(
                            f"Staged replacement in {relative} conflicts with "
                            f"existing replacement {other['id']}."
                        )
                else:
                    try:
                        blk_after = self._extract_block(
                            final_text, other["start"], other["end"]
                        )
                    except IntegrationError as exc:
                        raise IntegrationError(
                            f"Staged replacement in {relative} damaged "
                            f"existing block {other['id']}."
                        ) from exc
                    if sha256(blk_after.encode("utf-8")) != other["sha256"]:
                        raise IntegrationError(
                            f"Staged replacement in {relative} modified "
                            f"existing block {other['id']}."
                        )

    def _add_entry(self, entry: dict) -> None:
        entry_id = entry["id"]
        if entry_id in self._entry_ids:
            raise IntegrationError(f"Duplicate staged contribution: {entry_id}")
        self._entry_ids.add(entry_id)
        self._entries.append(entry)

    def _relative(self, value: str | Path) -> str:
        raw = str(value)
        if not raw or "\\" in raw or "\x00" in raw or raw.startswith("/"):
            raise IntegrationError(f"Invalid workspace path: {raw!r}")

        parts = raw.split("/")
        if any(part in {"", ".", ".."} for part in parts):
            raise IntegrationError(
                f"Workspace path contains an unsafe component: {raw!r}"
            )

        path = PurePosixPath(raw)
        current = self.target
        for part in path.parts:
            current = current / part
            if current.is_symlink():
                raise IntegrationError(
                    f"Symlinks are not allowed in managed paths: {raw}"
                )

        try:
            current.resolve(strict=False).relative_to(self.target)
        except ValueError as exc:
            raise IntegrationError(f"Path escapes the workspace: {raw}") from exc

        return path.as_posix()

    def _target_path(self, relative: str) -> Path:
        safe_relative = self._relative(relative)
        return self.target.joinpath(*PurePosixPath(safe_relative).parts)

    def _prune_empty_parents(self, path: Path) -> None:
        """Remove empty parent directories left behind after unlinking a file."""
        parent = path.parent
        while parent != self.target and self.target in parent.parents:
            if parent.is_symlink() or not parent.is_dir():
                break
            try:
                parent.rmdir()
            except OSError:
                break
            parent = parent.parent

    def _snapshot(self, relative: str) -> tuple[bool, bytes, int]:
        path = self._target_path(relative)
        if path.is_symlink():
            raise IntegrationError(f"Refusing to follow symlink: {relative}")

        try:
            info = path.stat()
        except FileNotFoundError:
            self._original_times.setdefault(relative, None)
            return False, b"", 0o644

        if not path.is_file():
            raise IntegrationError(f"Target is not a regular file: {relative}")

        self._original_times.setdefault(relative, (info.st_atime_ns, info.st_mtime_ns))
        return True, path.read_bytes(), info.st_mode & 0o777

    def _read_target(self, relative: str) -> bytes:
        exists, data, _ = self._snapshot(relative)
        if not exists:
            raise FileNotFoundError(relative)
        return data

    def _working_bytes(self, relative: str) -> bytes:
        if relative not in self._originals:
            self._originals[relative] = self._snapshot(relative)

        if relative in self._staged:
            staged = self._staged[relative]
            if staged is None:
                raise IntegrationError(
                    f"Cannot edit a staged deletion: {relative}"
                )
            return staged

        exists, data, _ = self._originals[relative]
        if not exists:
            raise IntegrationError(
                f"Cannot modify a missing file: {relative}"
            )
        return data

    def _build_operations(self) -> list[dict]:
        operations = []
        for relative, after in self._staged.items():
            before_exists, before, before_mode = self._originals[relative]
            operations.append({
                "path": relative,
                "before_exists": before_exists,
                "before": before,
                "before_mode": before_mode,
                "before_times": self._original_times.get(relative),
                "after_exists": after is not None,
                "after": after if after is not None else b"",
                "after_mode": self._staged_modes.get(relative, before_mode),
            })
        return operations

    @staticmethod
    def _extract_block(text: str, start: str, end: str) -> str:
        if text.count(start) != 1 or text.count(end) != 1:
            raise IntegrationError(
                "Managed block markers are missing or duplicated."
            )

        start_index = text.index(start)
        end_index = text.index(end)
        if end_index < start_index:
            raise IntegrationError("Managed block markers are reversed.")

        end_index += len(end)
        if text.startswith("\r\n", end_index):
            end_index += 2
        elif text.startswith("\n", end_index):
            end_index += 1

        return text[start_index:end_index]

    @classmethod
    def _remove_block(cls, text: str, start: str, end: str) -> str:
        block = cls._extract_block(text, start, end)
        return text.replace(block, "", 1)

    def _verify_entries(
        self,
        entries: list[dict],
        *,
        context: str = "Integrity verification failed",
    ) -> None:
        errors: list[str] = []

        for item in entries:
            relative = item["path"]

            try:
                current = self._read_target(relative)
            except (OSError, IntegrationError) as exc:
                errors.append(f"{relative}: {exc}")
                continue

            if item["kind"] == "file":
                if sha256(current) != item["sha256"]:
                    errors.append(f"{relative}: file was modified")
                continue

            if item["kind"] == "shared_file":
                # Shared territory files may contain blocks from other features,
                # so we verify presence rather than full-file hash.
                continue

            if item["kind"] == "replace":
                try:
                    text = current.decode("utf-8")
                except UnicodeDecodeError as exc:
                    errors.append(f"{relative}: {exc}")
                    continue

                if sha256(item["after"].encode("utf-8")) != item["sha256"]:
                    errors.append(f"{relative}: ledger hash mismatch for {item['id']}")
                    continue

                count = text.count(item["after"])
                if count == 0:
                    errors.append(
                        f"{relative}: managed replacement was modified or removed ({item['id']})"
                    )
                elif count > 1:
                    errors.append(
                        f"{relative}: managed replacement is ambiguous ({count} matches for {item['id']})"
                    )
                continue

            try:
                block = self._extract_block(
                    current.decode("utf-8"),
                    item["start"],
                    item["end"],
                )
            except (UnicodeDecodeError, IntegrationError) as exc:
                errors.append(f"{relative}: {exc}")
                continue

            if sha256(block.encode("utf-8")) != item["sha256"]:
                errors.append(f"{relative}: managed block was modified")

        if errors:
            raise IntegrationError(
                f"{context}:\n  " + "\n  ".join(errors)
            )

    # ------------------------------------------------------------------
    # Ledger and locking
    # ------------------------------------------------------------------
    @contextmanager
    def _lock(self) -> Iterator[None]:
        """
        Acquire the exclusive integration-state lock.

        Input:
            None. Uses this context's configured state directory.

        Output:
            A context manager yielding while the lock is held.

        Failures:
            Raises IntegrationError if the state directory, lock file,
            or flock operation cannot be accessed.

        Side effects:
            Creates the state directory and lock file when necessary.
            Releases the lock after the protected operation completes.
        """
        try:
            self.state_home.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise IntegrationError(
                f"Could not create integration state directory "
                f"{self.state_home}: {exc}"
            ) from exc

        if self.lock_path.is_symlink():
            raise IntegrationError(
                f"Lock path must not be a symlink: {self.lock_path}"
            )

        try:
            stream = self.lock_path.open("a+b")
        except OSError as exc:
            raise IntegrationError(
                f"Could not open integration lock {self.lock_path}: {exc}"
            ) from exc

        with stream:
            try:
                fcntl.flock(stream.fileno(), fcntl.LOCK_EX)
            except OSError as exc:
                raise IntegrationError(
                    f"Could not acquire integration lock "
                    f"{self.lock_path}: {exc}"
                ) from exc

            try:
                yield
            finally:
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)

    def _read_ledger(self) -> tuple[dict, bool]:
        """Read and validate the integration ledger.

        Input:
            None. Uses this context's configured ledger_path.

        Output:
            A tuple containing the validated ledger and whether the file existed.
            A missing ledger returns an empty ledger and False.

        Failures:
            Raises IntegrationError for symlinks, non-regular files, filesystem
            errors, malformed JSON, or unsupported ledger schemas.

        Side effects:
            Reads the ledger file only.
        """
        if self.ledger_path.is_symlink():
            raise IntegrationError(
                f"Integration ledger must not be a symlink: {self.ledger_path}"
            )

        try:
            ledger_stat = self.ledger_path.lstat()
        except FileNotFoundError:
            return empty_ledger(), False
        except OSError as exc:
            raise IntegrationError(
                f"Could not inspect integration ledger {self.ledger_path}: {exc}"
            ) from exc

        if not stat.S_ISREG(ledger_stat.st_mode):
            raise IntegrationError(
                f"Integration ledger is not a regular file: {self.ledger_path}"
            )

        try:
            ledger_bytes = self.ledger_path.read_bytes()
        except OSError as exc:
            raise IntegrationError(
                f"Could not read integration ledger {self.ledger_path}: {exc}"
            ) from exc

        try:
            return decode_ledger(ledger_bytes), True
        except LedgerError as exc:
            raise IntegrationError(
                f"Integration ledger is invalid at {self.ledger_path}: {exc}"
            ) from exc

    # ------------------------------------------------------------------
    # Transaction engine (journaled atomic commit + rollback)
    # ------------------------------------------------------------------

    def _commit_locked(
        self,
        operations: list[dict],
        *,
        ledger_before_exists: bool,
        ledger_before: bytes,
        ledger_after: bytes,
    ) -> None:
        expected_ledger = (
            (True, sha256(ledger_before))
            if ledger_before_exists
            else (False, None)
        )

        if self._current_state(self.ledger_path) != expected_ledger:
            raise IntegrationError("Ledger changed during the operation.")

        for operation in operations:
            path = self._target_path(operation["path"])
            expected = (
                operation["before_exists"],
                (
                    sha256(operation["before"])
                    if operation["before_exists"]
                    else None
                ),
            )
            if self._current_state(path) != expected:
                raise IntegrationError(
                    f"Target changed during the operation: {operation['path']}"
                )

        self.transactions_dir.mkdir(parents=True, exist_ok=True)
        transaction_id = uuid.uuid4().hex
        transaction_dir = self.transactions_dir / transaction_id
        transaction_dir.mkdir(exist_ok=False)

        journal_operations = []

        try:
            for index, operation in enumerate(operations):
                before_name = f"before-{index}.bin"
                after_name = f"after-{index}.bin"

                if operation["before_exists"]:
                    atomic_write(
                        transaction_dir / before_name,
                        operation["before"],
                        operation["before_mode"],
                    )

                if operation["after_exists"]:
                    atomic_write(
                        transaction_dir / after_name,
                        operation["after"],
                        operation["after_mode"],
                    )

                before_times = operation.get("before_times")
                journal_operations.append({
                    "path": operation["path"],
                    "before_exists": operation["before_exists"],
                    "before_sha256": (
                        sha256(operation["before"])
                        if operation["before_exists"]
                        else None
                    ),
                    "before_mode": operation["before_mode"],
                    "before_times": list(before_times) if before_times else None,
                    "before_blob": before_name if operation["before_exists"] else None,
                    "after_exists": operation["after_exists"],
                    "after_sha256": (
                        sha256(operation["after"])
                        if operation["after_exists"]
                        else None
                    ),
                    "after_mode": operation["after_mode"],
                    "after_blob": after_name if operation["after_exists"] else None,
                })

            if ledger_before_exists:
                atomic_write(
                    transaction_dir / "ledger-before.bin",
                    ledger_before,
                )

            atomic_write(transaction_dir / "ledger-after.bin", ledger_after)

            journal = {
                "schema": 1,
                "status": "prepared",
                "ledger_before_exists": ledger_before_exists,
                "ledger_before_sha256": (
                    sha256(ledger_before) if ledger_before_exists else None
                ),
                "ledger_after_sha256": sha256(ledger_after),
                "operations": journal_operations,
            }

            self._write_journal(transaction_dir, journal)

            for operation in operations:
                path = self._target_path(operation["path"])
                if operation["after_exists"]:
                    atomic_write(
                        path,
                        operation["after"],
                        operation["after_mode"],
                    )
                else:
                    path.unlink(missing_ok=True)
                    self._prune_empty_parents(path)

            atomic_write(self.ledger_path, ledger_after)

            journal["status"] = "committed"
            self._write_journal(transaction_dir, journal)

            shutil.rmtree(transaction_dir, ignore_errors=True)

        except BaseException:
            journal_path = transaction_dir / "journal.json"
            if not journal_path.exists():
                shutil.rmtree(transaction_dir, ignore_errors=True)
                raise

            try:
                journal = json.loads(journal_path.read_text("utf-8"))
                if journal.get("status") == "prepared":
                    self._rollback_transaction(transaction_dir, journal)
                elif journal.get("status") == "committed":
                    shutil.rmtree(transaction_dir, ignore_errors=True)
                else:
                    raise IntegrationError(
                        "Transaction journal has an unknown state."
                    )
            except BaseException as rollback_error:
                raise IntegrationError(
                    "Transaction failed and rollback could not complete. "
                    f"Recovery data was preserved at {transaction_dir}: "
                    f"{rollback_error}"
                ) from rollback_error

            raise

    @staticmethod
    def _write_journal(transaction_dir: Path, journal: dict) -> None:
        data = (json.dumps(journal, indent=2, sort_keys=True) + "\n").encode("utf-8")
        atomic_write(transaction_dir / "journal.json", data)

    def _recover_locked(self) -> None:
        if not self.transactions_dir.exists():
            return

        if self.transactions_dir.is_symlink():
            raise IntegrationError(
                "Transactions directory must not be a symlink."
            )

        for transaction_dir in sorted(self.transactions_dir.iterdir()):
            if transaction_dir.is_symlink():
                raise IntegrationError(
                    f"Transaction path is a symlink: {transaction_dir}"
                )
            if not transaction_dir.is_dir():
                continue

            journal_path = transaction_dir / "journal.json"
            if not journal_path.exists():
                shutil.rmtree(transaction_dir)
                continue

            try:
                journal = json.loads(journal_path.read_text("utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                raise IntegrationError(
                    f"Cannot read transaction journal: {journal_path}"
                ) from exc

            status = journal.get("status")
            if status == "committed":
                shutil.rmtree(transaction_dir)
            elif status == "prepared":
                self._rollback_transaction(transaction_dir, journal)
            else:
                raise IntegrationError(
                    f"Unknown transaction state in {journal_path}: {status!r}"
                )

    def _rollback_transaction(
        self,
        transaction_dir: Path,
        journal: dict,
    ) -> None:
        if journal.get("schema") != 1:
            raise IntegrationError("Unsupported transaction journal schema.")

        ledger_state = self._current_state(self.ledger_path)
        allowed_ledger_states = {
            (journal["ledger_before_exists"], journal["ledger_before_sha256"]),
            (True, journal["ledger_after_sha256"]),
        }

        if ledger_state not in allowed_ledger_states:
            raise IntegrationError(
                "Cannot recover: ledger changed outside the transaction."
            )

        ledger_before = None
        if journal["ledger_before_exists"]:
            ledger_blob = transaction_dir / "ledger-before.bin"
            if ledger_blob.is_symlink() or not ledger_blob.is_file():
                raise IntegrationError(
                    "Transaction ledger before-image is missing."
                )
            ledger_before = ledger_blob.read_bytes()
            if sha256(ledger_before) != journal["ledger_before_sha256"]:
                raise IntegrationError(
                    "Transaction ledger before-image is corrupted."
                )

        operations = journal.get("operations")
        if not isinstance(operations, list):
            raise IntegrationError("Transaction journal has invalid operations.")

        validated = []
        for operation in operations:
            relative = operation["path"]
            path = self._target_path(relative)
            current = self._current_state(path)

            before_state = (operation["before_exists"], operation["before_sha256"])
            after_state = (operation["after_exists"], operation["after_sha256"])

            if current not in {before_state, after_state}:
                raise IntegrationError(
                    "Cannot recover: target changed outside the transaction: "
                    f"{relative}"
                )

            before_data = None
            if operation["before_exists"]:
                blob_name = operation["before_blob"]
                if not isinstance(blob_name, str) or Path(blob_name).name != blob_name:
                    raise IntegrationError(
                        f"Invalid before-image name for {relative}."
                    )
                blob_path = transaction_dir / blob_name
                if blob_path.is_symlink() or not blob_path.is_file():
                    raise IntegrationError(
                        f"Before-image is missing for {relative}."
                    )
                before_data = blob_path.read_bytes()
                if sha256(before_data) != operation["before_sha256"]:
                    raise IntegrationError(
                        f"Before-image is corrupted for {relative}."
                    )

            if operation["after_exists"]:
                blob_name = operation["after_blob"]
                if not isinstance(blob_name, str) or Path(blob_name).name != blob_name:
                    raise IntegrationError(
                        f"Invalid after-image name for {relative}."
                    )
                blob_path = transaction_dir / blob_name
                if blob_path.is_symlink() or not blob_path.is_file():
                    raise IntegrationError(
                        f"After-image is missing for {relative}."
                    )
                if sha256(blob_path.read_bytes()) != operation["after_sha256"]:
                    raise IntegrationError(
                        f"After-image is corrupted for {relative}."
                    )

            validated.append((path, operation, before_data))

        for path, operation, before_data in validated:
            if operation["before_exists"]:
                assert before_data is not None
                before_times = operation.get("before_times")
                atomic_write(
                    path,
                    before_data,
                    operation["before_mode"],
                    times=tuple(before_times) if before_times else None,
                )
            else:
                path.unlink(missing_ok=True)
                self._prune_empty_parents(path)

        if journal["ledger_before_exists"]:
            assert ledger_before is not None
            atomic_write(self.ledger_path, ledger_before)
        else:
            self.ledger_path.unlink(missing_ok=True)

        shutil.rmtree(transaction_dir)

    @staticmethod
    def _current_state(path: Path) -> tuple[bool, str | None]:
        if path.is_symlink():
            raise IntegrationError(f"Refusing to follow symlink: {path}")
        try:
            data = path.read_bytes()
        except FileNotFoundError:
            return False, None
        return True, sha256(data)



