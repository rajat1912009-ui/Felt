from __future__ import annotations

import hashlib
import json
import os
import tempfile
from pathlib import Path
from typing import Any


SCHEMA_VERSION = 1
VALID_KINDS = {"block", "file", "shared_file", "replace"}


class LedgerError(RuntimeError):
    """The integration ledger is missing, invalid, or unsupported."""


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def empty_ledger() -> dict[str, Any]:
    return {
        "schema": SCHEMA_VERSION,
        "contributions": [],
    }


def encode_ledger(ledger: dict[str, Any]) -> bytes:
    validate_ledger(ledger)

    return (
        json.dumps(
            ledger,
            indent=2,
            sort_keys=True,
            ensure_ascii=False,
        )
        + "\n"
    ).encode("utf-8")


def decode_ledger(data: bytes) -> dict[str, Any]:
    try:
        ledger = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise LedgerError(f"Cannot parse integration ledger: {exc}") from exc

    validate_ledger(ledger)
    return ledger


def validate_ledger(ledger: Any) -> None:
    if not isinstance(ledger, dict):
        raise LedgerError("Ledger root must be an object.")

    if ledger.get("schema") != SCHEMA_VERSION:
        raise LedgerError(
            f"Unsupported ledger schema: {ledger.get('schema')!r}; "
            f"expected {SCHEMA_VERSION}."
        )

    contributions = ledger.get("contributions")

    if not isinstance(contributions, list):
        raise LedgerError("Ledger contributions must be a list.")

    seen_ids: set[str] = set()

    for item in contributions:
        if not isinstance(item, dict):
            raise LedgerError("Every contribution must be an object.")

        required = {"id", "feature", "path", "kind", "sha256"}

        if not required.issubset(item):
            missing = ", ".join(sorted(required - item.keys()))
            raise LedgerError(f"Contribution is missing fields: {missing}")

        for field in ("id", "feature", "path", "kind", "sha256"):
            if not isinstance(item[field], str) or not item[field]:
                raise LedgerError(
                    f"Contribution field {field!r} must be a non-empty string."
                )

        if item["id"] in seen_ids:
            raise LedgerError(f"Duplicate contribution ID: {item['id']}")

        seen_ids.add(item["id"])

        if item["kind"] not in VALID_KINDS:
            raise LedgerError(
                f"Unknown contribution kind: {item['kind']!r}"
            )

        if item["kind"] == "block":
            if not isinstance(item.get("start"), str):
                raise LedgerError("Block contribution has no start marker.")

            if not isinstance(item.get("end"), str):
                raise LedgerError("Block contribution has no end marker.")

        if item["kind"] == "replace":
            if not isinstance(item.get("before"), str) or not item["before"]:
                raise LedgerError("Replace contribution has no non-empty 'before' fragment.")

            if not isinstance(item.get("after"), str) or not item["after"]:
                raise LedgerError("Replace contribution has no non-empty 'after' fragment.")


def atomic_write(
    path: Path,
    data: bytes,
    mode: int | None = None,
    times: tuple[int, int] | None = None,
) -> None:
    """
    Replace a file atomically.

    The temporary file is created in the destination directory, ensuring
    os.replace() does not cross filesystem boundaries.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    if mode is None:
        try:
            mode = path.stat().st_mode & 0o777
        except FileNotFoundError:
            mode = 0o644

    fd, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.",
        suffix=".tmp",
        dir=path.parent,
    )

    temporary = Path(temporary_name)

    try:
        with os.fdopen(fd, "wb") as stream:
            os.fchmod(stream.fileno(), mode)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())

        if times is not None:
            os.utime(temporary, ns=times)

        os.replace(temporary, path)

        directory_fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)

    except BaseException:
        try:
            temporary.unlink(missing_ok=True)
        finally:
            raise
