"""Filesystem helpers for the Vision GIFs integration."""

from __future__ import annotations

import logging
from pathlib import Path


def resolve_path(path: Path) -> Path | None:
    """Resolve a path, returning None when resolution fails."""
    try:
        return path.resolve()
    except OSError, RuntimeError:
        return None


def resolve_within(
    path: Path,
    root: Path,
    *,
    direct_child: bool = False,
) -> Path | None:
    """Resolve path and return it only when it stays inside root."""
    resolved_root = resolve_path(root)
    resolved = resolve_path(path)
    if resolved_root is None or resolved is None:
        return None
    if not resolved.is_relative_to(resolved_root):
        return None
    if direct_child and resolved.parent != resolved_root:
        return None
    return resolved


def unlink_quiet(
    path: Path,
    *,
    logger: logging.Logger | None = None,
    message: str = "Could not remove file %s",
) -> None:
    """Remove a file, optionally logging a debug message on failure."""
    try:
        path.unlink(missing_ok=True)
    except OSError:
        if logger is not None:
            logger.debug(message, path)
