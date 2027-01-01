"""Tests for the Vision GIFs recording pipeline."""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path

import pytest
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError

from custom_components.vision_gifs.config import DEFAULT_OPTIONS
from custom_components.vision_gifs.const import (
    CONF_CLIPS_DIR,
    CONF_DELETE_CLIPS_AFTER_CONVERSION,
    CONF_DURATION,
    CONF_MEDIA_DIR,
)
from custom_components.vision_gifs.ffmpeg import FFmpegError
from custom_components.vision_gifs.pipeline import VisionGIFsPipeline


class FakeClock:
    """Deterministic monotonic clock with an async sleep that advances it."""

    def __init__(self) -> None:
        self.now = 0.0
        self.delays: list[float] = []

    def __call__(self) -> float:
        return self.now

    async def sleep(self, delay: float) -> None:
        self.delays.append(delay)
        self.now += delay


class FakeProcess:
    """Minimal subprocess double for ffmpeg."""

    def __init__(
        self,
        *,
        returncode: int = 0,
        stderr: bytes = b"",
        produce_output: bool = True,
    ) -> None:
        self.returncode = returncode
        self.stderr = stderr
        self.produce_output = produce_output
        self.output_path: str | None = None

    def kill(self) -> None:
        pass

    def terminate(self) -> None:
        pass

    async def communicate(self) -> tuple[bytes, bytes]:
        if self.produce_output and self.output_path is not None:
            Path(self.output_path).write_bytes(b"GIF")
        return b"", self.stderr


def _make_ffmpeg(
    monkeypatch: pytest.MonkeyPatch,
    *,
    returncode: int = 0,
    stderr: bytes = b"",
    produce_output: bool = True,
) -> list:
    calls: list = []

    async def fake_exec(*args, **kwargs):
        proc = FakeProcess(
            returncode=returncode,
            stderr=stderr,
            produce_output=produce_output,
        )
        if produce_output:
            proc.output_path = args[-1]
        calls.append((args, kwargs))
        return proc

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)
    return calls


def _pipeline(
    hass,
    tmp_path: Path,
    clock: FakeClock,
    **kwargs,
) -> VisionGIFsPipeline:
    options = {**DEFAULT_OPTIONS, CONF_MEDIA_DIR: str(tmp_path)}
    return VisionGIFsPipeline(
        hass,
        options,
        clock=clock,
        sleep=clock.sleep,
        **kwargs,
    )


def _register_camera_record(hass, handler) -> list[dict]:
    calls: list[dict] = []

    async def wrapper(call) -> None:
        calls.append(dict(call.data))
        await handler(call)

    hass.services.async_register("camera", "record", wrapper)
    return calls


async def _write_clip(call) -> None:
    Path(call.data["filename"]).write_bytes(b"video")


async def test_record_happy_path(hass, tmp_path: Path, monkeypatch) -> None:
    clock = FakeClock()
    pipeline = _pipeline(hass, tmp_path, clock, uuid_factory=lambda: "clip-1")
    await pipeline.async_setup()
    recorded = _register_camera_record(hass, _write_clip)
    ffmpeg_calls = _make_ffmpeg(monkeypatch)

    result = await pipeline.record("camera.front")

    clip_path = tmp_path / "clips" / "clip-1.mp4"
    gif_path = tmp_path / "gifs" / "clip-1.gif"
    assert result == {
        "clip_id": "clip-1",
        "camera_entity": "camera.front",
        "gif_path": str(gif_path),
        "status": "ready",
    }
    assert recorded == [
        {
            "entity_id": "camera.front",
            "filename": str(clip_path),
            "duration": DEFAULT_OPTIONS[CONF_DURATION],
        }
    ]
    assert clip_path.read_bytes() == b"video"
    assert gif_path.read_bytes() == b"GIF"
    assert not (tmp_path / "gifs" / "clip-1.tmp.gif").exists()

    manifest = json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))
    assert manifest == {
        "clip-1": {
            "clip_id": "clip-1",
            "camera_entity": "camera.front",
            "clip_path": str(clip_path),
            "gif_path": str(gif_path),
            "created_at": manifest["clip-1"]["created_at"],
            "finished_at": manifest["clip-1"]["finished_at"],
            "attached": False,
            "keyframe_stem": None,
        }
    }
    assert isinstance(manifest["clip-1"]["created_at"], float)
    assert isinstance(manifest["clip-1"]["finished_at"], float)
    assert len(ffmpeg_calls) == 1
    argv, kwargs = ffmpeg_calls[0]
    assert argv[0] == "ffmpeg"
    assert argv[-1] == str(tmp_path / "gifs" / "clip-1.tmp.gif")
    assert "shell" not in kwargs
    assert clock.now == 2.0
    assert clock.delays == [0.5, 0.5, 0.5, 0.5]
    assert pipeline._camera_locks == {}


async def test_record_timeout_while_polling_stability(
    hass, tmp_path: Path, monkeypatch
) -> None:
    clock = FakeClock()
    pipeline = _pipeline(
        hass,
        tmp_path,
        clock,
        stable_timeout=1.0,
        stable_duration=2.0,
        poll_interval=0.5,
    )
    await pipeline.async_setup()
    _register_camera_record(hass, _write_clip)
    _make_ffmpeg(monkeypatch)

    with pytest.raises(HomeAssistantError) as excinfo:
        await pipeline.record("camera.front", 2)

    assert isinstance(excinfo.value.__cause__, TimeoutError)
    assert "did not stabilize" in str(excinfo.value)
    assert list((tmp_path / "clips").iterdir()) == []
    assert list((tmp_path / "gifs").iterdir()) == []
    assert await pipeline.store.async_list() == []


async def test_record_missing_clip_file_raises_and_cleans_up(
    hass, tmp_path: Path, monkeypatch
) -> None:
    clock = FakeClock()
    pipeline = _pipeline(hass, tmp_path, clock, stable_timeout=1.0)
    await pipeline.async_setup()

    async def do_not_record(call) -> None:
        return None

    _register_camera_record(hass, do_not_record)
    _make_ffmpeg(monkeypatch)

    with pytest.raises(HomeAssistantError) as excinfo:
        await pipeline.record("camera.front", 2)

    assert isinstance(excinfo.value.__cause__, TimeoutError)
    assert "not created or remained empty" in str(excinfo.value)
    assert list((tmp_path / "clips").iterdir()) == []
    assert list((tmp_path / "gifs").iterdir()) == []
    assert await pipeline.store.async_list() == []


async def test_record_empty_clip_file_raises_and_cleans_up(
    hass, tmp_path: Path, monkeypatch
) -> None:
    clock = FakeClock()
    pipeline = _pipeline(hass, tmp_path, clock, stable_timeout=1.0)
    await pipeline.async_setup()

    async def write_empty(call) -> None:
        Path(call.data["filename"]).write_bytes(b"")

    _register_camera_record(hass, write_empty)
    _make_ffmpeg(monkeypatch)

    with pytest.raises(HomeAssistantError) as excinfo:
        await pipeline.record("camera.front", 2)

    assert isinstance(excinfo.value.__cause__, TimeoutError)
    assert "not created or remained empty" in str(excinfo.value)
    assert list((tmp_path / "clips").iterdir()) == []
    assert list((tmp_path / "gifs").iterdir()) == []
    assert await pipeline.store.async_list() == []


async def test_record_ffmpeg_error_cleans_up_without_manifest_entry(
    hass, tmp_path: Path, monkeypatch
) -> None:
    clock = FakeClock()
    pipeline = _pipeline(hass, tmp_path, clock)
    await pipeline.async_setup()
    _register_camera_record(hass, _write_clip)
    _make_ffmpeg(
        monkeypatch,
        returncode=1,
        stderr=b"conversion exploded",
        produce_output=False,
    )

    with pytest.raises(HomeAssistantError) as excinfo:
        await pipeline.record("camera.front", 2)

    assert isinstance(excinfo.value.__cause__, FFmpegError)
    assert "conversion exploded" in str(excinfo.value)
    assert list((tmp_path / "clips").iterdir()) == []
    assert list((tmp_path / "gifs").iterdir()) == []
    assert not (tmp_path / "manifest.json").exists()
    assert await pipeline.store.async_list() == []


async def test_record_missing_ffmpeg_binary_raises_home_assistant_error(
    hass, tmp_path: Path, monkeypatch
) -> None:
    clock = FakeClock()
    pipeline = _pipeline(hass, tmp_path, clock)
    await pipeline.async_setup()
    _register_camera_record(hass, _write_clip)

    async def missing_exec(*args, **kwargs):
        raise FileNotFoundError("ffmpeg")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", missing_exec)

    with pytest.raises(HomeAssistantError) as excinfo:
        await pipeline.record("camera.front", 2)

    assert isinstance(excinfo.value.__cause__, FFmpegError)
    assert isinstance(excinfo.value.__cause__.__cause__, FileNotFoundError)
    assert "could not start ffmpeg" in str(excinfo.value)
    assert list((tmp_path / "clips").iterdir()) == []
    assert list((tmp_path / "gifs").iterdir()) == []
    assert not (tmp_path / "manifest.json").exists()
    assert await pipeline.store.async_list() == []


async def test_record_camera_service_error_cleans_up(
    hass, tmp_path: Path, monkeypatch
) -> None:
    clock = FakeClock()
    pipeline = _pipeline(hass, tmp_path, clock)
    await pipeline.async_setup()

    async def fail(call) -> None:
        raise HomeAssistantError("camera offline")

    _register_camera_record(hass, fail)
    _make_ffmpeg(monkeypatch)

    with pytest.raises(HomeAssistantError, match="camera offline"):
        await pipeline.record("camera.front", 2)

    assert list((tmp_path / "clips").iterdir()) == []
    assert list((tmp_path / "gifs").iterdir()) == []
    assert await pipeline.store.async_list() == []
    assert pipeline._camera_locks == {}


async def test_record_unexpected_camera_error_is_wrapped_and_cleans_up(
    hass, tmp_path: Path, monkeypatch
) -> None:
    clock = FakeClock()
    pipeline = _pipeline(hass, tmp_path, clock)
    await pipeline.async_setup()

    async def fail(call) -> None:
        raise RuntimeError("unexpected backend failure")

    _register_camera_record(hass, fail)
    _make_ffmpeg(monkeypatch)

    with pytest.raises(HomeAssistantError) as excinfo:
        await pipeline.record("camera.front", 2)

    assert isinstance(excinfo.value.__cause__, RuntimeError)
    assert "Recording failed" in str(excinfo.value)
    assert list((tmp_path / "clips").iterdir()) == []
    assert list((tmp_path / "gifs").iterdir()) == []
    assert await pipeline.store.async_list() == []


async def test_record_manifest_save_failure_cleans_up_files(
    hass, tmp_path: Path, monkeypatch
) -> None:
    clock = FakeClock()
    pipeline = _pipeline(hass, tmp_path, clock, uuid_factory=lambda: "clip-1")
    await pipeline.async_setup()
    _register_camera_record(hass, _write_clip)
    _make_ffmpeg(monkeypatch)

    async def fail_add(entry) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(pipeline.store, "async_add", fail_add)

    with pytest.raises(HomeAssistantError, match="Could not save manifest entry"):
        await pipeline.record("camera.front", 2)

    assert list((tmp_path / "clips").iterdir()) == []
    assert list((tmp_path / "gifs").iterdir()) == []
    assert await pipeline.store.async_list() == []


async def test_record_validates_camera_entity_before_any_side_effect(
    hass, tmp_path: Path, monkeypatch
) -> None:
    clock = FakeClock()
    pipeline = _pipeline(hass, tmp_path, clock)
    await pipeline.async_setup()
    recorded = _register_camera_record(hass, _write_clip)
    _make_ffmpeg(monkeypatch)

    for invalid in ("sensor.front", "camera", "camera.", "", 5, None):
        with pytest.raises(ServiceValidationError):
            await pipeline.record(invalid)

    assert recorded == []
    assert list((tmp_path / "clips").iterdir()) == []
    assert list((tmp_path / "gifs").iterdir()) == []
    assert await pipeline.store.async_list() == []


async def test_record_validates_duration_before_any_side_effect(
    hass, tmp_path: Path, monkeypatch
) -> None:
    clock = FakeClock()
    pipeline = _pipeline(hass, tmp_path, clock)
    await pipeline.async_setup()
    recorded = _register_camera_record(hass, _write_clip)
    _make_ffmpeg(monkeypatch)

    for invalid in (1, 121, 2.5, True, "5"):
        with pytest.raises(ServiceValidationError):
            await pipeline.record("camera.front", invalid)

    assert recorded == []
    assert list((tmp_path / "clips").iterdir()) == []
    assert list((tmp_path / "gifs").iterdir()) == []
    assert await pipeline.store.async_list() == []


async def test_record_serializes_parallel_calls_for_same_camera(
    hass, tmp_path: Path, monkeypatch
) -> None:
    clock = FakeClock()
    clip_ids = iter(["clip-1", "clip-2"])
    pipeline = _pipeline(
        hass,
        tmp_path,
        clock,
        uuid_factory=lambda: next(clip_ids),
    )
    await pipeline.async_setup()

    events: list[tuple[str, int]] = []
    call_count = 0
    first_started = asyncio.Event()
    release_first = asyncio.Event()

    async def handler(call) -> None:
        nonlocal call_count
        call_count += 1
        index = call_count
        events.append(("start", index))
        Path(call.data["filename"]).write_bytes(b"video")
        if index == 1:
            first_started.set()
            await release_first.wait()
        events.append(("end", index))

    hass.services.async_register("camera", "record", handler)
    _make_ffmpeg(monkeypatch)

    task1 = asyncio.create_task(pipeline.record("camera.front", 2))
    await first_started.wait()

    second_started = asyncio.Event()

    async def run_second() -> dict:
        second_started.set()
        return await pipeline.record("camera.front", 2)

    task2 = asyncio.create_task(run_second())
    await second_started.wait()

    assert call_count == 1
    release_first.set()

    result1, result2 = await asyncio.gather(task1, task2)

    assert result1["clip_id"] == "clip-1"
    assert result2["clip_id"] == "clip-2"
    assert events == [
        ("start", 1),
        ("end", 1),
        ("start", 2),
        ("end", 2),
    ]
    assert (tmp_path / "gifs" / "clip-1.gif").exists()
    assert (tmp_path / "gifs" / "clip-2.gif").exists()
    assert pipeline._camera_locks == {}


async def test_record_uses_injected_wall_clock_for_timestamps(
    hass, tmp_path: Path, monkeypatch
) -> None:
    clock = FakeClock()
    wall_times = iter([1_700_000_000.0, 1_700_000_010.0, 1_700_000_010.0])
    pipeline = _pipeline(
        hass,
        tmp_path,
        clock,
        uuid_factory=lambda: "clip-1",
        wall_clock=lambda: next(wall_times),
    )
    await pipeline.async_setup()
    _register_camera_record(hass, _write_clip)
    _make_ffmpeg(monkeypatch)

    await pipeline.record("camera.front")

    manifest = json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))
    entry = manifest["clip-1"]
    assert entry["created_at"] == 1_700_000_000.0
    assert entry["finished_at"] == 1_700_000_010.0
    assert isinstance(entry["created_at"], float)
    assert isinstance(entry["finished_at"], float)

    result = await pipeline.attach("camera.front", "doorbell")

    target = tmp_path / "gifs" / "front.doorbell.gif"
    assert result == {"attached": True, "gif_path": str(target)}
    assert target.read_bytes() == b"GIF"


@pytest.mark.parametrize("stable_duration", [0.0, -1.0])
async def test_record_returns_after_first_content_poll_when_stability_disabled(
    hass, tmp_path: Path, monkeypatch, stable_duration: float
) -> None:
    clock = FakeClock()
    pipeline = _pipeline(
        hass,
        tmp_path,
        clock,
        stable_duration=stable_duration,
        uuid_factory=lambda: "clip-1",
    )
    await pipeline.async_setup()
    _register_camera_record(hass, _write_clip)
    _make_ffmpeg(monkeypatch)

    result = await pipeline.record("camera.front", 2)

    assert result["status"] == "ready"
    assert clock.now == 0.0
    assert clock.delays == []


async def test_record_deletes_original_clip_and_uses_custom_clips_dir(
    hass, tmp_path: Path, monkeypatch
) -> None:
    clock = FakeClock()
    clips_dir = tmp_path / "originals"
    pipeline = VisionGIFsPipeline(
        hass,
        {
            **DEFAULT_OPTIONS,
            CONF_MEDIA_DIR: str(tmp_path / "media"),
            CONF_CLIPS_DIR: str(clips_dir),
            CONF_DELETE_CLIPS_AFTER_CONVERSION: True,
        },
        clock=clock,
        sleep=clock.sleep,
        uuid_factory=lambda: "clip-1",
    )
    await pipeline.async_setup()
    recorded = _register_camera_record(hass, _write_clip)
    _make_ffmpeg(monkeypatch)

    result = await pipeline.record("camera.front")

    clip_path = clips_dir / "clip-1.mp4"
    gif_path = tmp_path / "media" / "gifs" / "clip-1.gif"
    assert result == {
        "clip_id": "clip-1",
        "camera_entity": "camera.front",
        "gif_path": str(gif_path),
        "status": "ready",
    }
    assert recorded[0]["filename"] == str(clip_path)
    assert not clip_path.exists()
    assert gif_path.read_bytes() == b"GIF"
    manifest = json.loads(
        (tmp_path / "media" / "manifest.json").read_text(encoding="utf-8")
    )
    assert manifest["clip-1"]["clip_path"] is None
    assert manifest["clip-1"]["gif_path"] == str(gif_path)


async def test_record_delete_clip_failure_logs_warning_and_keeps_path(
    hass,
    tmp_path: Path,
    monkeypatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    clock = FakeClock()
    pipeline = VisionGIFsPipeline(
        hass,
        {
            **DEFAULT_OPTIONS,
            CONF_MEDIA_DIR: str(tmp_path),
            CONF_DELETE_CLIPS_AFTER_CONVERSION: True,
        },
        clock=clock,
        sleep=clock.sleep,
        uuid_factory=lambda: "clip-1",
    )
    await pipeline.async_setup()
    _register_camera_record(hass, _write_clip)
    _make_ffmpeg(monkeypatch)

    def failing_unlink(path: Path) -> None:
        raise OSError("permission denied")

    monkeypatch.setattr(
        "custom_components.vision_gifs.pipeline._unlink_file_sync", failing_unlink
    )

    with caplog.at_level(logging.WARNING):
        result = await pipeline.record("camera.front")

    clip_path = tmp_path / "clips" / "clip-1.mp4"
    assert result["status"] == "ready"
    assert clip_path.exists()
    assert "Could not delete original clip" in caplog.text
    manifest = json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["clip-1"]["clip_path"] == str(clip_path)


async def test_record_cleanup_logs_unlink_error_and_keeps_path(
    hass,
    tmp_path: Path,
    monkeypatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    clock = FakeClock()
    pipeline = _pipeline(hass, tmp_path, clock, uuid_factory=lambda: "clip-1")
    await pipeline.async_setup()
    tmp_dir = tmp_path / "gifs" / "clip-1.tmp.gif"
    tmp_dir.mkdir()

    async def fail(call) -> None:
        raise HomeAssistantError("camera offline")

    _register_camera_record(hass, fail)
    _make_ffmpeg(monkeypatch)

    with (
        caplog.at_level(logging.DEBUG),
        pytest.raises(HomeAssistantError, match="camera offline"),
    ):
        await pipeline.record("camera.front", 2)

    assert tmp_dir.is_dir()
    assert "Could not remove file" in caplog.text


async def test_record_runs_parallel_calls_for_different_cameras(
    hass, tmp_path: Path, monkeypatch
) -> None:
    clock = FakeClock()
    clip_ids = iter(["clip-front", "clip-back"])
    pipeline = _pipeline(
        hass,
        tmp_path,
        clock,
        uuid_factory=lambda: next(clip_ids),
    )
    await pipeline.async_setup()

    both_started = asyncio.Event()
    started: list[str] = []

    async def handler(call) -> None:
        started.append(call.data["entity_id"])
        Path(call.data["filename"]).write_bytes(b"video")
        if len(started) == 2:
            both_started.set()
        await both_started.wait()

    hass.services.async_register("camera", "record", handler)
    _make_ffmpeg(monkeypatch)

    results = await asyncio.gather(
        pipeline.record("camera.front", 2),
        pipeline.record("camera.back", 2),
    )

    assert sorted(result["clip_id"] for result in results) == [
        "clip-back",
        "clip-front",
    ]
    assert sorted(started) == ["camera.back", "camera.front"]
    assert (tmp_path / "gifs" / "clip-front.gif").exists()
    assert (tmp_path / "gifs" / "clip-back.gif").exists()
