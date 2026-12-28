

from __future__ import annotations

import os
import tomllib

from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse


# ---------------------------------------------------------------------------
# Defaults
# ---------------------------------------------------------------------------

HOME = Path.home()

DEFAULT_CONFIG_PATH = HOME / ".config" / "uriel" / "config.toml"

DEFAULT_CONFIG_TEXT = """\
# Uriel configuration
# Paths are fixed user-local paths. Environment-based XDG relocation is not used.

[sources.shell]
url = "https://github.com/caelestia-dots/shell.git"
branch = "main"

[sources.dotfiles]
url = "https://github.com/caelestia-dots/caelestia.git"
branch = "main"

[sources.cli]
url = "https://github.com/caelestia-dots/cli.git"
branch = "main"

[sources.features]
url = ""
branch = "main"

[paths]
upstream = "~/.local/share/uriel/upstream"
workspaces = "~/.local/share/uriel/workspaces"
features = "~/.local/share/uriel/features"
builds = "~/.cache/uriel/builds"
targets = "~/.local/state/uriel/targets"

[workspace]
default = "default"

[runtime]
shell_config = "~/.config/quickshell/caelestia"
"""


# ---------------------------------------------------------------------------
# Configuration Models
# ---------------------------------------------------------------------------

@dataclass(frozen=True, slots=True)
class RepositorySource:
    """A Git repository and the branch Uriel should use."""

    url: str
    branch: str


@dataclass(frozen=True, slots=True)
class StorageConfig:
    """User-local storage locations configured by Uriel."""

    upstream: str
    workspaces: str
    features: str
    builds: str
    targets: str


@dataclass(frozen=True, slots=True)
class WorkspaceConfig:
    """Default workspace selection."""

    default: str


@dataclass(frozen=True, slots=True)
class RuntimeConfig:
    """Locations used when deploying the Caelestia runtime."""

    shell_config: str


@dataclass(frozen=True, slots=True)
class UrielConfig:
    """Complete validated Uriel configuration."""

    shell_source: RepositorySource
    dotfiles_source: RepositorySource
    cli_source: RepositorySource
    features_source: RepositorySource
    paths: StorageConfig
    workspace: WorkspaceConfig
    runtime: RuntimeConfig


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------

class ConfigError(RuntimeError):
    """Configuration creation, loading, or validation failed."""


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

def _require_table(
    parent: dict[str, Any],
    key: str,
    *,
    location: str,
) -> dict[str, Any]:
    """
    Retrieve a required TOML table.

    Input:
        parent: Parsed TOML dictionary.
        key: Required table name.
        location: Human-readable configuration location.

    Output:
        The requested dictionary.

    Failures:
        Raises ConfigError if the table is missing or has the wrong type.

    Side effects:
        None.
    """
    value = parent.get(key)

    if not isinstance(value, dict):
        raise ConfigError(f"Expected a TOML table at [{location}.{key}].")

    return value


def _validate_keys(
    table: dict[str, Any],
    allowed: set[str],
    *,
    location: str,
) -> None:
    """
    Reject unknown keys to catch configuration spelling mistakes.

    Input:
        table: Parsed TOML table.
        allowed: Accepted key names.
        location: Human-readable table location.

    Output:
        None.

    Failures:
        Raises ConfigError when an unknown key is present.

    Side effects:
        None.
    """
    unknown = sorted(set(table) - allowed)

    if unknown:
        names = ", ".join(unknown)
        raise ConfigError(f"Unknown key(s) in [{location}]: {names}")


def _require_string(
    table: dict[str, Any],
    key: str,
    *,
    location: str,
    allow_empty: bool = False,
) -> str:
    """
    Read and validate a string configuration value.

    Input:
        table: Parsed TOML table.
        key: Required field name.
        location: Human-readable table location.
        allow_empty: Whether an empty string is accepted.

    Output:
        A validated string.

    Failures:
        Raises ConfigError for missing, incorrectly typed, or invalid values.

    Side effects:
        None.
    """
    value = table.get(key)

    if not isinstance(value, str):
        raise ConfigError(f"Expected '{location}.{key}' to be a string.")

    value = value.strip()

    if not value and not allow_empty:
        raise ConfigError(f"'{location}.{key}' cannot be empty.")

    return value


def _parse_repository(
    table: dict[str, Any],
    *,
    location: str,
    allow_empty_url: bool = False,
) -> RepositorySource:
    """
    Validate a repository URL and branch.

    Input:
        table: Parsed repository table.
        location: Human-readable table location.
        allow_empty_url: Allows an unconfigured optional repository.

    Output:
        RepositorySource containing the validated URL and branch.

    Failures:
        Raises ConfigError for invalid URLs or missing branches.

    Side effects:
        None.
    """
    _validate_keys(table, {"url", "branch"}, location=location)

    url = _require_string(
        table,
        "url",
        location=location,
        allow_empty=allow_empty_url,
    )
    branch = _require_string(table, "branch", location=location)

    if url:
        parsed = urlparse(url)

        if parsed.scheme not in {"https", "ssh"} or not parsed.hostname:
            raise ConfigError(
                f"Invalid repository URL in [{location}]: {url!r}. "
                "Expected an HTTPS or SSH Git URL."
            )

    return RepositorySource(url=url, branch=branch)


def _validate_path_string(value: str, *, location: str) -> str:
    """
    Validate a configured filesystem path.

    Input:
        value: User-configured path string.
        location: Human-readable configuration location.

    Output:
        The original path string, normalized only for surrounding whitespace.

    Failures:
        Raises ConfigError if the expanded path is not absolute.

    Side effects:
        None.
    """
    expanded = Path(value).expanduser()

    if not expanded.is_absolute():
        raise ConfigError(
            f"'{location}' must be an absolute path or begin with '~': {value!r}"
        )

    return value


def _parse_paths(table: dict[str, Any]) -> StorageConfig:
    """
    Validate all Uriel-managed storage paths.

    Input:
        Parsed TOML [paths] table.

    Output:
        StorageConfig containing the configured path strings.

    Failures:
        Raises ConfigError for missing, unknown, or relative paths.

    Side effects:
        None.
    """
    allowed = {"upstream", "workspaces", "features", "builds", "targets"}
    _validate_keys(table, allowed, location="paths")

    values = {
        key: _validate_path_string(
            _require_string(table, key, location="paths"),
            location=f"paths.{key}",
        )
        for key in sorted(allowed)
    }

    resolved = {
        key: Path(value).expanduser().resolve(strict=False)
        for key, value in values.items()
    }

    for first_name, first_path in resolved.items():
        for second_name, second_path in resolved.items():
            if first_name >= second_name:
                continue

            if (
                first_path == second_path
                or first_path in second_path.parents
                or second_path in first_path.parents
            ):
                raise ConfigError(
                    "Storage paths must not overlap: "
                    f"paths.{first_name}={first_path} and "
                    f"paths.{second_name}={second_path}"
                )

    return StorageConfig(**values)


def _parse_workspace(table: dict[str, Any]) -> WorkspaceConfig:
    """
    Validate the default workspace name.

    Input:
        Parsed TOML [workspace] table.

    Output:
        WorkspaceConfig containing a safe workspace name.

    Failures:
        Raises ConfigError for empty names or path-like names.

    Side effects:
        None.
    """
    _validate_keys(table, {"default"}, location="workspace")

    name = _require_string(table, "default", location="workspace")

    if name in {".", ".."} or "/" in name or "\\" in name:
        raise ConfigError(
            "'workspace.default' must be a workspace name, not a path."
        )

    return WorkspaceConfig(default=name)


def _parse_runtime(table: dict[str, Any]) -> RuntimeConfig:
    """
    Validate runtime deployment paths.

    Input:
        Parsed TOML [runtime] table.

    Output:
        RuntimeConfig containing the Caelestia configuration destination.

    Failures:
        Raises ConfigError for missing or relative paths.

    Side effects:
        None.
    """
    _validate_keys(table, {"shell_config"}, location="runtime")

    shell_config = _validate_path_string(
        _require_string(table, "shell_config", location="runtime"),
        location="runtime.shell_config",
    )

    return RuntimeConfig(shell_config=shell_config)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def ensure_config_file(
    config_path: Path = DEFAULT_CONFIG_PATH,
) -> Path:
    """
    Create the default configuration if it does not already exist.

    Input:
        config_path: Destination path. Defaults to ~/.config/uriel/config.toml.

    Output:
        The resolved configuration file path.

    Failures:
        Raises ConfigError if creation fails.

    Side effects:
        Creates parent directories and a new configuration file.
        Never overwrites an existing configuration.
    """
    target = config_path.expanduser().resolve(strict=False)

    try:
        target.parent.mkdir(parents=True, exist_ok=True)

        descriptor = os.open(
            target,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL,
            0o600,
        )

    except FileExistsError:
        if not target.is_file():
            raise ConfigError(
                f"Configuration path exists but is not a file: {target}"
            )

        return target

    except OSError as exc:
        raise ConfigError(
            f"Could not create configuration file at {target}: {exc}"
        ) from exc

    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as config_file:
            config_file.write(DEFAULT_CONFIG_TEXT)
            config_file.flush()
            os.fsync(config_file.fileno())

    except OSError as exc:
        try:
            target.unlink(missing_ok=True)
        except OSError:
            pass

        raise ConfigError(
            f"Could not write configuration file at {target}: {exc}"
        ) from exc

    return target


def load_config(
    config_path: Path = DEFAULT_CONFIG_PATH,
) -> UrielConfig:
    """
    Load and validate Uriel's TOML configuration.

    Input:
        config_path: Configuration file path.

    Output:
        A fully validated immutable UrielConfig.

    Failures:
        Raises ConfigError for missing files, invalid TOML, unknown keys,
        invalid repository settings, or invalid paths.

    Side effects:
        Reads the configuration file. Does not create or modify files.
    """
    source = config_path.expanduser().resolve(strict=False)

    try:
        with source.open("rb") as config_file:
            raw = tomllib.load(config_file)

    except FileNotFoundError as exc:
        raise ConfigError(
            f"Configuration file not found: {source}. "
            "Create it with ensure_config_file() first."
        ) from exc

    except PermissionError as exc:
        raise ConfigError(
            f"Permission denied reading configuration file: {source}"
        ) from exc

    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(
            f"Invalid TOML in configuration file {source}: {exc}"
        ) from exc

    except OSError as exc:
        raise ConfigError(
            f"Could not read configuration file {source}: {exc}"
        ) from exc

    _validate_keys(
        raw,
        {"sources", "paths", "workspace", "runtime"},
        location="root",
    )

    sources = _require_table(raw, "sources", location="root")
    _validate_keys(
        sources,
        {"shell", "dotfiles", "cli", "features"},
        location="sources",
    )

    shell_source = _parse_repository(
        _require_table(sources, "shell", location="sources"),
        location="sources.shell",
    )
    dotfiles_source = _parse_repository(
        _require_table(sources, "dotfiles", location="sources"),
        location="sources.dotfiles",
    )
    cli_source = _parse_repository(
        _require_table(sources, "cli", location="sources"),
        location="sources.cli",
    )
    features_source = _parse_repository(
        _require_table(sources, "features", location="sources"),
        location="sources.features",
        allow_empty_url=True,
    )

    paths = _parse_paths(
        _require_table(raw, "paths", location="root")
    )
    workspace = _parse_workspace(
        _require_table(raw, "workspace", location="root")
    )
    runtime = _parse_runtime(
        _require_table(raw, "runtime", location="root")
    )

    return UrielConfig(
        shell_source=shell_source,
        dotfiles_source=dotfiles_source,
        cli_source=cli_source,
        features_source=features_source,
        paths=paths,
        workspace=workspace,
        runtime=runtime,
    )
