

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
    Execute Git and return stdout without its final newline.

    Input:
        args: Git command arguments.
        cwd: Optional working directory.

    Output:
        Command stdout as a string.

    Failures:
        Raises UpstreamError when Git cannot execute or exits unsuccessfully.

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
        command = " ".join(args)

        raise UpstreamError(
            detail or f"git {command} failed with code {result.returncode}."
        )

    # Preserve leading spaces and NUL separators from commands such as
    # `git ls-files -z`; callers decide how to parse their output.
    return result.stdout.rstrip("\n")


def _source_details(config: UrielConfig) -> tuple[str, str]:
    """
    Extract and validate the configured Caelestia shell repository.

    Input:
        config: Loaded Uriel configuration.

    Output:
        Repository URL and branch name.

    Failures:
        Raises UpstreamError when either value is empty.

    Side effects:
        None.
    """
    source = config.shell_source
    repository = source.url.strip()
    branch = source.branch.strip()

    if not repository:
        raise UpstreamError(
            "The configured Caelestia shell repository URL is empty."
        )

    if not branch:
        raise UpstreamError(
            "The configured Caelestia shell branch is empty."
        )

    return repository, branch


def _resolve_managed_paths(
    destination: Path,
    manifest_file: Path,
) -> tuple[Path, Path]:
    """
    Resolve upstream paths and reject unsafe destinations.

    Input:
        destination: Configured upstream checkout path.
        manifest_file: Configured integrity manifest path.

    Output:
        Resolved checkout and manifest paths.

    Failures:
        Raises UpstreamError for symlink destinations, unsafe roots,
        or a manifest located inside the checkout.

    Side effects:
        None.
    """
    raw_destination = destination.expanduser()
    raw_manifest = manifest_file.expanduser()

    if raw_destination.is_symlink():
        raise UpstreamError(
            f"Upstream destination cannot be a symlink: {raw_destination}"
        )

    if raw_manifest.is_symlink():
        raise UpstreamError(
            f"Upstream manifest cannot be a symlink: {raw_manifest}"
        )

    try:
        resolved_destination = raw_destination.resolve(strict=False)
        resolved_manifest = raw_manifest.resolve(strict=False)
        home = Path.home().resolve()
    except (OSError, RuntimeError) as exc:
        raise UpstreamError(
            f"Could not resolve upstream paths: {exc}"
        ) from exc

    if resolved_destination == resolved_destination.parent:
        raise UpstreamError(
            "The filesystem root cannot be an upstream destination."
        )

    if resolved_destination == home:
        raise UpstreamError(
            "The home directory cannot be an upstream destination."
        )

    _ensure_manifest_outside_source(
        resolved_destination,
        resolved_manifest,
    )

    return resolved_destination, resolved_manifest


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
        Reads filesystem metadata.
    """
    missing = [
        relative_path
        for relative_path in REQUIRED_PATHS
        if not (source / relative_path).exists()
    ]

    if missing:
        raise UpstreamError(
            "Upstream source is incomplete. Missing: "
            + ", ".join(missing)
        )


def file_inventory(source: Path) -> dict[str, str]:
    """
    Calculate SHA-256 hashes for Git-tracked checkout files and symlinks.

    Input:
        source: Git checkout directory.

    Output:
        Relative POSIX paths mapped to SHA-256 digests.

    Failures:
        Raises UpstreamError if Git cannot enumerate tracked files.
        Filesystem read errors propagate to the caller.

    Side effects:
        Reads Git metadata and tracked checkout contents.
    """
    tracked_paths = run_git(
        "ls-files",
        "-z",
        cwd=source,
    )

    inventory: dict[str, str] = {}

    for relative_name in tracked_paths.split("\0"):
        if not relative_name:
            continue

        path = source / relative_name

        if path.is_symlink():
            content = os.readlink(path).encode("utf-8")
        elif path.is_file():
            content = path.read_bytes()
        elif path.is_dir():
            # Git submodule entries are directories, not ordinary files.
            continue
        else:
            raise UpstreamError(
                "A Git-tracked upstream path is missing or unreadable: "
                f"{relative_name}"
            )

        inventory[Path(relative_name).as_posix()] = (
            hashlib.sha256(content).hexdigest()
        )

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
        Atomically replaces the manifest.
    """
    payload = (
        json.dumps(manifest, indent=2, sort_keys=True) + "\n"
    ).encode("utf-8")

    atomic_write(target, payload)


def _read_manifest(manifest_file: Path) -> dict:
    """
    Read and validate an existing integrity manifest.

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
        raise UpstreamError(
            "Upstream manifest must contain a JSON object."
        )

    if not isinstance(manifest.get("files"), dict):
        raise UpstreamError(
            "Upstream manifest has no valid file inventory."
        )

    if not isinstance(manifest.get("commit"), str):
        raise UpstreamError(
            "Upstream manifest has no valid commit identifier."
        )

    if not isinstance(manifest.get("repository"), str):
        raise UpstreamError(
            "Upstream manifest has no valid repository."
        )

    if not isinstance(manifest.get("branch"), str):
        raise UpstreamError(
            "Upstream manifest has no valid branch."
        )

    for relative_path, digest in manifest["files"].items():
        if not isinstance(relative_path, str) or not isinstance(digest, str):
            raise UpstreamError(
                "Upstream manifest contains an invalid file inventory entry."
            )

    return manifest


def _inspect_checkout(
    source: Path,
    *,
    config: UrielConfig,
) -> dict:
    """
    Inspect a clean checkout and construct its current integrity manifest.

    Input:
        source: Existing upstream checkout.
        config: Loaded Uriel configuration.

    Output:
        Repository, branch, commit, and file inventory.

    Failures:
        Raises UpstreamError for an invalid repository, branch, dirty
        checkout, or incomplete source tree.

    Side effects:
        Reads Git metadata and checkout contents.
    """
    repository, branch = _source_details(config)

    if not source.is_dir():
        raise UpstreamError(
            f"Upstream directory does not exist: {source}"
        )

    if not (source / ".git").exists():
        nested_checkouts = [
            child
            for child in source.iterdir()
            if child.is_dir() and (child / ".git").exists()
        ]

        detail = ""

        if nested_checkouts:
            detail = (
                "\nA nested Git checkout was found at: "
                + ", ".join(str(path) for path in nested_checkouts)
            )

        raise UpstreamError(
            f"Upstream directory is not a Git checkout root: {source}."
            f"{detail}\n"
            "Configure the upstream path to point directly at the repository root."
        )

    remote = run_git(
        "remote",
        "get-url",
        "origin",
        cwd=source,
    )

    if remote.rstrip("/") != repository.rstrip("/"):
        raise UpstreamError(
            f"Unexpected upstream remote: {remote}\n"
            f"Configured repository: {repository}"
        )

    current_branch = run_git(
        "branch",
        "--show-current",
        cwd=source,
    )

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

    return {
        "repository": repository,
        "branch": branch,
        "commit": run_git("rev-parse", "HEAD", cwd=source),
        "files": file_inventory(source),
    }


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
    source, manifest_file = _resolve_managed_paths(
        source,
        manifest_file,
    )

    current = _inspect_checkout(source, config=config)
    previous = _read_manifest(manifest_file)

    if previous["repository"] != current["repository"]:
        raise UpstreamError(
            "Upstream manifest repository differs from configured repository."
        )

    if previous["branch"] != current["branch"]:
        raise UpstreamError(
            f"Upstream manifest branch {previous['branch']!r} "
            f"differs from configured branch {current['branch']!r}."
        )

    if previous["commit"] != current["commit"]:
        raise UpstreamError(
            f"Upstream commit ({current['commit'][:12]}) differs from "
            f"recorded baseline ({previous['commit'][:12]})."
        )

    if previous["files"] != current["files"]:
        raise UpstreamError(
            "Upstream file inventory differs from its recorded SHA-256 baseline."
        )

    return previous


def _remote_commit(config: UrielConfig) -> str:
    """
    Resolve the current commit of the configured remote branch.

    Input:
        config: Loaded Uriel configuration.

    Output:
        Remote branch commit identifier.

    Failures:
        Raises UpstreamError if the remote cannot be queried or the branch
        does not resolve to exactly one commit.

    Side effects:
        Executes git ls-remote against the configured repository.
    """
    repository, branch = _source_details(config)
    reference = f"refs/heads/{branch}"

    output = run_git(
        "ls-remote",
        "--exit-code",
        "--heads",
        repository,
        reference,
    )

    matching_commits = [
        line.split("\t", 1)[0]
        for line in output.splitlines()
        if "\t" in line and line.split("\t", 1)[1] == reference
    ]

    if len(matching_commits) != 1:
        raise UpstreamError(
            "Could not resolve exactly one commit for remote branch "
            f"{branch!r} at {repository}."
        )

    return matching_commits[0]


def _clone_and_manifest(
    staging_dir: Path,
    *,
    config: UrielConfig,
) -> dict:
    """
    Clone the configured repository branch and generate its manifest.

    Input:
        staging_dir: Nonexistent temporary clone destination.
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

    return _inspect_checkout(staging_dir, config=config)


def _create_staging_root(
    parent: Path,
    prefix: str,
) -> tuple[Path, Path]:
    """
    Create a temporary root and reserve a child path for a Git clone.

    Input:
        parent: Parent directory on the same filesystem as the destination.
        prefix: Temporary directory name prefix.

    Output:
        Temporary root and nonexistent checkout destination.

    Failures:
        Raises UpstreamError when temporary storage cannot be created.

    Side effects:
        Creates a temporary directory.
    """
    try:
        staging_root = Path(
            tempfile.mkdtemp(prefix=prefix, dir=parent)
        )
    except OSError as exc:
        raise UpstreamError(
            f"Could not create upstream staging directory: {exc}"
        ) from exc

    return staging_root, staging_root / "checkout"


def _restore_manifest(
    manifest_file: Path,
    previous_content: bytes | None,
) -> None:
    """
    Restore the manifest after a failed checkout replacement.

    Input:
        manifest_file: Manifest path.
        previous_content: Previous manifest bytes, or None if absent.

    Output:
        None.

    Failures:
        Raises filesystem errors if restoration fails.

    Side effects:
        Replaces or removes the manifest.
    """
    if previous_content is None:
        manifest_file.unlink(missing_ok=True)
        return

    atomic_write(manifest_file, previous_content)


def _replace_checkout(
    destination: Path,
    staged_checkout: Path,
    manifest_file: Path,
    manifest: dict,
) -> None:
    """
    Install a staged checkout while preserving rollback capability.

    Input:
        destination: Current upstream checkout path.
        staged_checkout: Fully cloned and validated checkout.
        manifest_file: Integrity manifest path.
        manifest: Manifest generated from staged_checkout.

    Output:
        None.

    Failures:
        Raises UpstreamError when replacement fails. Restores the previous
        checkout and manifest when possible.

    Side effects:
        Renames checkout directories and atomically replaces the manifest.
    """
    backup = destination.parent / (
        f".{destination.name}.backup-{uuid.uuid4().hex}"
    )

    previous_manifest = (
        manifest_file.read_bytes()
        if manifest_file.is_file()
        else None
    )

    backup_created = False
    replacement_installed = False

    try:
        if destination.exists():
            destination.rename(backup)
            backup_created = True

        staged_checkout.rename(destination)
        replacement_installed = True

        write_manifest(manifest, manifest_file)

    except BaseException as original_error:
        rollback_errors: list[str] = []

        if replacement_installed and destination.exists():
            try:
                shutil.rmtree(destination)
            except OSError as exc:
                rollback_errors.append(
                    f"Could not remove replacement checkout: {exc}"
                )

        try:
            _restore_manifest(manifest_file, previous_manifest)
        except OSError as exc:
            rollback_errors.append(
                f"Could not restore previous manifest: {exc}"
            )

        if backup_created and backup.exists():
            try:
                backup.rename(destination)
            except OSError as exc:
                rollback_errors.append(
                    f"Could not restore previous checkout from {backup}: {exc}"
                )

        if rollback_errors:
            details = "\n".join(
                f"  - {message}" for message in rollback_errors
            )

            raise UpstreamError(
                "Upstream replacement failed and rollback was incomplete.\n"
                f"Original failure: {original_error}\n"
                f"Rollback failures:\n{details}"
            ) from original_error

        raise

    if backup_created:
        try:
            shutil.rmtree(backup)
        except OSError as exc:
            raise UpstreamError(
                "Upstream was replaced successfully, but its previous checkout "
                f"could not be removed. Backup remains at: {backup}. Error: {exc}"
            ) from exc


def acquire_upstream(
    destination: Path,
    manifest_file: Path,
    *,
    config: UrielConfig,
) -> dict:
    """
    Acquire upstream when missing, or verify and reuse an existing checkout.

    Input:
        destination: Upstream checkout destination.
        manifest_file: Integrity manifest destination.
        config: Loaded Uriel configuration.

    Output:
        Manifest for the acquired or verified upstream revision.

    Failures:
        Raises UpstreamError when acquisition or verification fails.

    Side effects:
        May clone upstream or adopt a validated checkout without a manifest.
        Does not contact the remote when a checkout already exists.
    """
    destination, manifest_file = _resolve_managed_paths(
        destination,
        manifest_file,
    )

    destination.parent.mkdir(parents=True, exist_ok=True)
    manifest_file.parent.mkdir(parents=True, exist_ok=True)

    if destination.exists():
        if manifest_file.exists():
            return verify_existing_source(
                destination,
                manifest_file,
                config=config,
            )

        # Adoption records the current revision only after validating the
        # configured remote, branch, required files, and clean Git status.
        adopted_manifest = _inspect_checkout(
            destination,
            config=config,
        )
        write_manifest(adopted_manifest, manifest_file)

        return adopted_manifest

    staging_root, staged_checkout = _create_staging_root(
        destination.parent,
        ".uriel-upstream-",
    )

    try:
        manifest = _clone_and_manifest(
            staged_checkout,
            config=config,
        )

        if destination.exists():
            raise UpstreamError(
                "Upstream destination appeared during cloning: "
                f"{destination}"
            )

        _replace_checkout(
            destination,
            staged_checkout,
            manifest_file,
            manifest,
        )

        return manifest

    finally:
        shutil.rmtree(staging_root, ignore_errors=True)


def update_upstream(
    destination: Path,
    manifest_file: Path,
    *,
    config: UrielConfig,
) -> tuple[dict, bool]:
    """
    Update a verified checkout only when its configured remote branch changes.

    Input:
        destination: Existing upstream checkout.
        manifest_file: Integrity manifest destination.
        config: Loaded Uriel configuration.

    Output:
        Tuple containing the resulting manifest and whether its commit changed.

    Failures:
        Raises UpstreamError when verification, remote lookup, cloning,
        or replacement fails.

    Side effects:
        Queries the remote branch. Clones and swaps the checkout only when
        the remote commit differs from the verified local commit.
    """
    destination, manifest_file = _resolve_managed_paths(
        destination,
        manifest_file,
    )

    previous = verify_existing_source(
        destination,
        manifest_file,
        config=config,
    )

    remote_commit = _remote_commit(config)

    if remote_commit == previous["commit"]:
        return previous, False

    staging_root, staged_checkout = _create_staging_root(
        destination.parent,
        ".uriel-upstream-update-",
    )

    try:
        manifest = _clone_and_manifest(
            staged_checkout,
            config=config,
        )

        if manifest["commit"] != remote_commit:
            raise UpstreamError(
                "The configured remote branch changed while it was being "
                "cloned. No checkout replacement was performed. "
                "Run the update again."
            )

        _replace_checkout(
            destination,
            staged_checkout,
            manifest_file,
            manifest,
        )

        return manifest, True

    finally:
        shutil.rmtree(staging_root, ignore_errors=True)


def reinstall_upstream(
    destination: Path,
    manifest_file: Path,
    *,
    config: UrielConfig,
) -> dict:
    """
    Reinstall upstream from a fresh clone using a rollback-capable swap.

    Input:
        destination: Upstream checkout destination.
        manifest_file: Integrity manifest destination.
        config: Loaded Uriel configuration.

    Output:
        Manifest for the freshly cloned checkout.

    Failures:
        Raises UpstreamError when the existing destination is not a Git
        checkout of the configured repository, or replacement fails.

    Side effects:
        Clones upstream, replaces the checkout, and writes its manifest.
    """
    destination, manifest_file = _resolve_managed_paths(
        destination,
        manifest_file,
    )

    repository, _branch = _source_details(config)

    destination.parent.mkdir(parents=True, exist_ok=True)
    manifest_file.parent.mkdir(parents=True, exist_ok=True)

    if destination.exists():
        if not destination.is_dir() or not (destination / ".git").exists():
            raise UpstreamError(
                "Refusing to reinstall over a directory that is not a Git "
                f"checkout root: {destination}. Nothing was removed."
            )

        remote = run_git(
            "remote",
            "get-url",
            "origin",
            cwd=destination,
        )

        if remote.rstrip("/") != repository.rstrip("/"):
            raise UpstreamError(
                "Refusing to replace an unrelated Git checkout.\n"
                f"Existing remote: {remote}\n"
                f"Configured repository: {repository}"
            )

    staging_root, staged_checkout = _create_staging_root(
        destination.parent,
        ".uriel-upstream-reinstall-",
    )

    try:
        manifest = _clone_and_manifest(
            staged_checkout,
            config=config,
        )

        _replace_checkout(
            destination,
            staged_checkout,
            manifest_file,
            manifest,
        )

        return manifest

    finally:
        shutil.rmtree(staging_root, ignore_errors=True)
