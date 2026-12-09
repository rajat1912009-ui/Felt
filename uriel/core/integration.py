
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import shutil
import uuid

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
      - `add_file()` / `add_bytes()`   -> Exclusive file (owned by one feature).
      - `ensure_shared_file()`         -> Shared territory (created if absent,
                                          ref-counted across features, accepts blocks).
      - `add_block()`                  -> Marked contribution inside any upstream
                                          or shared_file target.
    """

    def __init__(
        self,
        target: str | Path,
        feature: str,
        *,
        state_home: str | Path | None = None,
    ) -> None:
        if not _FEATURE_RE.fullmatch(feature):
            raise IntegrationError(
                f"Invalid feature identifier: {feature!r}"
            )

        self.target = Path(target).expanduser().resolve(strict=True)

        if not self.target.is_dir():
            raise IntegrationError(
                f"Workspace is not a directory: {self.target}"
            )

        self.feature = feature

        if state_home is None:
            state_home = (
                os.environ.get("XDG_STATE_HOME")
                or Path.home() / ".local" / "state"
            )

        state_home = Path(state_home).expanduser()

        target_id = hashlib.sha256(
            str(self.target).encode("utf-8")
        ).hexdigest()[:24]

        self.state_dir = state_home / "uriel" / "targets" / target_id
        self.ledger_path = self.state_dir / "ledger.json"
        self.transactions_dir = self.state_dir / "transactions"
        self.lock_path = self.state_dir / "lock"

        # Per-instance staging state
        self._staged: dict[str, bytes | None] = {}
        self._staged_modes: dict[str, int] = {}
        self._originals: dict[str, tuple[bool, bytes, int]] = {}
        self._entries: list[dict] = []
        self._entry_ids: set[str] = set()
        self._exclusive_file_paths: set[str] = set()

    # ------------------------------------------------------------------
    # Public feature API
    # ------------------------------------------------------------------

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
        """
        Stage a uniquely marked, independently removable text block.

        `anchor` may be a single string or an ordered sequence of fallback
        anchors (first one that matches exactly once wins). Set `regex=True`
        to match structural regex patterns instead of literal text.
        """
        if not _KEY_RE.fullmatch(key):
            raise IntegrationError(f"Invalid block key: {key!r}")

        if position not in {"before", "after"}:
            raise IntegrationError("position must be 'before' or 'after'.")

        anchors = [anchor] if isinstance(anchor, str) else list(anchor)
        if not anchors or any(not isinstance(a, str) or not a for a in anchors):
            raise IntegrationError("Block anchor(s) cannot be empty.")

        if not isinstance(body, str) or not body.strip():
            raise IntegrationError("Block body cannot be empty.")

        if not comment or "\n" in comment or "\r" in comment:
            raise IntegrationError("Invalid comment prefix.")

        relative = self._relative(relative_path)

        if relative in self._exclusive_file_paths:
            raise IntegrationError(
                f"Cannot add a block to an exclusively owned staged file: "
                f"{relative}"
            )

        current = self._working_bytes(relative)

        try:
            text = current.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise IntegrationError(
                f"Cannot insert a text block into non-UTF-8 file: {relative}"
            ) from exc

        start = f"{comment} >>> URIEL:{self.feature}:{key} >>>"
        end = f"{comment} <<< URIEL:{self.feature}:{key} <<<"

        if start in text or end in text:
            raise IntegrationError(
                f"Block markers already exist in {relative}: {key}"
            )

        anchor_start, anchor_end = self._locate_anchor(
            text, anchors, relative, regex=regex
        )

        newline = "\r\n" if "\r\n" in text else "\n"
        clean_body = body.rstrip("\r\n")
        block = newline.join((start, clean_body, end)) + newline

        if position == "after":
            if text[:anchor_end].endswith(("\n", "\r")):
                insertion_point = anchor_end
            elif text[anchor_end:].startswith("\r\n"):
                insertion_point = anchor_end + 2
            elif text[anchor_end:].startswith("\n"):
                insertion_point = anchor_end + 1
            else:
                next_newline = text.find("\n", anchor_end)
                insertion_point = len(text) if next_newline == -1 else next_newline + 1

            prefix = ""
            if (
                insertion_point > 0
                and not text[:insertion_point].endswith(("\n", "\r"))
            ):
                prefix = newline

            updated = (
                text[:insertion_point]
                + prefix
                + block
                + text[insertion_point:]
            )
        else:
            line_start = text.rfind("\n", 0, anchor_start) + 1
            updated = text[:line_start] + block + text[line_start:]

        self._staged[relative] = updated.encode("utf-8")

        self._add_entry({
            "id": f"{self.feature}:block:{key}",
            "feature": self.feature,
            "path": relative,
            "kind": "block",
            "start": start,
            "end": end,
            "sha256": sha256(block.encode("utf-8")),
        })

    def add_file(
        self,
        source: str | Path,
        relative_path: str | Path,
    ) -> None:
        """Stage a new, exclusively feature-owned file copied from a payload."""
        source_path = Path(source)

        if source_path.is_symlink() or not source_path.is_file():
            raise IntegrationError(
                f"Feature payload must be a regular file: {source_path}"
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
        """Stage a new, exclusively feature-owned file."""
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

    def install(self) -> None:
        """Apply all staged contributions as one atomic transaction."""
        if not self._entries:
            raise IntegrationError(
                "Nothing has been staged for installation."
            )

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
                    "Contribution ID collision: "
                    + ", ".join(sorted(collisions))
                )

            # Exclusive files cannot be patched or claimed as shared by another feature.
            exclusive_files = {
                item["path"]
                for item in existing
                if item["kind"] == "file"
            }

            for item in self._entries:
                if (
                    item["kind"] in {"block", "shared_file"}
                    and item["path"] in exclusive_files
                ):
                    raise IntegrationError(
                        "Cannot modify or share another feature's exclusively "
                        f"owned file: {item['path']}"
                    )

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
                raise IntegrationError(
                    f"Feature is not installed: {self.feature}"
                )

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
                raise IntegrationError(
                    f"Feature is not installed: {self.feature}"
                )

            self._verify_entries(
                owned, context="Refusing to remove modified contributions"
            )

            working: dict[str, bytes | None] = {}
            modes: dict[str, int] = {}
            originals: dict[str, tuple[bool, bytes, int]] = {}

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

            # Process blocks first so that if a feature both created a shared_file
            # and added a block to it, the block is cleanly stripped before deciding
            # whether the shared_file itself should be deleted.
            block_items = [i for i in owned if i["kind"] == "block"]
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
            return sorted({
                item["feature"] for item in ledger["contributions"]
            })

    # ------------------------------------------------------------------
    # Anchor resolution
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

    # ------------------------------------------------------------------
    # Staging and path safety
    # ------------------------------------------------------------------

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
            raise IntegrationError(
                f"Path escapes the workspace: {raw}"
            ) from exc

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
            return False, b"", 0o644

        if not path.is_file():
            raise IntegrationError(f"Target is not a regular file: {relative}")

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
                f"Cannot insert a block into a missing file: {relative}"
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
                "after_exists": after is not None,
                "after": after if after is not None else b"",
                "after_mode": self._staged_modes.get(relative, before_mode),
            })
        return operations

    # ------------------------------------------------------------------
    # Block verification and removal
    # ------------------------------------------------------------------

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
        self.state_dir.mkdir(parents=True, exist_ok=True)
        if self.lock_path.is_symlink():
            raise IntegrationError(
                f"Lock path must not be a symlink: {self.lock_path}"
            )

        with self.lock_path.open("a+b") as stream:
            fcntl.flock(stream.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)

    def _read_ledger(self) -> tuple[dict, bool]:
        if self.ledger_path.is_symlink():
            raise IntegrationError("Ledger path must not be a symlink.")

        if not self.ledger_path.exists():
            return empty_ledger(), False

        try:
            return decode_ledger(self.ledger_path.read_bytes()), True
        except LedgerError as exc:
            raise IntegrationError(str(exc)) from exc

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

                journal_operations.append({
                    "path": operation["path"],
                    "before_exists": operation["before_exists"],
                    "before_sha256": (
                        sha256(operation["before"])
                        if operation["before_exists"]
                        else None
                    ),
                    "before_mode": operation["before_mode"],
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
                atomic_write(path, before_data, operation["before_mode"])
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
