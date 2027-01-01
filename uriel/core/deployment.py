

from __future__ import annotations

import shutil
import tempfile

from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4


class DeploymentError(RuntimeError):
    """A live deployment, backup, or recovery operation failed."""


@dataclass(frozen=True, slots=True)
class DeploymentStatus:
    """Filesystem status of a deployment and its backup."""

    destination: Path
    backup: Path
    deployed: bool
    backed_up: bool


@dataclass(frozen=True, slots=True)
class DeploymentResult:
    """Result of a committed deployment operation."""

    destination: Path
    backup: Path
    previous_deployment_backed_up: bool
    retired_backup: Path | None = None


def _resolve_path(path: Path, *, label: str) -> Path:
    """
    Resolve a deployment path while rejecting a symlink at its final component.

    Input:
        path: Filesystem path.
        label: Human-readable path description.

    Output:
        Canonical absolute path.

    Failures:
        Raises DeploymentError for symlinks or resolution errors.

    Side effects:
        Reads filesystem metadata.
    """
    candidate = Path(path).expanduser()

    if candidate.is_symlink():
        raise DeploymentError(
            f"{label} cannot be a symlink: {candidate}"
        )

    try:
        return candidate.resolve(strict=False)
    except (OSError, RuntimeError) as exc:
        raise DeploymentError(
            f"Could not resolve {label} path {candidate}: {exc}"
        ) from exc


def _validate_directory(
    directory: Path,
    *,
    label: str,
    require_shell: bool = False,
) -> None:
    """
    Validate a directory intended to contain a Caelestia deployment.

    Input:
        directory: Canonical directory path.
        label: Human-readable description.
        require_shell: Require a regular shell.qml entry point.

    Output:
        None.

    Failures:
        Raises DeploymentError for missing directories, invalid types,
        symlinked roots, or missing shell.qml.

    Side effects:
        Reads filesystem metadata.
    """
    if directory.is_symlink() or not directory.is_dir():
        raise DeploymentError(
            f"{label} is not a valid directory: {directory}"
        )

    if require_shell:
        shell_entry = directory / "shell.qml"

        if shell_entry.is_symlink() or not shell_entry.is_file():
            raise DeploymentError(
                f"{label} does not contain a valid shell.qml: {directory}"
            )


def _validate_managed_target(
    destination: Path,
    backup: Path,
) -> None:
    """
    Ensure deployment targets cannot replace broad filesystem locations.

    Input:
        destination: Live deployment directory.
        backup: Backup directory.

    Output:
        None.

    Failures:
        Raises DeploymentError for unsafe or overlapping paths.

    Side effects:
        None.
    """
    home = Path.home().resolve()

    if destination == destination.parent:
        raise DeploymentError(
            "The filesystem root cannot be a deployment destination."
        )

    if destination == home:
        raise DeploymentError(
            "The home directory cannot be a deployment destination."
        )

    if backup == destination or backup.parent != destination.parent:
        raise DeploymentError(
            "The deployment backup must be a sibling of the destination."
        )

    for protected in (home,):
        if destination in protected.parents:
            raise DeploymentError(
                f"Refusing to deploy over a parent of {protected}: "
                f"{destination}"
            )


def _backup_path(
    destination: Path,
    backup: Path | None,
) -> Path:
    """
    Resolve the backup location.

    Input:
        destination: Live deployment directory.
        backup: Optional explicit backup directory.

    Output:
        Canonical backup path.

    Failures:
        Raises DeploymentError for invalid paths.

    Side effects:
        None.
    """
    selected = (
        backup
        if backup is not None
        else destination.with_name(f"{destination.name}.backup")
    )

    return _resolve_path(selected, label="Deployment backup")


def _remove_path(path: Path) -> None:
    """
    Remove a file, symlink, or directory without following a symlink root.

    Input:
        path: Filesystem entry to remove.

    Output:
        None.

    Failures:
        Raises DeploymentError if removal fails.

    Side effects:
        Permanently removes the specified filesystem entry.
    """
    try:
        if path.is_symlink() or path.is_file():
            path.unlink(missing_ok=True)
        elif path.is_dir():
            shutil.rmtree(path)
    except OSError as exc:
        raise DeploymentError(
            f"Could not remove deployment path {path}: {exc}"
        ) from exc


def _create_sibling_directory(
    destination: Path,
    *,
    prefix: str,
) -> Path:
    """
    Create a unique temporary directory beside the deployment destination.

    Input:
        destination: Target directory.
        prefix: Temporary directory name prefix.

    Output:
        Newly created directory.

    Failures:
        Raises DeploymentError if creation fails.

    Side effects:
        Creates a directory on the destination filesystem.
    """
    try:
        destination.parent.mkdir(parents=True, exist_ok=True)

        return Path(
            tempfile.mkdtemp(
                prefix=prefix,
                dir=destination.parent,
            )
        )
    except OSError as exc:
        raise DeploymentError(
            f"Could not create deployment staging directory: {exc}"
        ) from exc


def deployment_status(
    destination: Path,
    *,
    backup: Path | None = None,
) -> DeploymentStatus:
    """
    Inspect the live deployment and its backup without modifying either.

    Input:
        destination: Configured live deployment directory.
        backup: Optional backup directory.

    Output:
        DeploymentStatus describing existing deployment directories.

    Failures:
        Raises DeploymentError for unsafe paths or invalid directory types.

    Side effects:
        Reads filesystem metadata.
    """
    destination = _resolve_path(
        destination,
        label="Deployment destination",
    )

    backup_path = _backup_path(destination, backup)

    _validate_managed_target(destination, backup_path)

    for directory, label in (
        (destination, "Live deployment"),
        (backup_path, "Deployment backup"),
    ):
        if directory.exists():
            _validate_directory(directory, label=label)

    return DeploymentStatus(
        destination=destination,
        backup=backup_path,
        deployed=destination.is_dir(),
        backed_up=backup_path.is_dir(),
    )


def prepare_deployment(
    source: Path,
    destination: Path,
) -> Path:
    """
    Copy a prepared Caelestia workspace into a sibling staging directory.

    Input:
        source: Completed workspace source directory.
        destination: Intended live deployment directory.

    Output:
        Path to the prepared staging directory.

    Failures:
        Raises DeploymentError for invalid paths, missing shell.qml,
        overlapping directories, or copy failures.

    Side effects:
        Creates a complete staging copy beside the destination.
        Does not modify the live deployment or the source workspace.
    """
    source = _resolve_path(source, label="Deployment source")
    destination = _resolve_path(
        destination,
        label="Deployment destination",
    )

    backup = _backup_path(destination, None)

    _validate_managed_target(destination, backup)
    _validate_directory(
        source,
        label="Deployment source",
        require_shell=True,
    )

    if (
        source == destination
        or source in destination.parents
        or destination in source.parents
    ):
        raise DeploymentError(
            "Deployment source and destination must not overlap."
        )

    staging = _create_sibling_directory(
        destination,
        prefix=f".{destination.name}.staging-",
    )

    try:
        shutil.copytree(
            source,
            staging,
            symlinks=True,
            dirs_exist_ok=True,
        )

        _validate_directory(
            staging,
            label="Prepared deployment",
            require_shell=True,
        )

    except (OSError, DeploymentError) as exc:
        try:
            _remove_path(staging)
        except DeploymentError as cleanup_error:
            raise DeploymentError(
                f"Deployment preparation failed: {exc}. "
                f"Staging cleanup also failed: {cleanup_error}"
            ) from exc

        if isinstance(exc, DeploymentError):
            raise

        raise DeploymentError(
            f"Could not prepare deployment from {source}: {exc}"
        ) from exc

    return staging


def promote_deployment(
    staging: Path,
    destination: Path,
    *,
    backup: Path | None = None,
) -> DeploymentResult:
    """
    Atomically promote a prepared deployment while preserving rollback.

    Input:
        staging: Prepared sibling staging directory.
        destination: Live deployment directory.
        backup: Optional backup directory.

    Output:
        DeploymentResult describing the committed deployment.

    Failures:
        Raises DeploymentError if validation, replacement, or rollback fails.
        Existing deployments are restored whenever promotion fails.

    Side effects:
        Renames staging into the live location.
        Moves the previous live deployment into backup.
        Retires an older backup only after successful promotion.
    """
    staging = _resolve_path(staging, label="Deployment staging")
    destination = _resolve_path(
        destination,
        label="Deployment destination",
    )
    backup_path = _backup_path(destination, backup)

    _validate_managed_target(destination, backup_path)
    _validate_directory(
        staging,
        label="Deployment staging",
        require_shell=True,
    )

    if staging.parent != destination.parent:
        raise DeploymentError(
            "Staging must be a sibling of the live deployment "
            "to guarantee same-filesystem promotion."
        )

    if staging in (destination, backup_path):
        raise DeploymentError(
            "Staging cannot be the live deployment or its backup."
        )

    if destination.exists():
        _validate_directory(
            destination,
            label="Existing live deployment",
        )

    if backup_path.exists():
        _validate_directory(
            backup_path,
            label="Existing deployment backup",
        )

    retired_backup: Path | None = None

    if backup_path.exists():
        retired_backup = backup_path.with_name(
            f".{backup_path.name}.retired-{uuid4().hex}"
        )

    previous_backed_up = False
    previous_backup_retired = False
    staging_promoted = False

    try:
        if retired_backup is not None:
            backup_path.rename(retired_backup)
            previous_backup_retired = True

        if destination.exists():
            destination.rename(backup_path)
            previous_backed_up = True

        staging.rename(destination)
        staging_promoted = True

    except OSError as exc:
        rollback_errors: list[str] = []

        if staging_promoted and destination.exists():
            try:
                destination.rename(staging)
            except OSError as rollback_exc:
                rollback_errors.append(
                    f"Could not return staging directory: {rollback_exc}"
                )

        if previous_backed_up and backup_path.exists():
            try:
                backup_path.rename(destination)
            except OSError as rollback_exc:
                rollback_errors.append(
                    f"Could not restore previous deployment: {rollback_exc}"
                )

        if previous_backup_retired and retired_backup is not None:
            try:
                retired_backup.rename(backup_path)
            except OSError as rollback_exc:
                rollback_errors.append(
                    f"Could not restore previous backup: {rollback_exc}"
                )

        detail = f"Deployment promotion failed: {exc}"

        if rollback_errors:
            detail += " Rollback failures: " + "; ".join(rollback_errors)

        raise DeploymentError(detail) from exc

    if retired_backup is not None:
        try:
            _remove_path(retired_backup)
            retired_backup = None
        except DeploymentError:
            # The deployment is already committed. Preserve the old backup
            # rather than misreporting a successful promotion as a failure.
            pass

    return DeploymentResult(
        destination=destination,
        backup=backup_path,
        previous_deployment_backed_up=previous_backed_up,
        retired_backup=retired_backup,
    )


def restore_deployment(
    destination: Path,
    *,
    backup: Path | None = None,
) -> Path:
    """
    Restore the previous deployment and preserve rollback on failure.

    Input:
        destination: Current live deployment directory.
        backup: Optional previous deployment directory.

    Output:
        Restored live deployment path.

    Failures:
        Raises DeploymentError if the backup is missing, invalid,
        or replacement and rollback both fail.

    Side effects:
        Moves the current deployment aside and consumes the backup.
        Removes the replaced deployment after successful restoration.
    """
    destination = _resolve_path(
        destination,
        label="Deployment destination",
    )
    backup_path = _backup_path(destination, backup)

    _validate_managed_target(destination, backup_path)

    _validate_directory(
        backup_path,
        label="Deployment backup",
        require_shell=True,
    )

    if destination.exists():
        _validate_directory(
            destination,
            label="Current deployment",
        )

    displaced = destination.with_name(
        f".{destination.name}.displaced-{uuid4().hex}"
    )

    current_displaced = False
    backup_restored = False

    try:
        if destination.exists():
            destination.rename(displaced)
            current_displaced = True

        backup_path.rename(destination)
        backup_restored = True

    except OSError as exc:
        rollback_errors: list[str] = []

        if backup_restored and destination.exists():
            try:
                destination.rename(backup_path)
            except OSError as rollback_exc:
                rollback_errors.append(
                    f"Could not return backup: {rollback_exc}"
                )

        if current_displaced and displaced.exists():
            try:
                displaced.rename(destination)
            except OSError as rollback_exc:
                rollback_errors.append(
                    f"Could not restore current deployment: {rollback_exc}"
                )

        detail = f"Deployment restoration failed: {exc}"

        if rollback_errors:
            detail += " Rollback failures: " + "; ".join(rollback_errors)

        raise DeploymentError(detail) from exc

    if current_displaced:
        _remove_path(displaced)

    return destination


def discard_backup(
    destination: Path,
    *,
    backup: Path | None = None,
) -> None:
    """
    Explicitly remove a deployment backup.

    Input:
        destination: Associated live deployment directory.
        backup: Optional backup directory.

    Output:
        None.

    Failures:
        Raises DeploymentError for invalid paths or removal failures.

    Side effects:
        Permanently deletes the selected backup.
    """
    destination = _resolve_path(
        destination,
        label="Deployment destination",
    )
    backup_path = _backup_path(destination, backup)

    _validate_managed_target(destination, backup_path)

    if not backup_path.exists():
        return

    _validate_directory(
        backup_path,
        label="Deployment backup",
        require_shell=True,
    )

    _remove_path(backup_path)
