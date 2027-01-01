

from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import subprocess
import tempfile

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from uriel.core.config import UrielConfig
from uriel.core.ledger import atomic_write
from uriel.core.paths import UrielPaths


MANAGED_FILES = (
    "bin/caelestia",
    "share/fish/vendor_completions.d/caelestia.fish",
    "share/licenses/caelestia-cli/LICENSE",
)

MANIFEST_SCHEMA = 1
DEFAULT_BUILD_TYPE = "Release"
CMAKE_GENERATOR = "Ninja"


class CLIManagerError(RuntimeError):
    """Caelestia CLI acquisition, build, or deployment failed."""


@dataclass(frozen=True, slots=True)
class CLIPaths:
    """Filesystem locations owned by the local Caelestia CLI manager."""

    source: Path
    build: Path
    manifest: Path
    prefix: Path


@dataclass(frozen=True, slots=True)
class CLIStatus:
    """Current state of the local Caelestia CLI installation."""

    source_exists: bool
    source_commit: str | None
    installed: bool
    installed_commit: str | None
    files_valid: bool
    executable: Path
    detail: str | None = None


@dataclass(frozen=True, slots=True)
class CLIResult:
    """Result of a successful CLI installation or update."""

    commit: str
    executable: Path
    installed_files: tuple[Path, ...]


# ---------------------------------------------------------------------------
# Path resolution
# ---------------------------------------------------------------------------

def resolve_cli_paths(paths: UrielPaths) -> CLIPaths:
    """
    Resolve CLI source, build, manifest, and installation paths.

    Inputs:
        paths: Canonical UrielPaths instance.

    Outputs:
        CLIPaths with absolute locations.

    Failures:
        Raises CLIManagerError for unsafe symlink locations.

    Side effects:
        None.
    """
    home = Path.home().resolve(strict=True)
    prefix = home / ".local"

    candidates = {
        "source": paths.upstream.parent / "cli",
        "build": paths.builds / "cli",
        "manifest": paths.state_root / "cli.json",
        "prefix": prefix,
    }

    for label, candidate in candidates.items():
        if candidate.is_symlink():
            raise CLIManagerError(
                f"Refusing symlinked CLI {label} path: {candidate}"
            )

    return CLIPaths(**candidates)


def _validate_prefix(prefix: Path) -> None:
    """
    Validate the user-local installation prefix.

    Inputs:
        prefix: Expected ~/.local directory.

    Outputs:
        None.

    Failures:
        Raises CLIManagerError if the prefix or its ancestors are unsafe.

    Side effects:
        None.
    """
    home = Path.home().resolve(strict=True)

    if prefix != home / ".local":
        raise CLIManagerError(
            f"Unexpected CLI installation prefix: {prefix}"
        )

    if prefix.is_symlink():
        raise CLIManagerError(
            f"Refusing symlinked installation prefix: {prefix}"
        )

    if prefix.exists() and not prefix.is_dir():
        raise CLIManagerError(
            f"Installation prefix is not a directory: {prefix}"
        )


def _ensure_directory(directory: Path) -> None:
    """
    Create a directory after checking existing path components.

    Inputs:
        directory: Directory to create.

    Outputs:
        None.

    Failures:
        Raises CLIManagerError for symlinks, non-directories, or I/O errors.

    Side effects:
        Creates missing directories.
    """
    directory = directory.expanduser()

    missing: list[Path] = []
    current = directory

    while not current.exists():
        if current.is_symlink():
            raise CLIManagerError(
                f"Refusing symlinked directory: {current}"
            )

        missing.append(current)
        parent = current.parent

        if parent == current:
            break

        current = parent

    if current.is_symlink() or not current.is_dir():
        raise CLIManagerError(
            f"Unsafe directory ancestor: {current}"
        )

    for candidate in reversed(missing):
        try:
            candidate.mkdir()
        except FileExistsError:
            if candidate.is_symlink() or not candidate.is_dir():
                raise CLIManagerError(
                    f"Directory was replaced by an unsafe path: {candidate}"
                )
        except OSError as exc:
            raise CLIManagerError(
                f"Could not create directory {candidate}: {exc}"
            ) from exc


def _destination(paths: CLIPaths, relative_path: str) -> Path:
    """
    Resolve an allowlisted installation destination safely.

    Inputs:
        paths: Resolved CLI paths.
        relative_path: Relative path from MANAGED_FILES.

    Outputs:
        Canonical destination path beneath ~/.local.

    Failures:
        Raises CLIManagerError for invalid paths or symlink components.

    Side effects:
        None.
    """
    if relative_path not in MANAGED_FILES:
        raise CLIManagerError(
            f"Refusing unmanaged installation path: {relative_path}"
        )

    _validate_prefix(paths.prefix)

    destination = paths.prefix / relative_path
    current = paths.prefix

    for component in Path(relative_path).parts:
        current = current / component

        if current.is_symlink():
            raise CLIManagerError(
                f"Refusing symlinked installation path: {current}"
            )

    if destination.exists() and not destination.is_file():
        raise CLIManagerError(
            f"Managed destination is not a regular file: {destination}"
        )

    try:
        destination.resolve(strict=False).relative_to(paths.prefix)
    except (OSError, RuntimeError, ValueError) as exc:
        raise CLIManagerError(
            f"Installation destination escapes ~/.local: {destination}"
        ) from exc

    return destination


# ---------------------------------------------------------------------------
# Subprocess operations
# ---------------------------------------------------------------------------

def _run(
    command: list[str],
    *,
    cwd: Path | None = None,
    environment: dict[str, str] | None = None,
    description: str,
) -> str:
    """
    Execute a subprocess and return its standard output.

    Inputs:
        command: Argument vector, never a shell command string.
        cwd: Optional working directory.
        environment: Optional complete process environment.
        description: Human-readable operation name.

    Outputs:
        Standard output with trailing whitespace removed.

    Failures:
        Raises CLIManagerError for execution or nonzero exit failures.

    Side effects:
        Executes the requested external process.
    """
    try:
        completed = subprocess.run(
            command,
            cwd=cwd,
            env=environment,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )
    except OSError as exc:
        raise CLIManagerError(
            f"Could not start {description}: {exc}"
        ) from exc

    if completed.returncode != 0:
        detail = completed.stderr.strip() or completed.stdout.strip()

        raise CLIManagerError(
            f"{description} failed with exit code "
            f"{completed.returncode}."
            + (f"\n{detail}" if detail else "")
        )

    return completed.stdout.strip()


def _git(
    source: Path,
    *arguments: str,
    description: str,
) -> str:
    """Run Git against the managed CLI checkout."""
    return _run(
        ["git", *arguments],
        cwd=source,
        description=description,
    )


# ---------------------------------------------------------------------------
# Source checkout
# ---------------------------------------------------------------------------

def _validate_source(
    source: Path,
    config: UrielConfig,
) -> str:
    """
    Validate the managed CLI Git checkout.

    Inputs:
        source: CLI repository directory.
        config: Validated Uriel configuration.

    Outputs:
        Current checkout commit hash.

    Failures:
        Raises CLIManagerError for invalid origin, branch, or dirty state.

    Side effects:
        Executes read-only Git commands.
    """
    if source.is_symlink() or not source.is_dir():
        raise CLIManagerError(
            f"CLI source is missing or unsafe: {source}"
        )

    git_directory = source / ".git"

    if git_directory.is_symlink() or not git_directory.exists():
        raise CLIManagerError(
            f"CLI source is not a valid Git checkout: {source}"
        )

    origin = _git(
        source,
        "remote",
        "get-url",
        "origin",
        description="Reading CLI repository origin",
    )

    if origin != config.cli_source.url:
        raise CLIManagerError(
            "CLI checkout origin does not match configured repository.\n"
            f"Expected: {config.cli_source.url}\n"
            f"Found:    {origin}"
        )

    branch = _git(
        source,
        "branch",
        "--show-current",
        description="Reading CLI checkout branch",
    )

    if branch != config.cli_source.branch:
        raise CLIManagerError(
            "CLI checkout is on an unexpected branch.\n"
            f"Expected: {config.cli_source.branch}\n"
            f"Found:    {branch}"
        )

    status = _git(
        source,
        "status",
        "--porcelain",
        "--untracked-files=all",
        description="Checking CLI checkout modifications",
    )

    if status:
        raise CLIManagerError(
            "CLI source checkout contains local modifications. "
            "Refusing to overwrite it."
        )

    commit = _git(
        source,
        "rev-parse",
        "HEAD",
        description="Reading CLI checkout commit",
    )

    if len(commit) != 40 or any(
        character not in "0123456789abcdef"
        for character in commit.lower()
    ):
        raise CLIManagerError(
            f"Git returned an invalid CLI commit hash: {commit!r}"
        )

    return commit


def _clone_source(
    source: Path,
    config: UrielConfig,
) -> str:
    """
    Clone the configured CLI repository into its managed source location.

    Inputs:
        source: Destination checkout path.
        config: Validated Uriel configuration.

    Outputs:
        Cloned checkout commit hash.

    Failures:
        Raises CLIManagerError if cloning or validation fails.

    Side effects:
        Creates the source parent and atomically promotes a temporary clone.
    """
    if source.exists() or source.is_symlink():
        raise CLIManagerError(
            f"CLI source destination already exists: {source}"
        )

    _ensure_directory(source.parent)

    staging_root = Path(
        tempfile.mkdtemp(
            prefix=".uriel-cli-clone-",
            dir=source.parent,
        )
    )
    staged_source = staging_root / "checkout"

    try:
        _run(
            [
                "git",
                "clone",
                "--branch",
                config.cli_source.branch,
                "--single-branch",
                config.cli_source.url,
                str(staged_source),
            ],
            description="Cloning Caelestia CLI",
        )

        commit = _validate_source(staged_source, config)

        try:
            staged_source.rename(source)
        except OSError as exc:
            raise CLIManagerError(
                f"Could not promote CLI checkout to {source}: {exc}"
            ) from exc

        return commit

    finally:
        shutil.rmtree(staging_root, ignore_errors=True)


def _acquire_source(
    paths: CLIPaths,
    config: UrielConfig,
) -> str:
    """
    Reuse a valid checkout or acquire the configured CLI repository.

    Inputs:
        paths: Resolved CLI paths.
        config: Validated Uriel configuration.

    Outputs:
        Current checkout commit hash.

    Failures:
        Raises CLIManagerError for invalid existing checkouts or clone errors.

    Side effects:
        Clones the repository only when the checkout is absent.
    """
    if paths.source.exists():
        return _validate_source(paths.source, config)

    return _clone_source(paths.source, config)


def _update_source(
    paths: CLIPaths,
    config: UrielConfig,
) -> str:
    """
    Fast-forward the managed CLI checkout to its configured remote branch.

    Inputs:
        paths: Resolved CLI paths.
        config: Validated Uriel configuration.

    Outputs:
        Updated checkout commit hash.

    Failures:
        Raises CLIManagerError if checkout validation or fast-forward fails.

    Side effects:
        Fetches remote refs and advances the local checkout.
    """
    _validate_source(paths.source, config)

    _git(
        paths.source,
        "fetch",
        "--prune",
        "origin",
        config.cli_source.branch,
        description="Fetching Caelestia CLI updates",
    )

    _git(
        paths.source,
        "merge",
        "--ff-only",
        "FETCH_HEAD",
        description="Fast-forwarding Caelestia CLI",
    )

    return _validate_source(paths.source, config)


# ---------------------------------------------------------------------------
# Manifest
# ---------------------------------------------------------------------------

def _file_hash(path: Path) -> str:
    """Return the SHA-256 digest of a regular file."""
    if path.is_symlink() or not path.is_file():
        raise CLIManagerError(
            f"Cannot hash a missing or unsafe managed file: {path}"
        )

    digest = hashlib.sha256()

    try:
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
    except OSError as exc:
        raise CLIManagerError(
            f"Could not read managed file {path}: {exc}"
        ) from exc

    return digest.hexdigest()


def _load_manifest(paths: CLIPaths) -> dict[str, Any] | None:
    """
    Load and strictly validate the CLI ownership manifest.

    Inputs:
        paths: Resolved CLI paths.

    Outputs:
        Validated manifest, or None if it does not exist.

    Failures:
        Raises CLIManagerError for malformed or unsafe manifests.

    Side effects:
        Reads the manifest.
    """
    manifest_path = paths.manifest

    if manifest_path.is_symlink():
        raise CLIManagerError(
            f"Refusing symlinked CLI manifest: {manifest_path}"
        )

    if not manifest_path.exists():
        return None

    if not manifest_path.is_file():
        raise CLIManagerError(
            f"CLI manifest is not a regular file: {manifest_path}"
        )

    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CLIManagerError(
            f"Could not read CLI manifest {manifest_path}: {exc}"
        ) from exc

    if not isinstance(manifest, dict):
        raise CLIManagerError("CLI manifest root must be an object.")

    if manifest.get("schema") != MANIFEST_SCHEMA:
        raise CLIManagerError(
            "Unsupported CLI manifest schema."
        )

    if manifest.get("repository") is None or not isinstance(
        manifest.get("repository"), str
    ):
        raise CLIManagerError(
            "CLI manifest has no valid repository field."
        )

    if not isinstance(manifest.get("branch"), str):
        raise CLIManagerError(
            "CLI manifest has no valid branch field."
        )

    commit = manifest.get("commit")

    if (
        not isinstance(commit, str)
        or len(commit) != 40
        or any(character not in "0123456789abcdef" for character in commit.lower())
    ):
        raise CLIManagerError(
            "CLI manifest has an invalid commit hash."
        )

    if manifest.get("prefix") != str(paths.prefix):
        raise CLIManagerError(
            "CLI manifest belongs to a different installation prefix."
        )

    files = manifest.get("files")

    if not isinstance(files, dict) or "bin/caelestia" not in files:
        raise CLIManagerError(
            "CLI manifest has an invalid managed-files map."
        )

    for relative_path, digest in files.items():
        if relative_path not in MANAGED_FILES:
            raise CLIManagerError(
                f"CLI manifest claims an unsupported path: {relative_path}"
            )

        if (
            not isinstance(digest, str)
            or len(digest) != 64
            or any(character not in "0123456789abcdef" for character in digest)
        ):
            raise CLIManagerError(
                f"CLI manifest has an invalid SHA-256 digest for {relative_path}."
            )

    return manifest


def _verify_manifest_files(
    paths: CLIPaths,
    manifest: dict[str, Any],
) -> None:
    """
    Verify that every manifest-owned file still matches its recorded digest.

    Inputs:
        paths: Resolved CLI paths.
        manifest: Validated ownership manifest.

    Outputs:
        None.

    Failures:
        Raises CLIManagerError if a file is missing, unsafe, or modified.

    Side effects:
        Reads managed installation files.
    """
    for relative_path, expected_hash in manifest["files"].items():
        destination = _destination(paths, relative_path)

        if not destination.is_file():
            raise CLIManagerError(
                f"Managed CLI file is missing: {destination}"
            )

        actual_hash = _file_hash(destination)

        if actual_hash != expected_hash:
            raise CLIManagerError(
                "Managed CLI file was modified outside Uriel. "
                f"Refusing to overwrite it: {destination}"
            )


def _build_manifest(
    paths: CLIPaths,
    config: UrielConfig,
    commit: str,
    installed_files: dict[str, bytes],
) -> dict[str, Any]:
    """
    Create the ownership manifest for staged installation files.

    Inputs:
        paths: Resolved CLI paths.
        config: Validated Uriel configuration.
        commit: Source commit being installed.
        installed_files: Relative paths mapped to staged file bytes.

    Outputs:
        JSON-serializable manifest.

    Failures:
        Raises CLIManagerError if an unsupported path is supplied.

    Side effects:
        None.
    """
    hashes: dict[str, str] = {}

    for relative_path, contents in installed_files.items():
        if relative_path not in MANAGED_FILES:
            raise CLIManagerError(
                f"Build produced an unsupported installation path: {relative_path}"
            )

        hashes[relative_path] = hashlib.sha256(contents).hexdigest()

    if "bin/caelestia" not in hashes:
        raise CLIManagerError(
            "CLI build did not produce the required executable."
        )

    return {
        "schema": MANIFEST_SCHEMA,
        "repository": config.cli_source.url,
        "branch": config.cli_source.branch,
        "commit": commit,
        "prefix": str(paths.prefix),
        "files": hashes,
    }


# ---------------------------------------------------------------------------
# Build and staging
# ---------------------------------------------------------------------------

def _build_and_stage(
    paths: CLIPaths,
    *,
    build_type: str,
) -> tuple[dict[str, bytes], dict[str, int]]:
    """
    Build the CLI and collect only explicitly managed installation files.

    Inputs:
        paths: Resolved CLI paths.
        build_type: CMake build configuration.

    Outputs:
        Tuple of relative-path file contents and file modes.

    Failures:
        Raises CLIManagerError for missing tools, build errors, or missing
        required executable.

    Side effects:
        Creates and modifies the CLI build cache and a temporary install stage.
    """
    if not build_type.strip():
        raise CLIManagerError("CLI build type cannot be empty.")

    for tool in ("cmake", "ninja"):
        if shutil.which(tool) is None:
            raise CLIManagerError(
                f"Required CLI build tool is missing from PATH: {tool}"
            )

    _ensure_directory(paths.build)

    stage_root = Path(
        tempfile.mkdtemp(
            prefix=".uriel-cli-stage-",
            dir=paths.build,
        )
    )

    try:
        configure_command = [
            "cmake",
            "-S",
            str(paths.source),
            "-B",
            str(paths.build),
            "-G",
            CMAKE_GENERATOR,
            f"-DCMAKE_BUILD_TYPE={build_type}",
            f"-DCMAKE_INSTALL_PREFIX={paths.prefix}",
        ]

        _run(
            configure_command,
            description="Configuring Caelestia CLI",
        )

        _run(
            ["cmake", "--build", str(paths.build)],
            description="Building Caelestia CLI",
        )

        environment = os.environ.copy()
        environment["DESTDIR"] = str(stage_root)

        _run(
            ["cmake", "--install", str(paths.build)],
            environment=environment,
            description="Staging Caelestia CLI installation",
        )

        staged_prefix = stage_root / paths.prefix.relative_to("/")

        installed_files: dict[str, bytes] = {}
        installed_modes: dict[str, int] = {}

        for relative_path in MANAGED_FILES:
            staged_file = staged_prefix / relative_path

            if not staged_file.exists():
                if relative_path == "bin/caelestia":
                    raise CLIManagerError(
                        "CLI installation did not produce "
                        f"the required executable: {staged_file}"
                    )
                continue

            if staged_file.is_symlink() or not staged_file.is_file():
                raise CLIManagerError(
                    f"CLI installation produced an unsafe file: {staged_file}"
                )

            try:
                installed_files[relative_path] = staged_file.read_bytes()
                installed_modes[relative_path] = (
                    stat.S_IMODE(staged_file.stat().st_mode)
                )
            except OSError as exc:
                raise CLIManagerError(
                    f"Could not read staged CLI file {staged_file}: {exc}"
                ) from exc

        if not installed_modes["bin/caelestia"] & 0o111:
            raise CLIManagerError(
                "Staged caelestia executable does not have execute permissions."
            )

        return installed_files, installed_modes

    finally:
        shutil.rmtree(stage_root, ignore_errors=True)


# ---------------------------------------------------------------------------
# Transactional file installation
# ---------------------------------------------------------------------------

def _snapshot_file(path: Path) -> tuple[bytes, int] | None:
    """Capture a regular file's bytes and permission bits."""
    if path.is_symlink():
        raise CLIManagerError(
            f"Refusing to snapshot symlink: {path}"
        )

    if not path.exists():
        return None

    if not path.is_file():
        raise CLIManagerError(
            f"Cannot snapshot non-regular file: {path}"
        )

    try:
        return path.read_bytes(), stat.S_IMODE(path.stat().st_mode)
    except OSError as exc:
        raise CLIManagerError(
            f"Could not snapshot {path}: {exc}"
        ) from exc


def _restore_files(
    snapshots: dict[Path, tuple[bytes, int] | None],
) -> list[str]:
    """
    Restore file snapshots after an unsuccessful transaction.

    Inputs:
        snapshots: Paths mapped to previous contents/modes, or None if absent.

    Outputs:
        List of rollback errors.

    Failures:
        Individual rollback errors are returned to the caller.

    Side effects:
        Recreates or removes files to restore their previous state.
    """
    failures: list[str] = []

    for path, snapshot in reversed(list(snapshots.items())):
        try:
            if snapshot is None:
                path.unlink(missing_ok=True)
                continue

            contents, mode = snapshot
            atomic_write(path, contents, mode)

        except OSError as exc:
            failures.append(f"{path}: {exc}")

    return failures


def _install_staged_files(
    paths: CLIPaths,
    config: UrielConfig,
    commit: str,
    installed_files: dict[str, bytes],
    installed_modes: dict[str, int],
) -> tuple[Path, ...]:
    """
    Atomically promote staged CLI files and update the ownership manifest.

    Inputs:
        paths: Resolved CLI paths.
        config: Validated Uriel configuration.
        commit: Source commit being installed.
        installed_files: Relative paths mapped to file bytes.
        installed_modes: Relative paths mapped to permission bits.

    Outputs:
        Tuple of installed absolute paths.

    Failures:
        Raises CLIManagerError for ownership conflicts or failed promotion.

    Side effects:
        Creates or replaces managed CLI files and writes the manifest.
    """
    _validate_prefix(paths.prefix)
    previous_manifest = _load_manifest(paths)

    if previous_manifest is not None:
        if previous_manifest["repository"] != config.cli_source.url:
            raise CLIManagerError(
                "Installed CLI belongs to a different repository. "
                "Refusing to replace it."
            )

        if previous_manifest["branch"] != config.cli_source.branch:
            raise CLIManagerError(
                "Installed CLI belongs to a different branch. "
                "Refusing to replace it."
            )

        _verify_manifest_files(paths, previous_manifest)

    previous_files = (
        set(previous_manifest["files"])
        if previous_manifest is not None
        else set()
    )

    next_files = set(installed_files)
    all_managed_paths = previous_files | next_files

    destinations = {
        relative_path: _destination(paths, relative_path)
        for relative_path in all_managed_paths
    }

    snapshots: dict[Path, tuple[bytes, int] | None] = {}
    manifest_snapshot = _snapshot_file(paths.manifest)

    for relative_path, destination in destinations.items():
        snapshot = _snapshot_file(destination)

        if snapshot is not None and relative_path not in previous_files:
            raise CLIManagerError(
                "An unmanaged file already occupies a CLI destination. "
                f"Refusing to overwrite it: {destination}"
            )

        snapshots[destination] = snapshot

    new_manifest = _build_manifest(
        paths,
        config,
        commit,
        installed_files,
    )

    try:
        for relative_path, contents in installed_files.items():
            destination = destinations[relative_path]
            _ensure_directory(destination.parent)

            atomic_write(
                destination,
                contents,
                installed_modes[relative_path],
            )

        for obsolete_path in previous_files - next_files:
            destinations[obsolete_path].unlink(missing_ok=True)

        _ensure_directory(paths.manifest.parent)

        atomic_write(
            paths.manifest,
            (
                json.dumps(
                    new_manifest,
                    indent=2,
                    sort_keys=True,
                )
                + "\n"
            ).encode("utf-8"),
            0o600,
        )

    except BaseException as exc:
        rollback_failures = _restore_files(snapshots)

        try:
            if manifest_snapshot is None:
                paths.manifest.unlink(missing_ok=True)
            else:
                contents, mode = manifest_snapshot
                atomic_write(paths.manifest, contents, mode)
        except OSError as rollback_error:
            rollback_failures.append(
                f"{paths.manifest}: {rollback_error}"
            )

        message = f"CLI installation failed: {exc}"

        if rollback_failures:
            message += (
                "\nRollback was incomplete:\n  "
                + "\n  ".join(rollback_failures)
            )

        raise CLIManagerError(message) from exc

    return tuple(
        destinations[relative_path]
        for relative_path in sorted(next_files)
    )


# ---------------------------------------------------------------------------
# Public lifecycle API
# ---------------------------------------------------------------------------

def install_cli(
    config: UrielConfig,
    paths: UrielPaths,
    *,
    build_type: str = DEFAULT_BUILD_TYPE,
) -> CLIResult:
    """
    Install the configured Caelestia CLI into ~/.local.

    Inputs:
        config: Validated Uriel configuration.
        paths: Canonical Uriel paths.
        build_type: CMake build configuration.

    Outputs:
        CLIResult describing the installed commit and files.

    Failures:
        Raises CLIManagerError for source, build, ownership, or install errors.

    Side effects:
        Acquires source if absent, builds the CLI, and promotes managed files.
    """
    cli_paths = resolve_cli_paths(paths)
    commit = _acquire_source(cli_paths, config)

    installed_files, installed_modes = _build_and_stage(
        cli_paths,
        build_type=build_type,
    )

    installed_paths = _install_staged_files(
        cli_paths,
        config,
        commit,
        installed_files,
        installed_modes,
    )

    return CLIResult(
        commit=commit,
        executable=cli_paths.prefix / "bin" / "caelestia",
        installed_files=installed_paths,
    )


def update_cli(
    config: UrielConfig,
    paths: UrielPaths,
    *,
    build_type: str = DEFAULT_BUILD_TYPE,
) -> CLIResult:
    """
    Update the CLI source and rebuild its managed local installation.

    Inputs:
        config: Validated Uriel configuration.
        paths: Canonical Uriel paths.
        build_type: CMake build configuration.

    Outputs:
        CLIResult describing the updated commit and files.

    Failures:
        Raises CLIManagerError if source update, verification, build, or
        promotion fails.

    Side effects:
        Fast-forwards the source checkout, builds, and updates managed files.
    """
    cli_paths = resolve_cli_paths(paths)
    manifest = _load_manifest(cli_paths)

    if manifest is None:
        raise CLIManagerError(
            "No managed CLI installation exists. "
            "Use 'uriel cli install' first."
        )

    if manifest["repository"] != config.cli_source.url:
        raise CLIManagerError(
            "Installed CLI belongs to a different repository."
        )

    if manifest["branch"] != config.cli_source.branch:
        raise CLIManagerError(
            "Installed CLI belongs to a different branch."
        )

    _verify_manifest_files(cli_paths, manifest)

    commit = _update_source(cli_paths, config)

    installed_files, installed_modes = _build_and_stage(
        cli_paths,
        build_type=build_type,
    )

    installed_paths = _install_staged_files(
        cli_paths,
        config,
        commit,
        installed_files,
        installed_modes,
    )

    return CLIResult(
        commit=commit,
        executable=cli_paths.prefix / "bin" / "caelestia",
        installed_files=installed_paths,
    )


def cli_status(
    config: UrielConfig,
    paths: UrielPaths,
) -> CLIStatus:
    """
    Inspect the local CLI checkout and installation without modifying them.

    Inputs:
        config: Validated Uriel configuration.
        paths: Canonical Uriel paths.

    Outputs:
        CLIStatus describing source and installation state.

    Failures:
        Raises CLIManagerError for malformed ownership metadata or unsafe paths.

    Side effects:
        Executes read-only Git commands and reads managed files.
    """
    cli_paths = resolve_cli_paths(paths)
    source_commit: str | None = None
    source_exists = cli_paths.source.exists()

    if source_exists:
        source_commit = _validate_source(cli_paths.source, config)

    manifest = _load_manifest(cli_paths)

    if manifest is None:
        return CLIStatus(
            source_exists=source_exists,
            source_commit=source_commit,
            installed=False,
            installed_commit=None,
            files_valid=False,
            executable=cli_paths.prefix / "bin" / "caelestia",
            detail="No Uriel-managed CLI installation manifest exists.",
        )

    if manifest["repository"] != config.cli_source.url:
        raise CLIManagerError(
            "Installed CLI belongs to a different repository."
        )

    if manifest["branch"] != config.cli_source.branch:
        raise CLIManagerError(
            "Installed CLI belongs to a different branch."
        )

    try:
        _verify_manifest_files(cli_paths, manifest)
    except CLIManagerError as exc:
        return CLIStatus(
            source_exists=source_exists,
            source_commit=source_commit,
            installed=True,
            installed_commit=manifest["commit"],
            files_valid=False,
            executable=cli_paths.prefix / "bin" / "caelestia",
            detail=str(exc),
        )

    return CLIStatus(
        source_exists=source_exists,
        source_commit=source_commit,
        installed=True,
        installed_commit=manifest["commit"],
        files_valid=True,
        executable=cli_paths.prefix / "bin" / "caelestia",
    )


def verify_cli(
    config: UrielConfig,
    paths: UrielPaths,
) -> CLIStatus:
    """
    Verify that the CLI source and installed files are both available.

    Inputs:
        config: Validated Uriel configuration.
        paths: Canonical Uriel paths.

    Outputs:
        Verified CLIStatus.

    Failures:
        Raises CLIManagerError if the source or installation is incomplete.

    Side effects:
        Performs read-only source and file verification.
    """
    status = cli_status(config, paths)

    if not status.source_exists:
        raise CLIManagerError(
            "CLI source checkout is missing."
        )

    if not status.installed:
        raise CLIManagerError(
            status.detail or "CLI is not installed."
        )

    if not status.files_valid:
        raise CLIManagerError(
            status.detail or "CLI installation verification failed."
        )

    return status


def remove_cli(
    config: UrielConfig,
    paths: UrielPaths,
) -> tuple[Path, ...]:
    """
    Remove only unchanged files owned by the CLI manifest.

    Inputs:
        config: Validated Uriel configuration.
        paths: Canonical Uriel paths.

    Outputs:
        Tuple of removed installation paths.

    Failures:
        Raises CLIManagerError for ownership mismatches, modified files,
        unsafe paths, or incomplete removal.

    Side effects:
        Removes managed files and the ownership manifest.
        Retains the source checkout and build cache.
    """
    cli_paths = resolve_cli_paths(paths)
    manifest = _load_manifest(cli_paths)

    if manifest is None:
        raise CLIManagerError(
            "No managed CLI installation exists."
        )

    if manifest["repository"] != config.cli_source.url:
        raise CLIManagerError(
            "Installed CLI belongs to a different repository. "
            "Refusing removal."
        )

    if manifest["branch"] != config.cli_source.branch:
        raise CLIManagerError(
            "Installed CLI belongs to a different branch. "
            "Refusing removal."
        )

    _verify_manifest_files(cli_paths, manifest)

    destinations = {
        relative_path: _destination(cli_paths, relative_path)
        for relative_path in manifest["files"]
    }

    snapshots: dict[Path, tuple[bytes, int] | None] = {}

    for destination in destinations.values():
        snapshots[destination] = _snapshot_file(destination)

    manifest_snapshot = _snapshot_file(cli_paths.manifest)

    removed_paths = tuple(destinations.values())

    try:
        for destination in removed_paths:
            destination.unlink()

        cli_paths.manifest.unlink()

    except BaseException as exc:
        rollback_failures = _restore_files(snapshots)

        try:
            if manifest_snapshot is not None:
                contents, mode = manifest_snapshot
                atomic_write(cli_paths.manifest, contents, mode)
        except OSError as rollback_error:
            rollback_failures.append(
                f"{cli_paths.manifest}: {rollback_error}"
            )

        message = f"CLI removal failed: {exc}"

        if rollback_failures:
            message += (
                "\nRollback was incomplete:\n  "
                + "\n  ".join(rollback_failures)
            )

        raise CLIManagerError(message) from exc

    return removed_paths
