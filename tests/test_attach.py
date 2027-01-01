"""Tests for the Vision GIFs attach service and retention cleanup."""

from __future__ import annotations

import asyncio
import json
import logging
import threading
import time
from pathlib import Path

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import SupportsResponse
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.vision_gifs import (
    SERVICE_ATTACH,
    SERVICE_CLEANUP,
    SERVICE_RECORD,
)
from custom_components.vision_gifs.config import DEFAULT_OPTIONS
from custom_components.vision_gifs.const import (
    CONF_MEDIA_DIR,
    CONF_RETENTION_DAYS,
    DOMAIN,
)
from custom_components.vision_gifs.pipeline import (
    VisionGIFsPipeline,
    _attach_rename_sync,
    _resolve_keyframe_target_sync,
)


class FakeWallClock:
    """Deterministic wall clock for attach windows."""

    def __init__(self, now: float = 1_000_000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


async def _make_pipeline(hass, tmp_path: Path, clock: FakeWallClock):
    options = {**DEFAULT_OPTIONS, CONF_MEDIA_DIR: str(tmp_path)}
    pipeline = VisionGIFsPipeline(hass, options, wall_clock=clock)
    await pipeline.async_setup()
    return pipeline


async def _add_entry(
    pipeline: VisionGIFsPipeline,
    tmp_path: Path,
    clip_id: str,
    *,
    camera: str = "camera.front",
    finished_at: float,
    attached: bool = False,
    keyframe_stem: str | None = None,
    gif_path: Path | None = None,
    create_files: bool = True,
) -> None:
    clip_path = tmp_path / "clips" / f"{clip_id}.mp4"
    gif_file = gif_path or (tmp_path / "gifs" / f"{clip_id}.gif")
    if create_files:
        clip_path.parent.mkdir(parents=True, exist_ok=True)
        gif_file.parent.mkdir(parents=True, exist_ok=True)
        clip_path.write_bytes(b"video")
        gif_file.write_bytes(b"GIF")
    valid_number = isinstance(finished_at, (int, float)) and not isinstance(
        finished_at, bool
    )
    await pipeline.store.async_add(
        {
            "clip_id": clip_id,
            "camera_entity": camera,
            "clip_path": str(clip_path),
            "gif_path": str(gif_file),
            "created_at": finished_at - 1 if valid_number else 0.0,
            "finished_at": finished_at,
            "attached": attached,
            "keyframe_stem": keyframe_stem,
        }
    )


async def test_attach_happy_path_renames_and_updates_manifest(
    hass, tmp_path: Path
) -> None:
    clock = FakeWallClock(50_000.0)
    pipeline = await _make_pipeline(hass, tmp_path, clock)
    await _add_entry(pipeline, tmp_path, "clip-1", finished_at=49_950.0)

    result = await pipeline.attach("camera.front", "doorbell_event")

    target = tmp_path / "gifs" / "front.doorbell_event.gif"
    assert result == {"attached": True, "gif_path": str(target)}
    assert target.read_bytes() == b"GIF"
    assert not (tmp_path / "gifs" / "clip-1.gif").exists()

    manifest = json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))
    entry = manifest["clip-1"]
    assert entry["attached"] is True
    assert entry["keyframe_stem"] == "doorbell_event"
    assert entry["gif_path"] == str(target)


async def test_attach_without_key_frame_keeps_canonical_name(
    hass, tmp_path: Path
) -> None:
    clock = FakeWallClock(50_000.0)
    pipeline = await _make_pipeline(hass, tmp_path, clock)
    await _add_entry(pipeline, tmp_path, "clip-1", finished_at=49_950.0)

    result = await pipeline.attach("camera.front")

    gif_path = tmp_path / "gifs" / "clip-1.gif"
    assert result == {"attached": True, "gif_path": str(gif_path)}
    assert gif_path.exists()
    entry = await pipeline.store.async_get("clip-1")
    assert entry is not None
    assert entry["attached"] is True
    assert entry["keyframe_stem"] is None


async def test_attach_without_key_frame_missing_gif_raises_and_keeps_manifest(
    hass, tmp_path: Path
) -> None:
    clock = FakeWallClock(50_000.0)
    pipeline = await _make_pipeline(hass, tmp_path, clock)
    await _add_entry(
        pipeline,
        tmp_path,
        "clip-1",
        finished_at=49_950.0,
        create_files=False,
    )

    with pytest.raises(HomeAssistantError, match="Could not attach GIF"):
        await pipeline.attach("camera.front")

    entry = await pipeline.store.async_get("clip-1")
    assert entry is not None
    assert entry["attached"] is False
    assert entry["keyframe_stem"] is None
    assert not (tmp_path / "gifs" / "clip-1.gif").exists()


async def test_attach_no_candidate_returns_false_without_changes(
    hass, tmp_path: Path
) -> None:
    clock = FakeWallClock(50_000.0)
    pipeline = await _make_pipeline(hass, tmp_path, clock)
    await _add_entry(pipeline, tmp_path, "clip-1", finished_at=49_950.0)

    result = await pipeline.attach("camera.back", "porch")

    assert result == {"attached": False, "gif_path": None}
    assert (tmp_path / "gifs" / "clip-1.gif").read_bytes() == b"GIF"
    assert sorted(p.name for p in (tmp_path / "gifs").iterdir()) == ["clip-1.gif"]
    entry = await pipeline.store.async_get("clip-1")
    assert entry is not None
    assert entry["attached"] is False
    assert entry["keyframe_stem"] is None


async def test_attach_outside_window_has_no_candidate(hass, tmp_path: Path) -> None:
    clock = FakeWallClock(50_000.0)
    pipeline = await _make_pipeline(hass, tmp_path, clock)
    await _add_entry(pipeline, tmp_path, "clip-1", finished_at=50_000.0 - 181)

    result = await pipeline.attach("camera.front", "late")

    assert result == {"attached": False, "gif_path": None}
    entry = await pipeline.store.async_get("clip-1")
    assert entry is not None
    assert entry["attached"] is False
    assert not (tmp_path / "gifs" / "front.late.gif").exists()


async def test_attach_picks_newest_candidate_for_same_camera(
    hass, tmp_path: Path
) -> None:
    clock = FakeWallClock(50_000.0)
    pipeline = await _make_pipeline(hass, tmp_path, clock)
    await _add_entry(
        pipeline, tmp_path, "older", camera="camera.front", finished_at=49_900.0
    )
    await _add_entry(
        pipeline, tmp_path, "newer", camera="camera.front", finished_at=49_990.0
    )
    await _add_entry(
        pipeline, tmp_path, "other", camera="camera.back", finished_at=49_999.0
    )

    result = await pipeline.attach("camera.front", "newest")

    assert result == {
        "attached": True,
        "gif_path": str(tmp_path / "gifs" / "front.newest.gif"),
    }
    assert (tmp_path / "gifs" / "front.newest.gif").read_bytes() == b"GIF"
    newer = await pipeline.store.async_get("newer")
    older = await pipeline.store.async_get("older")
    other = await pipeline.store.async_get("other")
    assert newer is not None and newer["attached"] is True
    assert older is not None and older["attached"] is False
    assert other is not None and other["attached"] is False


@pytest.mark.parametrize(
    "key_frame",
    ["..", ".", "", "bad name", "a\x00b", 5, True],
)
async def test_attach_rejects_invalid_key_frame(
    hass, tmp_path: Path, key_frame
) -> None:
    clock = FakeWallClock(50_000.0)
    pipeline = await _make_pipeline(hass, tmp_path, clock)
    await _add_entry(pipeline, tmp_path, "clip-1", finished_at=49_950.0)

    with pytest.raises(ServiceValidationError):
        await pipeline.attach("camera.front", key_frame)

    assert sorted(p.name for p in (tmp_path / "gifs").iterdir()) == ["clip-1.gif"]
    entry = await pipeline.store.async_get("clip-1")
    assert entry is not None
    assert entry["attached"] is False


@pytest.mark.parametrize(
    ("key_frame", "stem"),
    [("../escape", "escape"), ("sub/dir/name", "name"), ("clip.gif", "clip")],
)
async def test_attach_key_frame_uses_basename_stem_without_traversal(
    hass, tmp_path: Path, key_frame: str, stem: str
) -> None:
    clock = FakeWallClock(50_000.0)
    pipeline = await _make_pipeline(hass, tmp_path, clock)
    await _add_entry(pipeline, tmp_path, "clip-1", finished_at=49_950.0)

    result = await pipeline.attach("camera.front", key_frame)

    target = tmp_path / "gifs" / f"front.{stem}.gif"
    assert result == {"attached": True, "gif_path": str(target)}
    assert target.exists()
    assert not (tmp_path / "escape.gif").exists()
    assert not (tmp_path.parent / f"{stem}.gif").exists()


@pytest.mark.parametrize(
    "camera_entity", ["sensor.front", "camera", "camera.", "", None, 5]
)
async def test_attach_rejects_invalid_camera_entity(
    hass, tmp_path: Path, camera_entity
) -> None:
    clock = FakeWallClock(50_000.0)
    pipeline = await _make_pipeline(hass, tmp_path, clock)
    await _add_entry(pipeline, tmp_path, "clip-1", finished_at=49_950.0)

    with pytest.raises(ServiceValidationError):
        await pipeline.attach(camera_entity, "doorbell")

    assert sorted(p.name for p in (tmp_path / "gifs").iterdir()) == ["clip-1.gif"]
    entry = await pipeline.store.async_get("clip-1")
    assert entry is not None
    assert entry["attached"] is False


async def test_attach_same_key_frame_is_idempotent(hass, tmp_path: Path) -> None:
    clock = FakeWallClock(50_000.0)
    pipeline = await _make_pipeline(hass, tmp_path, clock)
    await _add_entry(pipeline, tmp_path, "clip-1", finished_at=49_950.0)

    first = await pipeline.attach("camera.front", "doorbell")
    target = tmp_path / "gifs" / "front.doorbell.gif"
    target.write_bytes(b"NEWER-GIF")
    second = await pipeline.attach("camera.front", "doorbell")

    assert first == {"attached": True, "gif_path": str(target)}
    assert second == {"attached": True, "gif_path": str(target)}
    assert target.read_bytes() == b"NEWER-GIF"
    assert sorted(p.name for p in (tmp_path / "gifs").iterdir()) == [
        "front.doorbell.gif"
    ]


async def test_attach_rename_failure_rolls_back_manifest(hass, tmp_path: Path) -> None:
    clock = FakeWallClock(50_000.0)
    pipeline = await _make_pipeline(hass, tmp_path, clock)
    await _add_entry(
        pipeline, tmp_path, "clip-1", finished_at=49_950.0, create_files=False
    )

    with pytest.raises(HomeAssistantError, match="Could not attach GIF"):
        await pipeline.attach("camera.front", "doorbell")

    entry = await pipeline.store.async_get("clip-1")
    assert entry is not None
    assert entry["attached"] is False
    assert entry["keyframe_stem"] is None
    assert entry["gif_path"] == str(tmp_path / "gifs" / "clip-1.gif")
    assert sorted(p.name for p in (tmp_path / "gifs").iterdir()) == []


@pytest.mark.parametrize("key_frame", [None, "doorbell"])
async def test_attach_wraps_manifest_update_failure(
    hass,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    key_frame: str | None,
) -> None:
    clock = FakeWallClock(50_000.0)
    pipeline = await _make_pipeline(hass, tmp_path, clock)
    await _add_entry(pipeline, tmp_path, "clip-1", finished_at=49_950.0)

    async def failing_update(clip_id: str, **changes):
        raise OSError("disk full")

    monkeypatch.setattr(pipeline.store, "async_update", failing_update)

    with pytest.raises(
        HomeAssistantError, match="Could not update manifest"
    ) as excinfo:
        await pipeline.attach("camera.front", key_frame)

    assert isinstance(excinfo.value.__cause__, OSError)
    entry = await pipeline.store.async_get("clip-1")
    assert entry is not None
    assert entry["attached"] is False
    assert entry["keyframe_stem"] is None


def test_rename_helper_rejects_target_outside_gifs_dir(tmp_path: Path) -> None:
    gifs_dir = tmp_path / "gifs"
    gifs_dir.mkdir()
    source = gifs_dir / "a.gif"
    source.write_bytes(b"GIF")
    outside = tmp_path / "outside.gif"

    with pytest.raises(OSError, match="escapes"):
        _attach_rename_sync(source, outside, gifs_dir)

    assert source.exists()
    assert not outside.exists()


def test_rename_helper_rejects_source_outside_gifs_dir(tmp_path: Path) -> None:
    gifs_dir = tmp_path / "gifs"
    gifs_dir.mkdir()
    outside = tmp_path / "outside.gif"
    outside.write_bytes(b"OUTSIDE")
    target = gifs_dir / "a.gif"

    with pytest.raises(OSError, match="escapes"):
        _attach_rename_sync(outside, target, gifs_dir)

    assert outside.read_bytes() == b"OUTSIDE"
    assert not target.exists()


def test_rename_helper_rejects_non_gif_source(tmp_path: Path) -> None:
    gifs_dir = tmp_path / "gifs"
    gifs_dir.mkdir()
    source = gifs_dir / "a.png"
    source.write_bytes(b"PNG")
    target = gifs_dir / "b.gif"

    with pytest.raises(OSError, match="not a GIF"):
        _attach_rename_sync(source, target, gifs_dir)

    assert source.read_bytes() == b"PNG"
    assert not target.exists()


def test_rename_helper_rejects_source_symlink_escape(tmp_path: Path) -> None:
    gifs_dir = tmp_path / "gifs"
    gifs_dir.mkdir()
    outside = tmp_path / "outside.gif"
    outside.write_bytes(b"OUTSIDE")
    source = gifs_dir / "link.gif"
    source.symlink_to(outside)
    target = gifs_dir / "b.gif"

    with pytest.raises(OSError, match="escapes"):
        _attach_rename_sync(source, target, gifs_dir)

    assert outside.read_bytes() == b"OUTSIDE"
    assert source.is_symlink()
    assert not target.exists()


async def test_attach_rejects_source_outside_gifs_dir(hass, tmp_path: Path) -> None:
    clock = FakeWallClock(50_000.0)
    pipeline = await _make_pipeline(hass, tmp_path, clock)
    outside = tmp_path / "outside.gif"
    outside.write_bytes(b"OUTSIDE")
    await _add_entry(
        pipeline,
        tmp_path,
        "clip-1",
        finished_at=49_950.0,
        gif_path=outside,
        create_files=False,
    )

    with pytest.raises(HomeAssistantError, match="Could not attach GIF"):
        await pipeline.attach("camera.front", "doorbell")

    assert outside.read_bytes() == b"OUTSIDE"
    assert not (tmp_path / "gifs" / "front.doorbell.gif").exists()
    entry = await pipeline.store.async_get("clip-1")
    assert entry is not None
    assert entry["attached"] is False
    assert entry["keyframe_stem"] is None
    assert entry["gif_path"] == str(outside)
    manifest = json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["clip-1"]["attached"] is False
    assert manifest["clip-1"]["keyframe_stem"] is None
    assert manifest["clip-1"]["gif_path"] == str(outside)


async def test_attach_rejects_non_gif_source(hass, tmp_path: Path) -> None:
    clock = FakeWallClock(50_000.0)
    pipeline = await _make_pipeline(hass, tmp_path, clock)
    source = tmp_path / "gifs" / "clip-1.png"
    await _add_entry(
        pipeline,
        tmp_path,
        "clip-1",
        finished_at=49_950.0,
        gif_path=source,
        create_files=False,
    )
    source.write_bytes(b"PNG")

    with pytest.raises(HomeAssistantError, match="Could not attach GIF"):
        await pipeline.attach("camera.front", "doorbell")

    assert source.read_bytes() == b"PNG"
    assert not (tmp_path / "gifs" / "front.doorbell.gif").exists()
    entry = await pipeline.store.async_get("clip-1")
    assert entry is not None
    assert entry["attached"] is False
    assert entry["keyframe_stem"] is None
    assert entry["gif_path"] == str(source)


def test_rename_helper_noop_when_source_is_target(tmp_path: Path) -> None:
    gifs_dir = tmp_path / "gifs"
    gifs_dir.mkdir()
    target = gifs_dir / "a.gif"
    target.write_bytes(b"GIF")

    _attach_rename_sync(target, target, gifs_dir)

    assert target.read_bytes() == b"GIF"


def test_resolve_keyframe_target_rejects_symlink_escape(tmp_path: Path) -> None:
    gifs_dir = tmp_path / "gifs"
    gifs_dir.mkdir()
    outside = tmp_path / "outside.gif"
    outside.write_bytes(b"GIF")
    (gifs_dir / "escape.gif").symlink_to(outside)

    assert _resolve_keyframe_target_sync(gifs_dir, "escape") is None


async def test_attach_rejects_key_frame_target_symlink_escape(
    hass, tmp_path: Path
) -> None:
    clock = FakeWallClock(50_000.0)
    pipeline = await _make_pipeline(hass, tmp_path, clock)
    await _add_entry(pipeline, tmp_path, "clip-1", finished_at=49_950.0)
    outside = tmp_path / "outside.gif"
    outside.write_bytes(b"OUTSIDE")
    (tmp_path / "gifs" / "front.doorbell.gif").symlink_to(outside)

    with pytest.raises(ServiceValidationError, match="escapes"):
        await pipeline.attach("camera.front", "doorbell")

    assert outside.read_bytes() == b"OUTSIDE"
    entry = await pipeline.store.async_get("clip-1")
    assert entry is not None
    assert entry["attached"] is False
    assert entry["keyframe_stem"] is None


async def test_attach_os_replace_failure_keeps_manifest_and_source(
    hass, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = FakeWallClock(50_000.0)
    pipeline = await _make_pipeline(hass, tmp_path, clock)
    await _add_entry(pipeline, tmp_path, "clip-1", finished_at=49_950.0)
    source = tmp_path / "gifs" / "clip-1.gif"

    def failing_replace(src, dst):
        raise OSError("replace failed")

    monkeypatch.setattr(
        "custom_components.vision_gifs.pipeline.os.replace", failing_replace
    )

    with pytest.raises(HomeAssistantError, match="Could not attach GIF"):
        await pipeline.attach("camera.front", "doorbell")

    assert source.read_bytes() == b"GIF"
    assert not (tmp_path / "gifs" / "front.doorbell.gif").exists()
    entry = await pipeline.store.async_get("clip-1")
    assert entry is not None
    assert entry["attached"] is False
    assert entry["keyframe_stem"] is None
    assert entry["gif_path"] == str(source)
    manifest = json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["clip-1"]["attached"] is False
    assert manifest["clip-1"]["gif_path"] == str(source)


async def test_attach_ignores_malformed_manifest_entries(hass, tmp_path: Path) -> None:
    clock = FakeWallClock(50_000.0)
    (tmp_path / "manifest.json").write_text(
        json.dumps(
            {
                "broken": {"clip_id": "broken"},
                "empty-path": {"clip_id": "empty-path", "gif_path": ""},
            }
        ),
        encoding="utf-8",
    )
    options = {**DEFAULT_OPTIONS, CONF_MEDIA_DIR: str(tmp_path)}
    pipeline = VisionGIFsPipeline(hass, options, wall_clock=clock)
    await pipeline.async_setup()

    result = await pipeline.attach("camera.front", "doorbell")

    assert result == {"attached": False, "gif_path": None}


async def test_cleanup_wraps_oserror_in_home_assistant_error(
    hass, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = FakeWallClock(50_000.0)
    pipeline = await _make_pipeline(hass, tmp_path, clock)

    async def failing_cleanup(retention_days: int, now_ts: float | None) -> int:
        raise OSError("disk full")

    monkeypatch.setattr(pipeline.store, "cleanup_expired", failing_cleanup)

    with pytest.raises(HomeAssistantError, match="Could not clean up") as excinfo:
        await pipeline.cleanup()

    assert isinstance(excinfo.value.__cause__, OSError)


async def test_attach_concurrent_calls_only_attach_once(hass, tmp_path: Path) -> None:
    clock = FakeWallClock(50_000.0)
    pipeline = await _make_pipeline(hass, tmp_path, clock)
    await _add_entry(pipeline, tmp_path, "clip-1", finished_at=49_950.0)

    results = await asyncio.gather(
        pipeline.attach("camera.front", "first"),
        pipeline.attach("camera.front", "second"),
    )

    assert results == [
        {
            "attached": True,
            "gif_path": str(tmp_path / "gifs" / "front.first.gif"),
        },
        {"attached": False, "gif_path": None},
    ]
    assert sorted(p.name for p in (tmp_path / "gifs").iterdir()) == ["front.first.gif"]
    entry = await pipeline.store.async_get("clip-1")
    assert entry is not None
    assert entry["attached"] is True
    assert entry["keyframe_stem"] == "first"


async def test_attach_service_returns_response(hass, tmp_path: Path) -> None:
    clock = FakeWallClock(50_000.0)
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Vision GIFs",
        data={},
        options={CONF_MEDIA_DIR: str(tmp_path)},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    pipeline = hass.data[DOMAIN][entry.entry_id]["pipeline"]
    pipeline._wall_clock = clock  # noqa: SLF001
    await _add_entry(pipeline, tmp_path, "clip-1", finished_at=49_950.0)

    response = await hass.services.async_call(
        DOMAIN,
        SERVICE_ATTACH,
        {"camera_entity": "camera.front", "key_frame": "doorbell"},
        blocking=True,
        return_response=True,
    )

    assert response == {
        "attached": True,
        "gif_path": str(tmp_path / "gifs" / "front.doorbell.gif"),
    }
    assert (tmp_path / "gifs" / "front.doorbell.gif").exists()

    assert await hass.config_entries.async_unload(entry.entry_id)
    assert not hass.services.has_service(DOMAIN, SERVICE_ATTACH)
    assert not hass.services.has_service(DOMAIN, SERVICE_CLEANUP)


async def test_cleanup_service_removes_only_expired_unattached(
    hass, tmp_path: Path
) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Vision GIFs",
        data={},
        options={CONF_MEDIA_DIR: str(tmp_path), CONF_RETENTION_DAYS: 7},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    pipeline = hass.data[DOMAIN][entry.entry_id]["pipeline"]

    now = time.time()
    old_ts = now - 8 * 86400
    fresh_ts = now - 2 * 86400
    await _add_entry(pipeline, tmp_path, "old", finished_at=old_ts, attached=False)
    await _add_entry(
        pipeline, tmp_path, "old-attached", finished_at=old_ts, attached=True
    )
    await _add_entry(pipeline, tmp_path, "fresh", finished_at=fresh_ts, attached=False)
    foreign_file = tmp_path / "gifs" / "foreign.gif"
    foreign_file.write_bytes(b"FOREIGN")

    response = await hass.services.async_call(
        DOMAIN,
        SERVICE_CLEANUP,
        {},
        blocking=True,
        return_response=True,
    )

    assert response == {"removed": 2}
    assert not (tmp_path / "clips" / "old.mp4").exists()
    assert not (tmp_path / "gifs" / "old.gif").exists()
    assert not (tmp_path / "clips" / "old-attached.mp4").exists()
    assert (tmp_path / "gifs" / "old-attached.gif").exists()
    assert (tmp_path / "clips" / "fresh.mp4").exists()
    assert (tmp_path / "gifs" / "fresh.gif").exists()
    assert foreign_file.read_bytes() == b"FOREIGN"
    manifest = json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))
    assert set(manifest) == {"old-attached", "fresh"}
    assert manifest["old-attached"]["clip_path"] is None

    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_retention_timer_registered_and_cancelled_on_unload(
    hass, tmp_path: Path, monkeypatch
) -> None:
    captured: dict = {}

    def fake_track_time_interval(hass_arg, action, interval):
        captured["action"] = action
        captured["interval"] = interval
        cancelled = {"value": False}

        def unsub() -> None:
            cancelled["value"] = True

        captured["cancelled"] = cancelled
        return unsub

    monkeypatch.setattr(
        "custom_components.vision_gifs.async_track_time_interval",
        fake_track_time_interval,
    )

    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Vision GIFs",
        data={},
        options={CONF_MEDIA_DIR: str(tmp_path), CONF_RETENTION_DAYS: 7},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    pipeline = hass.data[DOMAIN][entry.entry_id]["pipeline"]

    assert str(captured["interval"]) == "1:00:00"
    assert callable(captured["action"])

    now = time.time()
    await _add_entry(
        pipeline, tmp_path, "old", finished_at=now - 8 * 86400, attached=False
    )
    await captured["action"]()

    assert not (tmp_path / "gifs" / "old.gif").exists()
    assert not (tmp_path / "clips" / "old.mp4").exists()
    manifest = json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))
    assert manifest == {}

    assert await hass.config_entries.async_unload(entry.entry_id)
    assert captured["cancelled"]["value"] is True
    assert not hass.services.has_service(DOMAIN, SERVICE_RECORD)
    assert not hass.services.has_service(DOMAIN, SERVICE_ATTACH)
    assert not hass.services.has_service(DOMAIN, SERVICE_CLEANUP)


async def test_retention_timer_logs_cleanup_failure(
    hass, tmp_path: Path, monkeypatch, caplog: pytest.LogCaptureFixture
) -> None:
    captured: dict = {}

    def fake_track_time_interval(hass_arg, action, interval):
        captured["action"] = action
        return lambda: None

    monkeypatch.setattr(
        "custom_components.vision_gifs.async_track_time_interval",
        fake_track_time_interval,
    )
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Vision GIFs",
        data={},
        options={CONF_MEDIA_DIR: str(tmp_path), CONF_RETENTION_DAYS: 7},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    pipeline = hass.data[DOMAIN][entry.entry_id]["pipeline"]

    async def failing_cleanup(retention_days: int, now_ts: float | None) -> int:
        raise OSError("disk full")

    monkeypatch.setattr(pipeline.store, "cleanup_expired", failing_cleanup)

    with caplog.at_level(logging.WARNING):
        await captured["action"]()

    assert "Retention cleanup failed" in caplog.text
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_services_registered_with_response_support(hass, tmp_path: Path) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Vision GIFs",
        data={},
        options={CONF_MEDIA_DIR: str(tmp_path)},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    for service in (SERVICE_RECORD, SERVICE_ATTACH, SERVICE_CLEANUP):
        assert hass.services.has_service(DOMAIN, service)
    assert hass.services.supports_response(DOMAIN, SERVICE_ATTACH) is (
        SupportsResponse.OPTIONAL
    )
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_attach_skips_invalid_and_future_finished_at(
    hass, tmp_path: Path
) -> None:
    clock = FakeWallClock(50_000.0)
    pipeline = await _make_pipeline(hass, tmp_path, clock)
    await _add_entry(pipeline, tmp_path, "bool-ts", finished_at=True)
    await _add_entry(pipeline, tmp_path, "none-ts", finished_at=None)
    await _add_entry(pipeline, tmp_path, "future", finished_at=50_001.0)

    result = await pipeline.attach("camera.front", "doorbell")

    assert result == {"attached": False, "gif_path": None}
    assert not (tmp_path / "gifs" / "front.doorbell.gif").exists()
    for clip_id in ("bool-ts", "none-ts", "future"):
        entry = await pipeline.store.async_get(clip_id)
        assert entry is not None
        assert entry["attached"] is False
        assert entry["keyframe_stem"] is None


async def test_attach_window_includes_exact_boundary(hass, tmp_path: Path) -> None:
    clock = FakeWallClock(50_000.0)
    pipeline = await _make_pipeline(hass, tmp_path, clock)
    await _add_entry(pipeline, tmp_path, "edge", finished_at=50_000.0 - 180)

    result = await pipeline.attach("camera.front", "edge")

    target = tmp_path / "gifs" / "front.edge.gif"
    assert result == {"attached": True, "gif_path": str(target)}
    assert target.read_bytes() == b"GIF"


async def test_attach_ignores_attached_entry_for_new_key_frame(
    hass, tmp_path: Path
) -> None:
    clock = FakeWallClock(50_000.0)
    pipeline = await _make_pipeline(hass, tmp_path, clock)
    await _add_entry(pipeline, tmp_path, "already", finished_at=49_999.0, attached=True)
    await _add_entry(pipeline, tmp_path, "free", finished_at=49_900.0)

    result = await pipeline.attach("camera.front", "newkey")

    target = tmp_path / "gifs" / "front.newkey.gif"
    assert result == {"attached": True, "gif_path": str(target)}
    assert target.read_bytes() == b"GIF"
    already = await pipeline.store.async_get("already")
    free = await pipeline.store.async_get("free")
    assert already is not None and already["attached"] is True
    assert free is not None and free["attached"] is True
    assert free["keyframe_stem"] == "newkey"


async def test_attach_scopes_target_by_camera(hass, tmp_path: Path) -> None:
    clock = FakeWallClock(50_000.0)
    pipeline = await _make_pipeline(hass, tmp_path, clock)
    await _add_entry(
        pipeline, tmp_path, "front-clip", camera="camera.front", finished_at=49_950.0
    )
    await _add_entry(
        pipeline, tmp_path, "back-clip", camera="camera.back", finished_at=49_960.0
    )
    (tmp_path / "gifs" / "front-clip.gif").write_bytes(b"FRONT-GIF")
    (tmp_path / "gifs" / "back-clip.gif").write_bytes(b"BACK-GIF")

    front_result = await pipeline.attach("camera.front", "doorbell")
    back_result = await pipeline.attach("camera.back", "doorbell")

    front_target = tmp_path / "gifs" / "front.doorbell.gif"
    back_target = tmp_path / "gifs" / "back.doorbell.gif"
    assert front_result == {"attached": True, "gif_path": str(front_target)}
    assert back_result == {"attached": True, "gif_path": str(back_target)}
    assert front_target.read_bytes() == b"FRONT-GIF"
    assert back_target.read_bytes() == b"BACK-GIF"
    front_entry = await pipeline.store.async_get("front-clip")
    back_entry = await pipeline.store.async_get("back-clip")
    assert front_entry is not None and front_entry["attached"] is True
    assert front_entry["gif_path"] == str(front_target)
    assert front_entry["keyframe_stem"] == "doorbell"
    assert back_entry is not None and back_entry["attached"] is True
    assert back_entry["gif_path"] == str(back_target)
    assert back_entry["keyframe_stem"] == "doorbell"

    front_target.write_bytes(b"UPDATED-FRONT")
    repeat = await pipeline.attach("camera.front", "doorbell")

    assert repeat == front_result
    assert front_target.read_bytes() == b"UPDATED-FRONT"
    assert back_target.read_bytes() == b"BACK-GIF"
    repeated_back = await pipeline.store.async_get("back-clip")
    assert repeated_back is not None
    assert repeated_back["gif_path"] == str(back_target)
    assert sorted(p.name for p in (tmp_path / "gifs").iterdir()) == [
        "back.doorbell.gif",
        "front.doorbell.gif",
    ]


async def test_shutdown_cancels_running_attach(
    hass, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = FakeWallClock(50_000.0)
    pipeline = await _make_pipeline(hass, tmp_path, clock)
    await _add_entry(pipeline, tmp_path, "clip-1", finished_at=49_950.0)

    started = threading.Event()
    release = threading.Event()
    finished = threading.Event()

    def blocking_rename(source, target, gifs_dir):
        started.set()
        try:
            release.wait(timeout=5)
        finally:
            finished.set()

    monkeypatch.setattr(
        "custom_components.vision_gifs.pipeline._attach_rename_sync",
        blocking_rename,
    )

    task = asyncio.create_task(pipeline.attach("camera.front", "doorbell"))
    try:
        assert await hass.async_add_executor_job(started.wait, 5)
        await pipeline.async_shutdown()
        assert task.cancelled()
    finally:
        release.set()
        await hass.async_add_executor_job(finished.wait, 5)

    assert pipeline._active_tasks == set()
    assert not pipeline._attach_lock.locked()
    assert not pipeline.manifest_lock.locked()
    assert (tmp_path / "gifs" / "clip-1.gif").read_bytes() == b"GIF"
    assert not (tmp_path / "gifs" / "front.doorbell.gif").exists()
    entry = await pipeline.store.async_get("clip-1")
    assert entry is not None
    assert entry["attached"] is False
    assert entry["keyframe_stem"] is None


async def test_shutdown_waits_for_cancelled_cleanup(
    hass, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = FakeWallClock(50_000.0)
    pipeline = await _make_pipeline(hass, tmp_path, clock)
    started = threading.Event()
    release = threading.Event()
    finished = threading.Event()

    def blocking_cleanup(retention_days, now_ts):
        started.set()
        try:
            release.wait(timeout=5)
        finally:
            finished.set()
        return 0

    monkeypatch.setattr(pipeline.store, "cleanup_expired_sync", blocking_cleanup)

    task = asyncio.create_task(pipeline.cleanup())
    try:
        assert await hass.async_add_executor_job(started.wait, 5)
        assert task in pipeline._active_tasks
        shutdown = asyncio.create_task(pipeline.async_shutdown())
        await asyncio.sleep(0)
        assert not task.done()
        assert not shutdown.done()
        assert pipeline.manifest_lock.locked()
    finally:
        release.set()

    await shutdown
    with pytest.raises(asyncio.CancelledError):
        await task
    assert await hass.async_add_executor_job(finished.wait, 5)
    assert pipeline._active_tasks == set()
    assert not pipeline.manifest_lock.locked()
