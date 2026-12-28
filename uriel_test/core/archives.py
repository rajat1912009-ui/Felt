

from __future__ import annotations

import re
import shutil
import tarfile
import tempfile
import tomllib
import zipfile

from pathlib import Path, PurePosixPath, PureWindowsPath


ARCHIVE_SUFFIXES = (".tar.gz", ".tar.xz", ".tgz", ".zip")
FEATURE_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")

MAX_ARCHIVE_MEMBERS = 10_000
MAX_EXPANDED_SIZE = 512 * 1024 * 1024


class ArchiveError(ValueError):
    """A feature archive is invalid or cannot be imported safely."""


def is_feature_archive(target: str | Path) -> bool:
    """
    Check whether a path has a supported feature archive suffix.

    Input:
        target: Candidate archive path.

    Output:
        True when the filename has a supported suffix.

    Side effects:
        None.
    """
    filename = str(target).lower()
    return filename.endswith(ARCHIVE_SUFFIXES)


def _validate_feature_id(feature_id: str) -> str:
    """
    Validate a feature identifier.

    Input:
        feature_id: Identifier read from archive metadata or filename.

    Output:
        The validated identifier.

    Failure:
        Raises ArchiveError for invalid identifiers.

    Side effects:
        None.
    """
    if not isinstance(feature_id, str):
        raise ArchiveError("Feature ID must be a string.")

    if not FEATURE_ID_PATTERN.fullmatch(feature_id):
        raise ArchiveError(f"Invalid feature ID: {feature_id!r}")

    return feature_id


def _archive_parts(member_name: str) -> tuple[str, ...]:
    """
    Validate and normalize an archive member path.

    Input:
        member_name: POSIX-style path stored inside an archive.

    Output:
        Safe path components relative to the extraction directory.

    Failure:
        Raises ArchiveError for absolute paths, traversal, Windows paths,
        empty components, or invalid path characters.

    Side effects:
        None.
    """
    if (
        not member_name
        or "\x00" in member_name
        or "\\" in member_name
        or member_name.startswith("/")
        or PureWindowsPath(member_name).drive
    ):
        raise ArchiveError(
            f"Unsafe archive member path: {member_name!r}"
        )

    normalized = member_name.rstrip("/")
    parts = tuple(normalized.split("/"))

    if not parts or any(part in {"", ".", ".."} for part in parts):
        raise ArchiveError(
            f"Unsafe archive member path: {member_name!r}"
        )

    return parts


def _validate_member_graph(
    members: list[tuple[tuple[str, ...], bool]],
) -> None:
    """
    Reject duplicate paths and file/directory path collisions.

    Input:
        members: Pairs of (path components, is_directory).

    Failure:
        Raises ArchiveError for duplicate entries or a file used as a
        parent directory.

    Side effects:
        None.
    """
    explicit: dict[tuple[str, ...], bool] = {}

    for parts, is_directory in members:
        if parts in explicit:
            raise ArchiveError(
                f"Duplicate archive member: {'/'.join(parts)!r}"
            )

        explicit[parts] = is_directory

    for parts in explicit:
        for index in range(1, len(parts)):
            parent = parts[:index]

            if explicit.get(parent) is False:
                raise ArchiveError(
                    f"Archive file is also used as a directory: "
                    f"{'/'.join(parent)!r}"
                )

        if explicit[parts] is False:
            prefix = parts + ("",)

            if any(
                other[:len(prefix)] == prefix
                for other in explicit
                if other != parts
            ):
                raise ArchiveError(
                    f"Archive file has child entries: {'/'.join(parts)!r}"
                )


def _safe_extract_zip(archive: Path, destination: Path) -> None:
    """
    Extract regular ZIP files and directories.

    Input:
        archive: Existing ZIP archive.
        destination: Existing empty extraction directory.

    Failure:
        Raises ArchiveError for unsafe paths, special files, duplicate
        members, collisions, or excessive expanded size.
        Propagates malformed ZIP and filesystem errors.

    Side effects:
        Writes validated members beneath destination.
    """
    with zipfile.ZipFile(archive, "r") as zip_file:
        archive_members = zip_file.infolist()

        if len(archive_members) > MAX_ARCHIVE_MEMBERS:
            raise ArchiveError("Archive contains too many members.")

        validated: list[tuple[zipfile.ZipInfo, tuple[str, ...], bool]] = []
        graph: list[tuple[tuple[str, ...], bool]] = []
        expanded_size = 0

        for member in archive_members:
            parts = _archive_parts(member.filename)

            if parts[0] == "__MACOSX":
                continue

            is_directory = member.is_dir()
            unix_mode = member.external_attr >> 16
            file_type = unix_mode & 0o170000

            if file_type not in {0, 0o100000, 0o040000}:
                raise ArchiveError(
                    f"Unsupported ZIP member type: {member.filename!r}"
                )

            if file_type == 0o040000 and not is_directory:
                raise ArchiveError(
                    f"Invalid ZIP directory entry: {member.filename!r}"
                )

            if file_type == 0o100000 and is_directory:
                raise ArchiveError(
                    f"Invalid ZIP file entry: {member.filename!r}"
                )

            if not is_directory:
                expanded_size += member.file_size

            if expanded_size > MAX_EXPANDED_SIZE:
                raise ArchiveError("Archive expands beyond the size limit.")

            validated.append((member, parts, is_directory))
            graph.append((parts, is_directory))

        _validate_member_graph(graph)

        for member, parts, is_directory in validated:
            target = destination.joinpath(*parts)

            if is_directory:
                target.mkdir(parents=True, exist_ok=True)
                continue

            target.parent.mkdir(parents=True, exist_ok=True)

            with zip_file.open(member, "r") as source_file:
                with target.open("xb") as target_file:
                    shutil.copyfileobj(source_file, target_file)

            unix_mode = member.external_attr >> 16
            executable = bool(unix_mode & 0o111)
            target.chmod(0o755 if executable else 0o644)


def _safe_extract_tar(archive: Path, destination: Path) -> None:
    """
    Extract regular TAR files and directories.

    Input:
        archive: Existing TAR archive.
        destination: Existing empty extraction directory.

    Failure:
        Raises ArchiveError for unsafe paths, links, special files,
        duplicate members, collisions, or excessive expanded size.
        Propagates malformed TAR and filesystem errors.

    Side effects:
        Writes validated members beneath destination.
    """
    with tarfile.open(archive, "r:*") as tar_file:
        archive_members = tar_file.getmembers()

        if len(archive_members) > MAX_ARCHIVE_MEMBERS:
            raise ArchiveError("Archive contains too many members.")

        validated: list[
            tuple[tarfile.TarInfo, tuple[str, ...], bool]
        ] = []
        graph: list[tuple[tuple[str, ...], bool]] = []
        expanded_size = 0

        for member in archive_members:
            parts = _archive_parts(member.name)

            if parts[0] == "__MACOSX":
                continue

            if not (member.isdir() or member.isfile()):
                raise ArchiveError(
                    f"Unsupported TAR member type: {member.name!r}"
                )

            is_directory = member.isdir()

            if not is_directory:
                if member.size < 0:
                    raise ArchiveError(
                        f"Invalid TAR member size: {member.name!r}"
                    )

                expanded_size += member.size

            if expanded_size > MAX_EXPANDED_SIZE:
                raise ArchiveError("Archive expands beyond the size limit.")

            validated.append((member, parts, is_directory))
            graph.append((parts, is_directory))

        _validate_member_graph(graph)

        for member, parts, is_directory in validated:
            target = destination.joinpath(*parts)

            if is_directory:
                target.mkdir(parents=True, exist_ok=True)
                continue

            target.parent.mkdir(parents=True, exist_ok=True)

            source_file = tar_file.extractfile(member)

            if source_file is None:
                raise ArchiveError(
                    f"Could not read TAR member: {member.name!r}"
                )

            with source_file, target.open("xb") as target_file:
                shutil.copyfileobj(source_file, target_file)

            target.chmod(0o755 if member.mode & 0o111 else 0o644)


def _safe_extract(archive: Path, destination: Path) -> None:
    """
    Dispatch extraction to the supported archive handler.

    Input:
        archive: Supported feature archive.
        destination: Existing empty extraction directory.

    Failure:
        Raises ArchiveError for unsupported formats.

    Side effects:
        Writes extracted files beneath destination.
    """
    filename = archive.name.lower()

    if filename.endswith(".zip"):
        _safe_extract_zip(archive, destination)
        return

    if filename.endswith((".tar.gz", ".tgz", ".tar.xz")):
        _safe_extract_tar(archive, destination)
        return

    raise ArchiveError(f"Unsupported archive format: {archive.name}")


def _archive_content_root(staging: Path) -> Path:
    """
    Find the feature root inside extracted archive contents.

    Input:
        staging: Directory containing extracted archive members.

    Output:
        The sole top-level directory when the archive wraps its contents,
        otherwise staging itself.

    Failure:
        Raises ArchiveError for an empty archive.

    Side effects:
        None.
    """
    entries = list(staging.iterdir())

    if not entries:
        raise ArchiveError("Feature archive is empty.")

    if len(entries) == 1 and entries[0].is_dir():
        return entries[0]

    return staging


def _strip_archive_suffix(filename: str) -> str:
    """
    Remove a supported archive suffix from a filename.

    Input:
        filename: Archive filename.

    Output:
        Filename without its archive suffix.

    Side effects:
        None.
    """
    lower = filename.lower()

    for suffix in ARCHIVE_SUFFIXES:
        if lower.endswith(suffix):
            return filename[:-len(suffix)]

    return Path(filename).stem


def _read_archive_feature_id(
    content_root: Path,
    archive: Path,
) -> str:
    """
    Read the feature ID from plugin.toml or derive it from the filename.

    Input:
        content_root: Extracted feature directory.
        archive: Original archive path.

    Output:
        Validated feature identifier.

    Failure:
        Raises ArchiveError for malformed TOML or invalid metadata.

    Side effects:
        Reads plugin.toml when present.
    """
    manifest_path = content_root / "plugin.toml"
    feature_id = ""

    if manifest_path.is_file():
        try:
            with manifest_path.open("rb") as manifest_file:
                manifest = tomllib.load(manifest_file)
        except (OSError, tomllib.TOMLDecodeError) as exc:
            raise ArchiveError(
                f"Cannot read feature manifest {manifest_path}: {exc}"
            ) from exc

        plugin_metadata = manifest.get("plugin", {})

        if not isinstance(plugin_metadata, dict):
            raise ArchiveError(
                f"Invalid [plugin] table in {manifest_path}"
            )

        configured_id = plugin_metadata.get("id", "")

        if configured_id is not None and not isinstance(
            configured_id, str
        ):
            raise ArchiveError(
                f"Feature ID in {manifest_path} must be a string."
            )

        feature_id = configured_id.strip() if configured_id else ""

    if not feature_id:
        raw_name = _strip_archive_suffix(archive.name).lower()
        feature_id = re.sub(
            r"[^a-z0-9_-]+",
            "-",
            raw_name,
        ).strip("-_")

    return _validate_feature_id(feature_id)


def import_feature_archive(
    archive_path: str | Path,
    feature_root: str | Path,
) -> str:
    """
    Safely import a feature archive into the local feature directory.

    Input:
        archive_path: ZIP or supported TAR archive.
        feature_root: Destination directory containing local features.

    Output:
        Imported feature ID.

    Failure:
        Raises FileNotFoundError for a missing archive.
        Raises ArchiveError for invalid archives or feature IDs.
        Raises FileExistsError if the destination feature already exists.
        Propagates filesystem errors with their original context.

    Side effects:
        Creates feature_root when necessary and atomically moves the
        extracted feature into its final directory. Never overwrites an
        existing feature.
    """
    archive = Path(archive_path).expanduser().resolve(strict=False)

    if not archive.is_file():
        raise FileNotFoundError(f"Feature archive not found: {archive}")

    if not is_feature_archive(archive):
        raise ArchiveError(
            f"Unsupported feature archive: {archive.name}"
        )

    destination_root = (
        Path(feature_root).expanduser().resolve(strict=False)
    )
    destination_root.parent.mkdir(parents=True, exist_ok=True)
    destination_root.mkdir(parents=True, exist_ok=True)

    if not destination_root.is_dir():
        raise ArchiveError(
            f"Feature destination is not a directory: {destination_root}"
        )

    with tempfile.TemporaryDirectory(
        prefix="uriel-archive-",
        dir=destination_root.parent,
    ) as temporary_directory:
        temporary_root = Path(temporary_directory)
        extracted_root = temporary_root / "extracted"
        extracted_root.mkdir()

        try:
            _safe_extract(archive, extracted_root)
            content_root = _archive_content_root(extracted_root)
            feature_id = _read_archive_feature_id(content_root, archive)
        except (zipfile.BadZipFile, tarfile.TarError) as exc:
            raise ArchiveError(
                f"Cannot read feature archive {archive}: {exc}"
            ) from exc

        destination = destination_root / feature_id

        if destination.exists() or destination.is_symlink():
            raise FileExistsError(
                f"Feature already exists: {destination}. "
                "Remove or rename it explicitly before importing."
            )

        content_root.rename(destination)

    return feature_id
