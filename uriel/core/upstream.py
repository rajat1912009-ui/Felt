

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import uuid

from pathlib import Path

from .config import UrielConfig
from .ledger import atomic_write


REQUIRED_PATHS = (
    "shell.qml",
    "CMakeLists.txt",
    "plugin/CMakeLists.txt",
    "modules",
)


class UpstreamError(RuntimeError):
    """Pristine upstream acquisition, verification, or update failed."""


def run_git(*args: str, cwd: Path | None = None) -> str:
    """
    Execute Git and return stripped stdout.

    Input:
        args: Git command arguments.
        cwd: Optional working directory.

    Output:
        Command stdout as a string.

    Failures:
        Raises UpstreamError when Git exits unsuccessfully.

    Side effects:
        Executes a Git subprocess.
    """
    try:
        result = subprocess.run(
            ["git", *args],
            cwd=cwd,
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError as exc:
        raise UpstreamError(f"Could not execute Git: {exc}") from exc

    if result.returncode != 0:
        detail = result.stderr.strip() or result.stdout.strip()
        raise UpstreamError(
            detail or f"git {' '.join(args)} failed with code {result.returncode}."
        )

    return result.stdout.strip()


def _source_details(config: UrielConfig) -> tuple[str, str]:
    """
    Extract and validate the configured Caelestia shell repository.

    Input:
        config: Loaded Uriel configuration.

    Output:
        Repository URL and branch name.

    Failures:
        Raises UpstreamError for missing or invalid configuration.

    Side effects:
        None.
    """
    source = config.shell_source
    repository = source.url.strip()
    branch = source.branch.strip()

    if not repository:
        raise UpstreamError("The configured Caelestia shell repository URL is empty.")

    if not branch:
        raise UpstreamError("The configured Caelestia shell branch is empty.")

    return repository, branch


def validate_source(source: Path) -> None:
    """
    Ensure a checkout contains the required Caelestia source structure.

    Input:
        source: Checkout directory.

    Output:
        None.

    Failures:
        Raises UpstreamError when required paths are missing.

    Side effects:
        None.
    """
    missing = [
        relative_path
        for relative_path in REQUIRED_PATHS
        if not (source / relative_path).exists()
    ]

    if missing:
        raise UpstreamError(
            "Upstream source is incomplete. Missing: " + ", ".join(missing)
        )


def file_inventory(source: Path) -> dict[str, str]:
    """
    Calculate SHA-256 hashes for every tracked checkout file and symlink.

    Input:
        source: Checkout directory.

    Output:
        Relative POSIX paths mapped to SHA-256 digests.

    Failures:
        Filesystem errors propagate to the caller.

    Side effects:
        Reads checkout contents.
    """
    inventory: dict[str, str] = {}

    for path in sorted(source.rglob("*")):
        relative_path = path.relative_to(source)

        if ".git" in relative_path.parts:
            continue

        if path.is_symlink():
            content = os.readlink(path).encode("utf-8")
        elif path.is_file():
            content = path.read_bytes()
        else:
            continue

        inventory[relative_path.as_posix()] = hashlib.sha256(content).hexdigest()

    return inventory


def write_manifest(manifest: dict, target: Path) -> None:
    """
    Atomically write the upstream integrity manifest.

    Input:
        manifest: JSON-serializable manifest dictionary.
        target: Manifest destination.

    Output:
        None.

    Failures:
        Serialization and filesystem errors propagate.

    Side effects:
        Replaces the manifest atomically.
    """
    payload = (
        json.dumps(manifest, indent=2, sort_keys=True) + "\n"
    ).encode("utf-8")

    atomic_write(target, payload)


def _ensure_manifest_outside_source(
    destination: Path,
    manifest_file: Path,
) -> None:
    """
    Ensure the integrity manifest cannot become part of the checkout.

    Input:
        destination: Upstream checkout directory.
        manifest_file: Manifest destination.

    Output:
        None.

    Failures:
        Raises UpstreamError when the manifest is inside the checkout.

    Side effects:
        None.
    """
    try:
        manifest_file.relative_to(destination)
    except ValueError:
        return

    raise UpstreamError(
        "The upstream manifest cannot be stored inside the upstream checkout."
    )


def _read_manifest(manifest_file: Path) -> dict:
    """
    Read and minimally validate an existing integrity manifest.

    Input:
        manifest_file: Manifest path.

    Output:
        Parsed manifest dictionary.

    Failures:
        Raises UpstreamError for missing, malformed, or invalid manifests.

    Side effects:
        Reads the manifest.
    """
    if not manifest_file.is_file():
        raise UpstreamError(
            f"Upstream integrity manifest does not exist: {manifest_file}"
        )

    try:
        manifest = json.loads(manifest_file.read_text("utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise UpstreamError(
            f"Cannot parse upstream manifest {manifest_file}: {exc}"
        ) from exc

    if not isinstance(manifest, dict):
        raise UpstreamError("Upstream manifest must contain a JSON object.")

    if not isinstance(manifest.get("files"), dict):
        raise UpstreamError("Upstream manifest has no valid file inventory.")

    if not isinstance(manifest.get("commit"), str):
        raise UpstreamError("Upstream manifest has no valid commit identifier.")

    return manifest


def verify_existing_source(
    source: Path,
    manifest_file: Path,
    *,
    config: UrielConfig,
) -> dict:
    """
    Verify checkout identity, branch, cleanliness, and file integrity.

    Input:
        source: Existing upstream checkout.
        manifest_file: Recorded integrity manifest.
        config: Loaded Uriel configuration.

    Output:
        Verified manifest dictionary.

    Failures:
        Raises UpstreamError if checkout identity or integrity differs.

    Side effects:
        Reads Git metadata, manifest, and checkout contents.
    """
    repository, branch = _source_details(config)

    source = source.expanduser().resolve()
    manifest_file = manifest_file.expanduser().resolve()

    _ensure_manifest_outside_source(source, manifest_file)

    if not source.is_dir():
        raise UpstreamError(f"Upstream directory does not exist: {source}")

    if not (source / ".git").exists():
        raise UpstreamError(
            f"Upstream directory exists but is not a Git checkout: {source}"
        )

    remote = run_git("remote", "get-url", "origin", cwd=source)

    if remote.rstrip("/") != repository.rstrip("/"):
        raise UpstreamError(
            f"Unexpected upstream remote: {remote}\n"
            f"Configured repository: {repository}"
        )

    current_branch = run_git("branch", "--show-current", cwd=source)

    if current_branch != branch:
        raise UpstreamError(
            f"Upstream checkout is on branch {current_branch!r}, "
            f"but configuration expects {branch!r}."
        )

    dirty = run_git(
        "status",
        "--porcelain",
        "--untracked-files=all",
        cwd=source,
    )

    if dirty:
        raise UpstreamError(
            "Pristine upstream checkout has local changes. "
            "Refusing to trust or overwrite it."
        )

    validate_source(source)

    commit = run_git("rev-parse", "HEAD", cwd=source)
    inventory = file_inventory(source)
    previous = _read_manifest(manifest_file)

    if previous.get("repository") != repository:
        raise UpstreamError(
            "Upstream manifest repository differs from configured repository."
        )

    # Older manifests did not record the branch. The actual Git branch
    # has already been checked, so accepting that older format is safe.
    recorded_branch = previous.get("branch", current_branch)

    if recorded_branch != branch:
        raise UpstreamError(
            f"Upstream manifest branch {recorded_branch!r} "
            f"differs from configured branch {branch!r}."
        )

    if previous["commit"] != commit:
        raise UpstreamError(
            f"Upstream commit ({commit[:12]}) differs from recorded baseline "
            f"({previous['commit'][:12]})."
        )

    if previous["files"] != inventory:
        raise UpstreamError(
            "Upstream file inventory differs from its recorded SHA-256 baseline."
        )

    return previous


def _clone_and_manifest(
    staging_dir: Path,
    *,
    config: UrielConfig,
) -> dict:
    """
    Clone the configured repository branch and generate its integrity manifest.

    Input:
        staging_dir: Empty temporary clone destination.
        config: Loaded Uriel configuration.

    Output:
        Repository, branch, commit, and file inventory.

    Failures:
        Raises UpstreamError if cloning or source validation fails.

    Side effects:
        Creates a Git checkout in staging_dir.
    """
    repository, branch = _source_details(config)

    run_git(
        "clone",
        "--branch",
        branch,
        "--single-branch",
        repository,
        str(staging_dir),
    )

    validate_source(staging_dir)

    current_branch = run_git(
        "branch",
        "--show-current",
        cwd=staging_dir,
    )

    if current_branch != branch:
        raise UpstreamError(
            f"Git cloned branch {current_branch!r}, expected {branch!r}."
        )

    commit = run_git("rev-parse", "HEAD", cwd=staging_dir)

    return {
        "repository": repository,
        "branch": branch,
        "commit": commit,
        "files": file_inventory(staging_dir),
    }


def acquire_upstream(
    destination: Path,
    manifest_file: Path,
    *,
    config: UrielConfig,
) -> dict:
    """
    Acquire pristine Caelestia upstream or verify an existing checkout.

    Input:
        destination: Upstream checkout destination.
        manifest_file: Integrity manifest destination.
        config: Loaded Uriel configuration.

    Output:
        Verified or newly generated manifest.

    Failures:
        Raises UpstreamError when acquisition or verification fails.

    Side effects:
        May clone upstream and create its manifest.
    """
    destination = destination.expanduser().resolve()
    manifest_file = manifest_file.expanduser().resolve()

    _ensure_manifest_outside_source(destination, manifest_file)

    destination.parent.mkdir(parents=True, exist_ok=True)

    if destination.exists():
        return verify_existing_source(
            destination,
            manifest_file,
            config=config,
        )

    temporary = Path(
        tempfile.mkdtemp(
            prefix=".uriel-upstream-",
            dir=destination.parent,
        )
    )

    installed = False

    try:
        manifest = _clone_and_manifest(temporary, config=config)

        if destination.exists():
            raise UpstreamError(
                "Upstream destination appeared during cloning."
            )

        temporary.rename(destination)
        installed = True

        write_manifest(manifest, manifest_file)

        return manifest

    except BaseException:
        if installed:
            shutil.rmtree(destination, ignore_errors=True)

        shutil.rmtree(temporary, ignore_errors=True)
        raise


def update_upstream(
    destination: Path,
    manifest_file: Path,
    *,
    config: UrielConfig,
) -> tuple[dict, bool]:
    """
    Replace a verified checkout with a fresh configured upstream revision.

    Input:
        destination: Existing upstream checkout.
        manifest_file: Integrity manifest destination.
        config: Loaded Uriel configuration.

    Output:
        Tuple containing the resulting manifest and whether it changed.

    Failures:
        Raises UpstreamError when verification, cloning, or replacement fails.
        Restores the previous checkout if replacement fails.

    Side effects:
        Clones upstream, swaps checkout directories, and updates the manifest.
    """
    destination = destination.expanduser().resolve()
    manifest_file = manifest_file.expanduser().resolve()

    _ensure_manifest_outside_source(destination, manifest_file)

    previous = verify_existing_source(
        destination,
        manifest_file,
        config=config,
    )

    staging = Path(
        tempfile.mkdtemp(
            prefix=".uriel-upstream-update-",
            dir=destination.parent,
        )
    )

    backup = destination.parent / (
        f".{destination.name}.backup-{uuid.uuid4().hex}"
    )

    backup_created = False
    replacement_installed = False

    try:
        manifest = _clone_and_manifest(staging, config=config)

        if manifest["commit"] == previous["commit"]:
            shutil.rmtree(staging, ignore_errors=True)
            return previous, False

        destination.rename(backup)
        backup_created = True

        staging.rename(destination)
        replacement_installed = True

        write_manifest(manifest, manifest_file)

        shutil.rmtree(backup, ignore_errors=True)

        return manifest, True

    except BaseException:
        if replacement_installed:
            shutil.rmtree(destination, ignore_errors=True)

        if backup_created and backup.exists():
            backup.rename(destination)

        raise

    finally:
        shutil.rmtree(staging, ignore_errors=True)
