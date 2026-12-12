

from __future__ import annotations

from pathlib import Path


def read_upstream_text(workspace: Path, relative_path: str) -> str:
    """
    Read a required upstream text file.

    Args:
        workspace: Selected Caelestia checkout.
        relative_path: Workspace-relative file path.

    Returns:
        UTF-8 decoded file contents.

    Raises:
        RuntimeError: If the required file is missing.
        OSError: If the file cannot be read.

    Side effects:
        Reads one file from the selected workspace.
    """
    source_path = workspace / relative_path

    if not source_path.is_file():
        raise RuntimeError(
            f"Missing upstream file: {relative_path}"
        )

    return source_path.read_text(encoding="utf-8")


def require_unique(
    source_text: str,
    fragment: str,
    description: str,
) -> None:
    """
    Require an exact fragment to occur once.

    Args:
        source_text: Upstream file contents.
        fragment: Exact text to locate.
        description: Human-readable description for errors.

    Returns:
        None.

    Raises:
        RuntimeError: If the fragment occurs zero or multiple times.

    Side effects:
        None.
    """
    occurrences = source_text.count(fragment)

    if occurrences != 1:
        raise RuntimeError(
            f"{description}: expected exactly one occurrence, "
            f"found {occurrences}"
        )


def validate_replacement(
    source_text: str,
    before: str,
    after: str,
    description: str,
) -> None:
    """
    Validate an exact replacement before IntegrationContext stages it.

    Args:
        source_text: Original upstream file contents.
        before: Exact original fragment.
        after: Intended replacement fragment.
        description: Human-readable replacement description.

    Returns:
        None.

    Raises:
        RuntimeError: If the replacement is invalid or ambiguous.

    Side effects:
        None.
    """
    if not after:
        raise RuntimeError(f"{description}: replacement cannot be empty")

    if before == after:
        raise RuntimeError(f"{description}: replacement is unchanged")

    require_unique(
        source_text,
        before,
        f"{description} original fragment",
    )

    updated_text = source_text.replace(before, after, 1)

    require_unique(
        updated_text,
        after,
        f"{description} resulting fragment",
    )
