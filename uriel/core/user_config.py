

from __future__ import annotations

import os

from dataclasses import dataclass
from pathlib import Path


MANAGED_FILES = (
    "hypr-binds.lua",
    "hypr-user.lua",
    "hypr-vars.lua",
)


class UserConfigError(RuntimeError):
    """Uriel user-configuration linking or removal failed."""


@dataclass(frozen=True, slots=True)
class UserConfigEntry:
    """Status of one Uriel-managed configuration file."""

    name: str
    source: Path
    destination: Path
    status: str


@dataclass(frozen=True, slots=True)
class UserConfigReport:
    """Result of inspecting or changing user configuration links."""

    source_root: Path
    destination_root: Path
    entries: tuple[UserConfigEntry, ...]

    @property
    def linked(self) -> tuple[UserConfigEntry, ...]:
        return tuple(
            entry for entry in self.entries
            if entry.status == "linked"
        )

    @property
    def missing(self) -> tuple[UserConfigEntry, ...]:
        return tuple(
            entry for entry in self.entries
            if entry.status == "missing"
        )

    @property
    def conflicts(self) -> tuple[UserConfigEntry, ...]:
        return tuple(
            entry for entry in self.entries
            if entry.status == "conflict"
        )


def _resolve_roots(
    source_root: Path,
    destination_root: Path,
) -> tuple[Path, Path]:
    """
    Resolve and validate the source and destination directories.

    Inputs:
        source_root: Directory containing the three managed Lua files.
        destination_root: Live Caelestia configuration directory.

    Output:
        Canonical absolute source and destination paths.

    Failures:
        Raises UserConfigError for invalid directories or symlink roots.

    Side effects:
        Reads filesystem metadata only.
    """
    source_candidate = Path(source_root).expanduser()
    destination_candidate = Path(destination_root).expanduser()

    if source_candidate.is_symlink():
        raise UserConfigError(
            f"User configuration source cannot be a symlink: "
            f"{source_candidate}"
        )

    if destination_candidate.is_symlink():
        raise UserConfigError(
            f"Caelestia configuration directory cannot be a symlink: "
            f"{destination_candidate}"
        )

    try:
        source = source_candidate.resolve(strict=True)
        destination = destination_candidate.resolve(strict=False)
    except (OSError, RuntimeError) as exc:
        raise UserConfigError(
            f"Could not resolve user configuration paths: {exc}"
        ) from exc

    if not source.is_dir():
        raise UserConfigError(
            f"User configuration source is not a directory: {source}"
        )

    if destination.exists() and not destination.is_dir():
        raise UserConfigError(
            f"Caelestia configuration destination is not a directory: "
            f"{destination}"
        )

    if source == destination:
        raise UserConfigError(
            "User configuration source and destination cannot be identical."
        )

    return source, destination


def _inspect_entry(
    name: str,
    source_root: Path,
    destination_root: Path,
) -> UserConfigEntry:
    """
    Determine whether a managed configuration link is valid.

    Inputs:
        name: Managed Lua filename.
        source_root: Canonical source directory.
        destination_root: Canonical destination directory.

    Output:
        Entry with status 'linked', 'missing', or 'conflict'.

    Failures:
        Raises UserConfigError when filesystem inspection fails.

    Side effects:
        Reads filesystem metadata and symlink targets.
    """
    source = source_root / name
    destination = destination_root / name

    if not source.is_file() or source.is_symlink():
        raise UserConfigError(
            f"Managed source must be a regular file: {source}"
        )

    if not destination.exists() and not destination.is_symlink():
        status = "missing"

    elif not destination.is_symlink():
        status = "conflict"

    else:
        try:
            link_target = Path(os.readlink(destination))

            if not link_target.is_absolute():
                link_target = destination.parent / link_target

            resolved_target = link_target.resolve(strict=False)

        except (OSError, RuntimeError) as exc:
            raise UserConfigError(
                f"Could not inspect configuration link {destination}: {exc}"
            ) from exc

        status = (
            "linked"
            if resolved_target == source
            else "conflict"
        )

    return UserConfigEntry(
        name=name,
        source=source,
        destination=destination,
        status=status,
    )


def inspect_user_config(
    source_root: Path,
    destination_root: Path,
) -> UserConfigReport:
    """
    Inspect all three managed configuration links.

    Inputs:
        source_root: Directory containing Uriel's Lua configuration files.
        destination_root: Live Caelestia configuration directory.

    Output:
        UserConfigReport containing the status of each managed file.

    Failures:
        Raises UserConfigError for invalid paths or unreadable sources.

    Side effects:
        Reads filesystem metadata. Does not create or modify files.
    """
    source, destination = _resolve_roots(
        source_root,
        destination_root,
    )

    entries = tuple(
        _inspect_entry(name, source, destination)
        for name in MANAGED_FILES
    )

    return UserConfigReport(
        source_root=source,
        destination_root=destination,
        entries=entries,
    )


def link_user_config(
    source_root: Path,
    destination_root: Path,
) -> UserConfigReport:
    """
    Create symlinks for Uriel's three managed configuration files.

    Inputs:
        source_root: Directory containing the Lua configuration files.
        destination_root: Live Caelestia configuration directory.

    Output:
        UserConfigReport after linking.

    Failures:
        Raises UserConfigError if a source is missing, a destination
        conflicts, or symlink creation fails.

    Side effects:
        Creates the destination directory if necessary and creates
        missing symlinks. Existing files are never overwritten.
        Newly created links are rolled back if an operation fails.
    """
    source, destination = _resolve_roots(
        source_root,
        destination_root,
    )

    report = inspect_user_config(source, destination)

    if report.conflicts:
        conflicting_names = ", ".join(
            entry.name for entry in report.conflicts
        )

        raise UserConfigError(
            f"Existing configuration conflicts detected: "
            f"{conflicting_names}. No links were created."
        )

    if not report.missing:
        return report

    try:
        destination.mkdir(parents=True, exist_ok=True)

        created_links: list[Path] = []

        try:
            for entry in report.missing:
                # os.symlink fails rather than replacing a path created
                # concurrently by another process.
                os.symlink(
                    str(entry.source),
                    entry.destination,
                )

                created_links.append(entry.destination)

        except OSError:
            for created_link in reversed(created_links):
                try:
                    if created_link.is_symlink():
                        created_link.unlink()
                except OSError:
                    pass

            raise

    except OSError as exc:
        raise UserConfigError(
            f"Could not create Caelestia configuration links: {exc}"
        ) from exc

    return inspect_user_config(source, destination)


def remove_user_config(
    source_root: Path,
    destination_root: Path,
) -> UserConfigReport:
    """
    Remove only symlinks pointing to Uriel's managed source files.

    Inputs:
        source_root: Directory containing the managed Lua files.
        destination_root: Live Caelestia configuration directory.

    Output:
        UserConfigReport after removal. Removed entries have status
        'missing'.

    Failures:
        Raises UserConfigError if path inspection or unlinking fails.

    Side effects:
        Unlinks matching symlinks only. Regular files and unrelated
        symlinks are preserved.
    """
    source, destination = _resolve_roots(
        source_root,
        destination_root,
    )

    if not destination.exists():
        return inspect_user_config(source, destination)

    report = inspect_user_config(source, destination)

    for entry in report.linked:
        try:
            entry.destination.unlink()
        except OSError as exc:
            raise UserConfigError(
                f"Could not remove managed link {entry.destination}: {exc}"
            ) from exc

    return inspect_user_config(source, destination)
