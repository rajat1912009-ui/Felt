from __future__ import annotations

import re
import shutil
import tarfile
import tempfile
import tomllib
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

PROJECT_ROOT = Path(__file__).resolve().parents[2]
ARCHIVE_SUFFIXES = (".tar.gz", ".tar.xz", ".tgz", ".zip")


@dataclass(frozen=True)
class SourceConfig:
    """
    Single source-of-truth for all Uriel source, upstream, and test paths.
    """

    upstream_url: str = "https://github.com/caelestia-dots/shell.git"

    local_features_dir: Path = PROJECT_ROOT / "features"
    remote_features_url: str | None = None
    remote_features_branch: str = "main"

    tests_root: Path = PROJECT_ROOT / "tests"
    shared_upstream_dir: Path = PROJECT_ROOT / "tests" / "upstream" / "caelestia"
    shared_upstream_manifest: Path = PROJECT_ROOT / "tests" / "state" / "upstream.json"
    workspaces_root: Path = PROJECT_ROOT / "tests" / "workspaces"
    default_workspace_name: str = "default"


DEFAULT_SOURCES = SourceConfig()


def workspace_paths(
    name: str = DEFAULT_SOURCES.default_workspace_name,
    *,
    config: SourceConfig = DEFAULT_SOURCES,
    upstream_dir: Path | None = None,
) -> dict[str, Path]:
    if not name or "/" in name or "\\" in name or name in {".", ".."}:
        raise ValueError(f"Invalid workspace name: {name!r}")

    ws_root = (config.workspaces_root / name).expanduser().resolve()
    upstream = (
        upstream_dir.expanduser().resolve()
        if upstream_dir is not None
        else config.shared_upstream_dir.expanduser().resolve()
    )
    state = ws_root / "state"

    return {
        "name": Path(name),
        "root": ws_root,
        "upstream": upstream,
        "upstream_manifest": config.shared_upstream_manifest.expanduser().resolve(),
        "workspace": ws_root / "caelestia",
        "state": state,
        "plugins_state": state / "plugins.json",
    }


def is_plugin_archive(target: str | Path) -> bool:
    name = str(target).lower()
    return any(name.endswith(suffix) for suffix in ARCHIVE_SUFFIXES)


def _strip_archive_suffix(filename: str) -> str:
    lower = filename.lower()
    for suffix in ARCHIVE_SUFFIXES:
        if lower.endswith(suffix):
            return filename[: -len(suffix)]
    return Path(filename).stem


def _validate_archive_member(member_name: str) -> None:
    if not member_name or member_name.startswith("/") or "\\" in member_name:
        raise ValueError(f"Unsafe archive member path: {member_name!r}")
    parts = PurePosixPath(member_name).parts
    if ".." in parts:
        raise ValueError(f"Archive member escapes target directory: {member_name!r}")


def _safe_extract(archive: Path, dest: Path) -> None:
    lower = archive.name.lower()
    if lower.endswith(".zip"):
        with zipfile.ZipFile(archive, "r") as zf:
            for info in zf.infolist():
                _validate_archive_member(info.filename)
            zf.extractall(dest)
    elif lower.endswith((".tar.gz", ".tgz", ".tar.xz")):
        with tarfile.open(archive, "r:*") as tf:
            for member in tf.getmembers():
                _validate_archive_member(member.name)
                if member.issym() or member.islnk():
                    raise ValueError(f"Symlinks are not allowed in plugin archives: {member.name!r}")
            tf.extractall(dest)
    else:
        raise ValueError(f"Unsupported archive format: {archive.name}")


def extract_plugin_archive(
    archive_path: str | Path,
    config: SourceConfig = DEFAULT_SOURCES,
) -> str:
    """
    Safely extract a .zip or .tar.gz/.tgz/.tar.xz plugin archive into
    `config.local_features_dir/<feature_id>/` and return `<feature_id>`.
    """
    archive = Path(archive_path).expanduser().resolve()
    if not archive.is_file():
        raise FileNotFoundError(f"Plugin archive not found: {archive}")

    with tempfile.TemporaryDirectory(prefix="uriel-extract-") as td:
        staging = Path(td)
        _safe_extract(archive, staging)

        # Unwrap single top-level directory if the archive was zipped as a folder
        entries = [p for p in staging.iterdir() if p.name != "__MACOSX"]
        content_root = entries[0] if len(entries) == 1 and entries[0].is_dir() else staging

        # Determine feature_id from plugin.toml if available, else archive filename
        feature_id = ""
        manifest_path = content_root / "plugin.toml"
        if manifest_path.is_file():
            with manifest_path.open("rb") as fh:
                meta = tomllib.load(fh).get("plugin", {})
            feature_id = str(meta.get("id", "")).strip()

        if not feature_id:
            raw_name = _strip_archive_suffix(archive.name).lower()
            feature_id = re.sub(r"[^a-z0-9_-]+", "-", raw_name).strip("-_")

        if not feature_id:
            raise ValueError(f"Could not determine a valid plugin ID from {archive.name}")

        dest = config.local_features_dir / feature_id
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists():
            shutil.rmtree(dest)

        shutil.copytree(content_root, dest)
        return feature_id


def resolve_feature_dir(
    feature_id: str,
    config: SourceConfig = DEFAULT_SOURCES,
) -> Path:
    feature_dir = config.local_features_dir / feature_id
    if feature_dir.is_dir():
        return feature_dir

    if config.remote_features_url:
        raise NotImplementedError(
            f"Remote payload fetching from {config.remote_features_url} "
            "is not enabled yet."
        )

    raise FileNotFoundError(f"Feature directory not found: {feature_dir}")


def discover_local_features(
    config: SourceConfig = DEFAULT_SOURCES,
) -> list[str]:
    root = config.local_features_dir
    if not root.is_dir():
        return []

    found: list[str] = []
    for entry in sorted(root.iterdir()):
        if not entry.is_dir() or entry.name.startswith((".", "_")):
            continue
        if (entry / "plugin.toml").is_file() or (entry / "feature.py").is_file():
            found.append(entry.name)
    return found
