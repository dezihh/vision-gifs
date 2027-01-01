"""Tests for filesystem helpers."""

from __future__ import annotations

import logging
from pathlib import Path

import pytest

from custom_components.vision_gifs.filesystem import (
    resolve_path,
    resolve_within,
    unlink_quiet,
)


def test_resolve_within_checks_root_and_direct_child(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    child = root / "a.gif"
    child.write_bytes(b"GIF")
    nested = root / "sub"
    nested.mkdir()
    deep = nested / "b.gif"
    deep.write_bytes(b"GIF")
    outside = tmp_path / "outside.gif"
    outside.write_bytes(b"OUTSIDE")

    assert resolve_within(child, root) == child.resolve()
    assert resolve_within(deep, root) == deep.resolve()
    assert resolve_within(child, root, direct_child=True) == child.resolve()
    assert resolve_within(deep, root, direct_child=True) is None
    assert resolve_within(outside, root) is None
    assert resolve_within(outside, root, direct_child=True) is None


def test_resolve_helpers_return_none_on_resolve_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "root"
    root.mkdir()
    child = root / "a.gif"
    child.write_bytes(b"GIF")
    real_resolve = Path.resolve

    def failing_resolve(self: Path, *args, **kwargs):
        if self.name == "a.gif":
            raise RuntimeError("broken link")
        return real_resolve(self, *args, **kwargs)

    monkeypatch.setattr(Path, "resolve", failing_resolve)

    assert resolve_path(child) is None
    assert resolve_within(child, root) is None


def test_unlink_quiet_removes_existing_and_missing(tmp_path: Path) -> None:
    existing = tmp_path / "a.gif"
    existing.write_bytes(b"GIF")

    unlink_quiet(existing)
    unlink_quiet(tmp_path / "missing.gif")

    assert not existing.exists()


def test_unlink_quiet_logs_debug_failure_only_with_logger(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    blocked = tmp_path / "blocked.gif"
    blocked.write_bytes(b"GIF")

    def failing_unlink(self: Path, *args, **kwargs):
        raise OSError("denied")

    monkeypatch.setattr(Path, "unlink", failing_unlink)

    unlink_quiet(blocked)
    with caplog.at_level(logging.DEBUG, logger="tests.filesystem"):
        unlink_quiet(
            blocked,
            logger=logging.getLogger("tests.filesystem"),
            message="Could not remove blocked file %s",
        )

    assert blocked.exists()
    assert "Could not remove blocked file" in caplog.text
    assert "blocked.gif" in caplog.text
