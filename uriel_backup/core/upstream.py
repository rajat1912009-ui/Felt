from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from .ledger import atomic_write


UPSTREAM_URL = "https://github.com/caelestia-dots/shell.git"

REQUIRED_PATHS = (
    "shell.qml",
    "CMakeLists.txt",
    "plugin/CMakeLists.txt",
    "modules",
)


class UpstreamError(RuntimeError):
    """Pristine upstream acquisition, verification, or update failed."""


def run_git(*args: str, cwd: Path | None = None) -> str:
    result = subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise UpstreamError(result.stderr.strip() or f"git {' '.join(args)} failed.")
    return result.stdout.strip()


def validate_source(source: Path) -> None:
    missing = [item for item in REQUIRED_PATHS if not (source / item).exists()]
    if missing:
        raise UpstreamError(
            "Upstream source is incomplete. Missing: " + ", ".join(missing)
        )


def file_inventory(source: Path) -> dict[str, str]:
    inventory: dict[str, str] = {}

    for path in sorted(source.rglob("*")):
        if ".git" in path.relative_to(source).parts:
            continue

        if path.is_symlink():
            digest = hashlib.sha256(os.readlink(path).encode()).hexdigest()
        elif path.is_file():
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
        else:
            continue

        inventory[path.relative_to(source).as_posix()] = digest

    return inventory


def write_manifest(data: dict, target: Path) -> None:
    payload = (json.dumps(data, indent=2, sort_keys=True) + "\n").encode("utf-8")
    atomic_write(target, payload)


def _ensure_manifest_outside_source(destination: Path, manifest_file: Path) -> None:
    try:
        manifest_file.relative_to(destination)
    except ValueError:
        return
    raise UpstreamError(
        "The upstream manifest cannot be stored inside the upstream checkout."
    )


def verify_existing_source(source: Path, manifest_file: Path) -> dict:
    source = source.expanduser().resolve()
    manifest_file = manifest_file.expanduser().resolve()

    if not source.is_dir():
        raise UpstreamError(f"Upstream directory does not exist: {source}")

    if not (source / ".git").exists():
        raise UpstreamError(
            f"Upstream directory exists but is not a Git checkout: {source}"
        )

    remote = run_git("remote", "get-url", "origin", cwd=source)
    if remote.rstrip("/") != UPSTREAM_URL.rstrip("/"):
        raise UpstreamError(f"Unexpected upstream remote: {remote}")

    dirty = run_git("status", "--porcelain", "--untracked-files=all", cwd=source)
    if dirty:
        raise UpstreamError(
            "Pristine upstream checkout has local changes. "
            "Refusing to trust or overwrite it."
        )

    validate_source(source)

    commit = run_git("rev-parse", "HEAD", cwd=source)
    inventory = file_inventory(source)

    if not manifest_file.is_file():
        raise UpstreamError(
            f"Existing upstream checkout has no integrity manifest at {manifest_file}. "
            "Refusing to trust an unverified checkout."
        )

    try:
        previous = json.loads(manifest_file.read_text("utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise UpstreamError(
            f"Cannot parse upstream manifest {manifest_file}: {exc}"
        ) from exc

    if previous.get("commit") != commit:
        raise UpstreamError(
            f"Upstream commit ({commit[:12]}) differs from recorded baseline "
            f"({str(previous.get('commit', 'none'))[:12]})."
        )

    if previous.get("files") != inventory:
        raise UpstreamError(
            "Upstream file inventory differs from its recorded SHA-256 baseline."
        )

    return previous


def _clone_and_manifest(staging_dir: Path) -> dict:
    run_git("clone", UPSTREAM_URL, str(staging_dir))
    validate_source(staging_dir)

    commit = run_git("rev-parse", "HEAD", cwd=staging_dir)
    inventory = file_inventory(staging_dir)

    return {
        "repository": UPSTREAM_URL,
        "commit": commit,
        "files": inventory,
    }


def acquire_upstream(destination: Path, manifest_file: Path) -> dict:
    """
    Acquire pristine Caelestia upstream into `destination` and write its
    SHA-256 manifest to `manifest_file`.

    If `destination` already exists, strictly verify it instead of re-cloning.
    """
    destination = destination.expanduser().resolve()
    manifest_file = manifest_file.expanduser().resolve()
    _ensure_manifest_outside_source(destination, manifest_file)

    destination.parent.mkdir(parents=True, exist_ok=True)

    if destination.exists():
        return verify_existing_source(destination, manifest_file)

    temporary = Path(
        tempfile.mkdtemp(prefix=".uriel-upstream-", dir=destination.parent)
    )

    try:
        manifest = _clone_and_manifest(temporary)
        if destination.exists():
            raise UpstreamError("Upstream destination appeared during cloning.")

        temporary.rename(destination)
        write_manifest(manifest, manifest_file)
        return manifest
    except BaseException:
        shutil.rmtree(temporary, ignore_errors=True)
        raise


def update_upstream(destination: Path, manifest_file: Path) -> tuple[dict, bool]:
    """
    Fetch a fresh pristine copy of Caelestia upstream and swap it in if the
    commit changed. Returns `(manifest, changed)`.
    """
    destination = destination.expanduser().resolve()
    manifest_file = manifest_file.expanduser().resolve()
    _ensure_manifest_outside_source(destination, manifest_file)

    previous = verify_existing_source(destination, manifest_file)

    staging = Path(
        tempfile.mkdtemp(prefix=".uriel-upstream-update-", dir=destination.parent)
    )
    backup = destination.parent / f".uriel-upstream-old-{os.getpid()}"

    try:
        manifest = _clone_and_manifest(staging)
        if manifest["commit"] == previous["commit"]:
            shutil.rmtree(staging, ignore_errors=True)
            return previous, False

        destination.rename(backup)
        try:
            staging.rename(destination)
            write_manifest(manifest, manifest_file)
        except BaseException:
            if destination.exists():
                shutil.rmtree(destination, ignore_errors=True)
            backup.rename(destination)
            raise

        shutil.rmtree(backup, ignore_errors=True)
        return manifest, True
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
