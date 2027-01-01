"""Tests for manifest storage and retention cleanup."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import threading
from pathlib import Path

import pytest

from custom_components.vision_gifs import storage as storage_module
from custom_components.vision_gifs.storage import ManifestError, ManifestStore

DAY = 86400


def _entry(clip_id: str, media_dir: Path, **overrides) -> dict:
    entry = {
        "clip_id": clip_id,
        "camera_entity": "camera.front",
        "clip_path": str(media_dir / "clips" / f"{clip_id}.mp4"),
        "gif_path": str(media_dir / "gifs" / f"{clip_id}.gif"),
        "created_at": 1_000_000.0,
        "finished_at": 1_000_000.0,
        "attached": False,
        "keyframe_stem": None,
    }
    entry.update(overrides)
    return entry


async def test_ensure_dirs_and_paths(hass, tmp_path: Path) -> None:
    store = ManifestStore(hass, tmp_path)

    await store.async_ensure_dirs()

    assert store.clips_dir == tmp_path / "clips"
    assert store.gifs_dir == tmp_path / "gifs"
    assert store.manifest_path == tmp_path / "manifest.json"
    assert store.clip_path("abc") == tmp_path / "clips" / "abc.mp4"
    assert store.gif_path("abc") == tmp_path / "gifs" / "abc.gif"
    assert store.clips_dir.is_dir()
    assert store.gifs_dir.is_dir()


async def test_add_update_list_remove_and_reload(hass, tmp_path: Path) -> None:
    store = ManifestStore(hass, tmp_path)
    await store.async_ensure_dirs()
    entry = _entry("abc", tmp_path)

    added = await store.async_add(entry)
    assert added == entry
    assert await store.async_list() == [entry]
    assert await store.async_get("abc") == entry
    assert await store.async_get("missing") is None

    with pytest.raises(ValueError):
        await store.async_add(entry)
    with pytest.raises(ValueError):
        await store.async_add({"camera_entity": "camera.front"})

    updated = await store.async_update("abc", {"keyframe_stem": "front"}, attached=True)
    assert updated["attached"] is True
    assert updated["keyframe_stem"] == "front"
    assert await store.async_get("abc") == updated

    with pytest.raises(KeyError):
        await store.async_update("missing", {})
    with pytest.raises(ValueError):
        await store.async_update("abc", {"clip_id": "other"})

    on_disk = json.loads(store.manifest_path.read_text(encoding="utf-8"))
    assert on_disk["abc"]["attached"] is True
    assert not store.manifest_path.with_name("manifest.json.tmp").exists()

    reloaded = ManifestStore(hass, tmp_path)
    await reloaded.async_load()
    assert await reloaded.async_list() == [updated]
    assert await reloaded.async_remove("abc") is True
    assert await reloaded.async_remove("abc") is False
    assert await reloaded.async_list() == []


async def test_atomic_save_uses_tmp_and_replace(
    hass,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = ManifestStore(hass, tmp_path)
    await store.async_ensure_dirs()
    replacements: list[tuple[Path, Path]] = []
    real_replace = os.replace

    def recording_replace(src, dst):
        source = Path(src)
        replacements.append((source, Path(dst)))
        assert source.exists()
        real_replace(src, dst)

    monkeypatch.setattr(storage_module.os, "replace", recording_replace)

    await store.async_add(_entry("abc", tmp_path))
    await store.async_update("abc", attached=True)

    assert len(replacements) == 2
    assert all(dst == tmp_path / "manifest.json" for _, dst in replacements)
    temp_paths = [src for src, _ in replacements]
    assert all(
        src.parent == tmp_path
        and src.name.startswith("manifest.json.")
        and src.name.endswith(".tmp")
        for src in temp_paths
    )
    assert temp_paths[0] != temp_paths[1]
    assert list(tmp_path.glob("manifest.json.*.tmp")) == []


async def test_save_failure_cleans_tmp_and_rolls_back(
    hass,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = ManifestStore(hass, tmp_path)
    await store.async_ensure_dirs()

    def failing_replace(src, dst):
        raise OSError("replace failed")

    monkeypatch.setattr(storage_module.os, "replace", failing_replace)

    with pytest.raises(OSError):
        await store.async_add(_entry("abc", tmp_path))

    assert list(tmp_path.glob("manifest.json.*.tmp")) == []
    assert not (tmp_path / "manifest.json.tmp").exists()
    assert await store.async_list() == []


async def test_cancelled_save_waits_for_executor_and_rolls_back(
    hass,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = ManifestStore(hass, tmp_path)
    await store.async_ensure_dirs()
    started = threading.Event()
    release = threading.Event()
    finished = threading.Event()
    real_save = store.save_sync

    def blocking_save(entries=None) -> None:
        started.set()
        try:
            release.wait(timeout=5)
            real_save(entries)
        finally:
            finished.set()

    monkeypatch.setattr(store, "save_sync", blocking_save)

    task = asyncio.create_task(store.async_add(_entry("abc", tmp_path)))
    try:
        assert await hass.async_add_executor_job(started.wait, 5)
        task.cancel()
        await asyncio.sleep(0)
        assert not task.done()
        assert store.manifest_lock.locked()
    finally:
        release.set()

    with pytest.raises(asyncio.CancelledError):
        await task
    assert await hass.async_add_executor_job(finished.wait, 5)
    assert not store.manifest_lock.locked()
    assert await store.async_list() == []
    assert store.load_sync() == {}
    assert list(tmp_path.glob("manifest.json.*.tmp")) == []


async def test_cancelled_save_with_failing_executor_raises_cancelled(
    hass,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = ManifestStore(hass, tmp_path)
    await store.async_ensure_dirs()
    started = threading.Event()
    release = threading.Event()

    def blocking_save(entries=None) -> None:
        started.set()
        release.wait(timeout=5)
        raise OSError("save failed")

    monkeypatch.setattr(store, "save_sync", blocking_save)

    task = asyncio.create_task(store.async_add(_entry("abc", tmp_path)))
    try:
        assert await hass.async_add_executor_job(started.wait, 5)
        task.cancel()
        await asyncio.sleep(0)
        assert not task.done()
    finally:
        release.set()

    with pytest.raises(asyncio.CancelledError):
        await task
    assert not store.manifest_lock.locked()
    assert await store.async_list() == []
    assert store.load_sync() == {}


async def test_update_save_failure_rolls_back_in_memory(
    hass,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = ManifestStore(hass, tmp_path)
    await store.async_ensure_dirs()
    original = await store.async_add(_entry("abc", tmp_path))

    def failing_replace(src, dst):
        raise OSError("replace failed")

    monkeypatch.setattr(storage_module.os, "replace", failing_replace)

    with pytest.raises(OSError):
        await store.async_update("abc", attached=True)

    assert await store.async_get("abc") == original


async def test_remove_save_failure_restores_entry(
    hass,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = ManifestStore(hass, tmp_path)
    await store.async_ensure_dirs()
    original = await store.async_add(_entry("abc", tmp_path))

    def failing_replace(src, dst):
        raise OSError("replace failed")

    monkeypatch.setattr(storage_module.os, "replace", failing_replace)

    with pytest.raises(OSError):
        await store.async_remove("abc")

    assert await store.async_get("abc") == original
    assert await store.async_list() == [original]


async def test_cleanup_save_failure_restores_entries(
    hass,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = ManifestStore(hass, tmp_path)
    await store.async_ensure_dirs()
    await store.async_add(_entry("old", tmp_path, finished_at=100.0))

    def failing_replace(src, dst):
        raise OSError("replace failed")

    monkeypatch.setattr(storage_module.os, "replace", failing_replace)

    with pytest.raises(OSError):
        await store.cleanup_expired(7, now_ts=100.0 + 8 * DAY)

    assert {entry["clip_id"] for entry in await store.async_list()} == {"old"}


async def test_cleanup_save_failure_keeps_files_and_entry(
    hass,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = ManifestStore(hass, tmp_path)
    await store.async_ensure_dirs()
    clip = store.clip_path("old")
    gif = store.gif_path("old")
    clip.write_bytes(b"clip")
    gif.write_bytes(b"gif")
    entry = _entry("old", tmp_path, created_at=100.0, finished_at=100.0)
    await store.async_add(entry)

    def failing_save() -> None:
        raise OSError("save failed")

    monkeypatch.setattr(store, "save_sync", failing_save)

    with pytest.raises(OSError, match="save failed"):
        await store.cleanup_expired(7, now_ts=100.0 + 8 * DAY)

    assert clip.exists()
    assert gif.exists()
    assert await store.async_list() == [entry]
    assert store.load_sync() == {"old": entry}


async def test_cleanup_unlink_error_after_save_persists_removal(
    hass,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    media_dir = tmp_path / "media"
    media_dir.mkdir()
    store = ManifestStore(hass, media_dir)
    await store.async_ensure_dirs()
    weird_dir = store.gifs_dir / "dir.gif"
    weird_dir.mkdir()
    await store.async_add(
        _entry(
            "dir-entry",
            media_dir,
            created_at=100.0,
            finished_at=100.0,
            clip_path="",
            gif_path=str(weird_dir),
        )
    )

    with caplog.at_level(logging.WARNING):
        removed = await store.cleanup_expired(7, now_ts=100.0 + 8 * DAY)

    assert removed == 1
    assert weird_dir.is_dir()
    assert await store.async_list() == []
    assert store.load_sync() == {}
    assert "Could not delete" in caplog.text


async def test_cleanup_skips_boolean_finished_at(hass, tmp_path: Path) -> None:
    store = ManifestStore(hass, tmp_path)
    await store.async_ensure_dirs()
    await store.async_add(_entry("bool-ts", tmp_path, finished_at=True))

    removed = await store.cleanup_expired(7, now_ts=100_000_000.0)

    assert removed == 0
    assert {entry["clip_id"] for entry in await store.async_list()} == {"bool-ts"}


async def test_load_skips_malformed_entries(hass, tmp_path: Path) -> None:
    store = ManifestStore(hass, tmp_path)
    await store.async_ensure_dirs()
    valid = _entry("valid", tmp_path)
    (tmp_path / "manifest.json").write_text(
        json.dumps(
            {
                "valid": valid,
                "no-clip-id": {"gif_path": str(tmp_path / "gifs" / "x.gif")},
                "no-gif-path": {"clip_id": "no-gif-path"},
                "empty-gif-path": {"clip_id": "empty", "gif_path": ""},
                "bad-gif-path": {"clip_id": "bad", "gif_path": 5},
            }
        ),
        encoding="utf-8",
    )

    await store.async_load()

    assert await store.async_list() == [valid]


async def test_load_skips_entry_with_mismatched_clip_id(
    hass, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    store = ManifestStore(hass, tmp_path)
    await store.async_ensure_dirs()
    valid = _entry("valid", tmp_path)
    mismatched = _entry("other-id", tmp_path)
    (tmp_path / "manifest.json").write_text(
        json.dumps({"valid": valid, "stored-key": mismatched}),
        encoding="utf-8",
    )

    with caplog.at_level(logging.WARNING):
        await store.async_load()

    assert await store.async_list() == [valid]
    assert "Skipping malformed manifest entry stored-key" in caplog.text


async def test_load_missing_and_corrupt_manifest(hass, tmp_path: Path) -> None:
    store = ManifestStore(hass, tmp_path)
    await store.async_load()
    assert await store.async_list() == []

    (tmp_path / "manifest.json").write_text("{not json", encoding="utf-8")
    with pytest.raises(ManifestError):
        await store.async_load()

    (tmp_path / "manifest.json").write_text("[]", encoding="utf-8")
    with pytest.raises(ManifestError):
        await store.async_load()

    (tmp_path / "manifest.json").write_text('{"abc": 1}', encoding="utf-8")
    with pytest.raises(ManifestError):
        await store.async_load()


async def test_async_save_persists_current_state(hass, tmp_path: Path) -> None:
    store = ManifestStore(hass, tmp_path)
    await store.async_ensure_dirs()
    await store.async_add(_entry("abc", tmp_path))
    await store.async_update("abc", {"attached": True})

    await store.async_save()

    on_disk = json.loads(store.manifest_path.read_text(encoding="utf-8"))
    assert on_disk["abc"]["attached"] is True


async def test_add_normalizes_path_objects(hass, tmp_path: Path) -> None:
    store = ManifestStore(hass, tmp_path)
    await store.async_ensure_dirs()
    entry = _entry(
        "paths",
        tmp_path,
        clip_path=tmp_path / "clips" / "paths.mp4",
        gif_path=tmp_path / "gifs" / "paths.gif",
    )

    added = await store.async_add(entry)

    assert added["clip_path"] == str(tmp_path / "clips" / "paths.mp4")
    assert added["gif_path"] == str(tmp_path / "gifs" / "paths.gif")


async def test_cleanup_expired_removes_only_expired_unattached(
    hass, tmp_path: Path
) -> None:
    store = ManifestStore(hass, tmp_path)
    await store.async_ensure_dirs()
    now = 10_000_000.0
    old = now - 8 * DAY
    recent = now - 1 * DAY

    def add_clip(clip_id: str, finished_at: float, attached: bool = False) -> dict:
        store.clip_path(clip_id).write_bytes(b"clip")
        store.gif_path(clip_id).write_bytes(b"gif")
        return _entry(
            clip_id,
            tmp_path,
            created_at=finished_at,
            finished_at=finished_at,
            attached=attached,
        )

    await store.async_add(add_clip("old", old))
    await store.async_add(add_clip("recent", recent))
    await store.async_add(add_clip("attached", old, attached=True))

    foreign_clip = store.clips_dir / "foreign.mp4"
    foreign_gif = store.gifs_dir / "foreign.gif"
    foreign_clip.write_bytes(b"keep")
    foreign_gif.write_bytes(b"keep")

    removed = await store.cleanup_expired(7, now_ts=now)

    assert removed == 2
    assert not store.clip_path("old").exists()
    assert not store.gif_path("old").exists()
    assert store.clip_path("recent").exists()
    assert store.gif_path("recent").exists()
    assert not store.clip_path("attached").exists()
    assert store.gif_path("attached").exists()
    assert foreign_clip.exists()
    assert foreign_gif.exists()
    attached = await store.async_get("attached")
    assert attached is not None
    assert attached["clip_path"] is None
    assert {entry["clip_id"] for entry in await store.async_list()} == {
        "recent",
        "attached",
    }

    reloaded = ManifestStore(hass, tmp_path)
    await reloaded.async_load()
    entries = {entry["clip_id"]: entry for entry in await reloaded.async_list()}
    assert set(entries) == {"recent", "attached"}
    assert entries["attached"]["clip_path"] is None
    assert entries["recent"]["clip_path"] == str(store.clip_path("recent"))


async def test_cleanup_skips_unfinished_entries(hass, tmp_path: Path) -> None:
    store = ManifestStore(hass, tmp_path)
    await store.async_ensure_dirs()
    clip = store.clip_path("pending")
    clip.write_bytes(b"clip")
    await store.async_add(_entry("pending", tmp_path, finished_at=None))

    removed = await store.cleanup_expired(7, now_ts=100_000_000.0)

    assert removed == 0
    assert clip.exists()
    assert len(await store.async_list()) == 1


async def test_cleanup_ignores_unsafe_and_foreign_paths(
    hass, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    media_dir = tmp_path / "media"
    media_dir.mkdir()
    outside_dir = tmp_path / "outside"
    outside_dir.mkdir()
    outside_file = outside_dir / "outside.mp4"
    outside_file.write_bytes(b"keep")
    store = ManifestStore(hass, media_dir)
    await store.async_ensure_dirs()
    other_file = store.clips_dir / "notes.txt"
    other_file.write_bytes(b"keep")

    traversal_path = media_dir / "clips" / ".." / ".." / "outside" / "outside.mp4"
    await store.async_add(
        _entry(
            "outside",
            media_dir,
            created_at=100.0,
            finished_at=100.0,
            clip_path=str(outside_file),
            gif_path=str(other_file),
        )
    )
    await store.async_add(
        _entry(
            "traversal",
            media_dir,
            created_at=100.0,
            finished_at=100.0,
            clip_path=str(traversal_path),
            gif_path="",
        )
    )

    removed = await store.cleanup_expired(7, now_ts=100.0 + 8 * DAY)

    assert removed == 2
    assert outside_file.exists()
    assert other_file.exists()
    assert await store.async_list() == []


async def test_cleanup_does_not_follow_symlinks_outside_media_dir(
    hass, tmp_path: Path
) -> None:
    media_dir = tmp_path / "media"
    media_dir.mkdir()
    outside_file = tmp_path / "outside.gif"
    outside_file.write_bytes(b"keep")
    link = media_dir / "gifs" / "link.gif"
    store = ManifestStore(hass, media_dir)
    await store.async_ensure_dirs()
    link.symlink_to(outside_file)
    await store.async_add(
        _entry(
            "linked",
            media_dir,
            created_at=100.0,
            finished_at=100.0,
            clip_path="",
            gif_path=str(link),
        )
    )

    removed = await store.cleanup_expired(7, now_ts=100.0 + 8 * DAY)

    assert removed == 1
    assert outside_file.exists()
    assert link.is_symlink()


async def test_cleanup_keeps_entries_at_or_after_cutoff(hass, tmp_path: Path) -> None:
    store = ManifestStore(hass, tmp_path)
    await store.async_ensure_dirs()
    now = 10_000_000.0
    cutoff = now - 7 * DAY
    for clip_id, finished_at in (("edge", cutoff), ("future", cutoff + DAY)):
        store.clip_path(clip_id).write_bytes(b"clip")
        store.gif_path(clip_id).write_bytes(b"gif")
        await store.async_add(
            _entry(
                clip_id,
                tmp_path,
                created_at=finished_at,
                finished_at=finished_at,
            )
        )

    removed = await store.cleanup_expired(7, now_ts=now)

    assert removed == 0
    assert store.clip_path("edge").exists()
    assert store.gif_path("edge").exists()
    assert store.clip_path("future").exists()
    assert store.gif_path("future").exists()
    assert {entry["clip_id"] for entry in await store.async_list()} == {
        "edge",
        "future",
    }


@pytest.mark.parametrize(
    "error",
    [OSError("cannot resolve"), RuntimeError("symlink loop")],
)
async def test_cleanup_skips_paths_that_fail_resolution(
    hass,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    error: Exception,
) -> None:
    media_dir = tmp_path / "media"
    media_dir.mkdir()
    store = ManifestStore(hass, media_dir)
    await store.async_ensure_dirs()
    weird = store.clips_dir / "weird.mp4"
    weird.write_bytes(b"keep")
    await store.async_add(
        _entry(
            "weird",
            media_dir,
            created_at=100.0,
            finished_at=100.0,
            clip_path=str(weird),
            gif_path="",
        )
    )
    real_resolve = Path.resolve

    def failing_resolve(self, *args, **kwargs):
        if self == weird:
            raise error
        return real_resolve(self, *args, **kwargs)

    monkeypatch.setattr(Path, "resolve", failing_resolve)

    removed = await store.cleanup_expired(7, now_ts=100.0 + 8 * DAY)

    assert removed == 1
    assert weird.exists()
    assert await store.async_list() == []


async def test_save_failure_ignores_tmp_cleanup_error(
    hass, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = ManifestStore(hass, tmp_path)
    await store.async_ensure_dirs()
    real_unlink = Path.unlink

    def failing_replace(src, dst):
        raise OSError("replace failed")

    def failing_unlink(self, *args, **kwargs):
        if self.parent == tmp_path and self.name.endswith(".tmp"):
            raise OSError("unlink failed")
        return real_unlink(self, *args, **kwargs)

    monkeypatch.setattr(storage_module.os, "replace", failing_replace)
    monkeypatch.setattr(Path, "unlink", failing_unlink)

    with pytest.raises(OSError, match="replace failed"):
        await store.async_save()

    assert not store.manifest_path.exists()
    assert len(list(tmp_path.glob("manifest.json.*.tmp"))) == 1


async def test_cleanup_skips_relative_manifest_paths(hass, tmp_path: Path) -> None:
    media_dir = tmp_path / "media"
    media_dir.mkdir()
    store = ManifestStore(hass, media_dir)
    await store.async_ensure_dirs()
    await store.async_add(
        _entry(
            "relative",
            media_dir,
            created_at=100.0,
            finished_at=100.0,
            clip_path="clips/relative.mp4",
            gif_path="gifs/relative.gif",
        )
    )

    removed = await store.cleanup_expired(7, now_ts=100.0 + 8 * DAY)

    assert removed == 1
    assert await store.async_list() == []


async def test_custom_clips_dir_paths_and_dirs(hass, tmp_path: Path) -> None:
    media_dir = tmp_path / "media"
    clips_dir = tmp_path / "originals" / "clips"
    store = ManifestStore(hass, media_dir, clips_dir=clips_dir)

    await store.async_ensure_dirs()

    assert store.clips_dir == clips_dir
    assert store.gif_path("abc") == media_dir / "gifs" / "abc.gif"
    assert store.clip_path("abc") == clips_dir / "abc.mp4"
    assert clips_dir.is_dir()
    assert not (media_dir / "clips").exists()


async def test_cleanup_removes_expired_attached_clip_but_keeps_gif(
    hass, tmp_path: Path
) -> None:
    media_dir = tmp_path / "media"
    clips_dir = tmp_path / "clips"
    store = ManifestStore(hass, media_dir, clips_dir=clips_dir)
    await store.async_ensure_dirs()
    old = store.clip_path("old")
    gif = store.gif_path("old")
    old.write_bytes(b"clip")
    gif.write_bytes(b"gif")
    await store.async_add(
        _entry(
            "old",
            media_dir,
            clip_path=str(old),
            gif_path=str(gif),
            created_at=100.0,
            finished_at=100.0,
            attached=True,
        )
    )

    removed = await store.cleanup_expired(7, now_ts=100.0 + 8 * DAY)

    assert removed == 1
    assert not old.exists()
    assert gif.read_bytes() == b"gif"
    entry = await store.async_get("old")
    assert entry is not None
    assert entry["attached"] is True
    assert entry["clip_path"] is None


async def test_cleanup_keeps_attached_clip_at_cutoff_and_foreign_clip_outside_clips_dir(
    hass, tmp_path: Path
) -> None:
    media_dir = tmp_path / "media"
    clips_dir = tmp_path / "clips"
    store = ManifestStore(hass, media_dir, clips_dir=clips_dir)
    await store.async_ensure_dirs()
    now = 10_000_000.0
    cutoff = now - 7 * DAY
    edge = store.clip_path("edge")
    edge.write_bytes(b"clip")
    await store.async_add(
        _entry(
            "edge",
            media_dir,
            clip_path=str(edge),
            created_at=cutoff,
            finished_at=cutoff,
            attached=True,
        )
    )
    foreign = media_dir / "clips" / "foreign.mp4"
    foreign.parent.mkdir(parents=True, exist_ok=True)
    foreign.write_bytes(b"keep")
    await store.async_add(
        _entry(
            "foreign",
            media_dir,
            clip_path=str(foreign),
            created_at=100.0,
            finished_at=100.0,
            attached=True,
        )
    )

    removed = await store.cleanup_expired(7, now_ts=now)

    assert removed == 0
    assert edge.exists()
    assert foreign.read_bytes() == b"keep"
    assert (await store.async_get("foreign"))["clip_path"] == str(foreign)


async def test_cleanup_save_failure_rolls_back_attached_clip_update(
    hass, tmp_path: Path
) -> None:
    store = ManifestStore(hass, tmp_path)
    await store.async_ensure_dirs()
    clip = store.clip_path("old")
    clip.write_bytes(b"clip")
    entry = _entry(
        "old",
        tmp_path,
        created_at=100.0,
        finished_at=100.0,
        attached=True,
    )
    await store.async_add(entry)

    def failing_save() -> None:
        raise OSError("save failed")

    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr(store, "save_sync", failing_save)
    with pytest.raises(OSError, match="save failed"):
        await store.cleanup_expired(7, now_ts=100.0 + 8 * DAY)
    monkeypatch.undo()

    assert clip.exists()
    assert await store.async_get("old") == entry
    assert store.load_sync() == {"old": entry}


async def test_cleanup_rejects_mp4_in_gifs_dir(hass, tmp_path: Path) -> None:
    store = ManifestStore(hass, tmp_path)
    await store.async_ensure_dirs()
    misplaced_mp4 = store.gifs_dir / "misplaced.mp4"
    misplaced_mp4.write_bytes(b"keep")
    normal_gif = store.gif_path("mixed")
    normal_gif.write_bytes(b"gif")
    await store.async_add(
        _entry(
            "mixed",
            tmp_path,
            clip_path=str(misplaced_mp4),
            gif_path=str(normal_gif),
            created_at=100.0,
            finished_at=100.0,
            attached=True,
        )
    )

    removed = await store.cleanup_expired(7, now_ts=100.0 + 8 * DAY)

    assert removed == 0
    assert misplaced_mp4.exists()
    assert normal_gif.exists()


async def test_cleanup_keeps_expired_attached_entry_without_clip(
    hass, tmp_path: Path
) -> None:
    store = ManifestStore(hass, tmp_path)
    await store.async_ensure_dirs()
    gif = store.gif_path("old")
    gif.write_bytes(b"gif")
    await store.async_add(
        _entry(
            "old",
            tmp_path,
            clip_path=None,
            gif_path=str(gif),
            created_at=100.0,
            finished_at=100.0,
            attached=True,
        )
    )

    removed = await store.cleanup_expired(7, now_ts=100.0 + 8 * DAY)

    assert removed == 0
    assert gif.read_bytes() == b"gif"
    entry = await store.async_get("old")
    assert entry is not None
    assert entry["clip_path"] is None


async def test_cleanup_ignores_non_mp4_clip_path_on_attached_entry(
    hass, tmp_path: Path
) -> None:
    store = ManifestStore(hass, tmp_path)
    await store.async_ensure_dirs()
    gif = store.gif_path("old")
    gif.write_bytes(b"gif")
    await store.async_add(
        _entry(
            "old",
            tmp_path,
            clip_path=str(gif),
            gif_path=str(gif),
            created_at=100.0,
            finished_at=100.0,
            attached=True,
        )
    )

    removed = await store.cleanup_expired(7, now_ts=100.0 + 8 * DAY)

    assert removed == 0
    assert gif.read_bytes() == b"gif"
    entry = await store.async_get("old")
    assert entry is not None
    assert entry["clip_path"] == str(gif)


async def test_cleanup_is_idempotent_after_attached_clip_retired(
    hass, tmp_path: Path
) -> None:
    store = ManifestStore(hass, tmp_path)
    await store.async_ensure_dirs()
    clip = store.clip_path("old")
    gif = store.gif_path("old")
    clip.write_bytes(b"clip")
    gif.write_bytes(b"gif")
    await store.async_add(
        _entry(
            "old",
            tmp_path,
            created_at=100.0,
            finished_at=100.0,
            attached=True,
        )
    )
    now = 100.0 + 8 * DAY

    assert await store.cleanup_expired(7, now_ts=now) == 1
    assert await store.cleanup_expired(7, now_ts=now) == 0

    assert not clip.exists()
    assert gif.read_bytes() == b"gif"
    entry = await store.async_get("old")
    assert entry is not None
    assert entry["attached"] is True
    assert entry["clip_path"] is None
