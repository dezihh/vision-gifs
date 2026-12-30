"""Tests for the ffmpeg helper module."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path

import pytest

from custom_components.vision_gifs import ffmpeg as ffmpeg_module
from custom_components.vision_gifs.ffmpeg import (
    FFmpegError,
    FFmpegTimeoutError,
    build_ffmpeg_args,
    run_ffmpeg,
)


class FakeProcess:
    """Minimal subprocess double for ffmpeg tests."""

    def __init__(
        self,
        *,
        returncode: int = 0,
        stderr: bytes = b"",
        hang: bool = False,
    ) -> None:
        self.returncode = returncode
        self.stderr = stderr
        self.hang = hang
        self.produce_output = True
        self.output_path: str | None = None
        self.kill_calls = 0
        self.terminate_calls = 0
        self.communicate_calls = 0
        self.started = asyncio.Event()
        self._released = asyncio.Event()

    def kill(self) -> None:
        self.kill_calls += 1
        self._released.set()

    def terminate(self) -> None:
        self.terminate_calls += 1
        self._released.set()

    async def communicate(self) -> tuple[bytes, bytes]:
        self.communicate_calls += 1
        self.started.set()
        if self.hang and not self._released.is_set():
            await self._released.wait()
        if self.output_path is not None:
            Path(self.output_path).write_bytes(b"GIF")
        return b"", self.stderr


def _patch_exec(monkeypatch: pytest.MonkeyPatch, proc: FakeProcess) -> list:
    calls: list = []

    async def fake_exec(*args, **kwargs):
        calls.append((args, kwargs))
        if proc.produce_output:
            proc.output_path = args[-1]
        return proc

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)
    return calls


def test_build_ffmpeg_args() -> None:
    args = build_ffmpeg_args(
        video_path=Path("/media/vision_gifs/clips/clip-1.mp4"),
        gif_path=Path("/media/vision_gifs/gifs/clip-1.gif"),
        duration=15,
        fps=2,
        width=640,
    )

    assert args == [
        "ffmpeg",
        "-y",
        "-loglevel",
        "error",
        "-t",
        "15.00",
        "-i",
        "/media/vision_gifs/clips/clip-1.mp4",
        "-vf",
        (
            "fps=2,scale=640:-1:flags=lanczos,"
            "split[s0][s1];[s0]palettegen[p];[s1][p]paletteuse"
        ),
        "-loop",
        "0",
        "-an",
        "/media/vision_gifs/gifs/clip-1.gif",
    ]


async def test_run_ffmpeg_success_replaces_target_atomically(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"video")
    gif = tmp_path / "clip.gif"
    args = build_ffmpeg_args(clip, gif, 3.5, 4, 320)
    proc = FakeProcess()
    calls = _patch_exec(monkeypatch, proc)

    result = await run_ffmpeg(args)

    assert result == gif
    assert gif.read_bytes() == b"GIF"
    assert not (tmp_path / "clip.tmp.gif").exists()
    exec_args, exec_kwargs = calls[0]
    assert exec_args[-1] == str(tmp_path / "clip.tmp.gif")
    assert exec_args[0] == "ffmpeg"
    assert "shell" not in exec_kwargs
    assert exec_kwargs["stdout"] == asyncio.subprocess.PIPE
    assert exec_kwargs["stderr"] == asyncio.subprocess.PIPE


async def test_run_ffmpeg_nonzero_exit_logs_stderr_tail_and_cleans_tmp(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    gif = tmp_path / "clip.gif"
    args = build_ffmpeg_args(tmp_path / "clip.mp4", gif, 15, 2, 640)
    stderr = b"A" * 600 + b"TAIL"
    proc = FakeProcess(returncode=1, stderr=stderr)
    _patch_exec(monkeypatch, proc)

    with (
        caplog.at_level(logging.ERROR),
        pytest.raises(FFmpegError) as excinfo,
    ):
        await run_ffmpeg(args)

    assert "TAIL" in caplog.text
    assert "A" * 496 + "TAIL" in caplog.text
    assert "A" * 500 not in caplog.text
    assert "TAIL" in str(excinfo.value)
    assert not gif.exists()
    assert not (tmp_path / "clip.tmp.gif").exists()


async def test_run_ffmpeg_timeout_kills_process_and_cleans_tmp(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    gif = tmp_path / "clip.gif"
    args = build_ffmpeg_args(tmp_path / "clip.mp4", gif, 15, 2, 640)
    proc = FakeProcess(hang=True)
    _patch_exec(monkeypatch, proc)

    with pytest.raises(FFmpegTimeoutError):
        await run_ffmpeg(args, timeout=0.01)

    assert proc.kill_calls == 1
    assert proc.communicate_calls == 2
    assert not gif.exists()
    assert not (tmp_path / "clip.tmp.gif").exists()


async def test_run_ffmpeg_missing_output_raises(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    gif = tmp_path / "clip.gif"
    args = build_ffmpeg_args(tmp_path / "clip.mp4", gif, 15, 2, 640)
    proc = FakeProcess()
    proc.produce_output = False
    _patch_exec(monkeypatch, proc)

    with pytest.raises(FFmpegError, match="no output"):
        await run_ffmpeg(args)


class FailingProcess(FakeProcess):
    """Process double whose first communicate call fails unexpectedly."""

    def __init__(self) -> None:
        super().__init__()
        self._first = True

    async def communicate(self) -> tuple[bytes, bytes]:
        if self._first:
            self._first = False
            raise RuntimeError("broken pipe")
        return b"", b""


async def test_run_ffmpeg_unexpected_error_kills_process_and_cleans_tmp(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    gif = tmp_path / "clip.gif"
    args = build_ffmpeg_args(tmp_path / "clip.mp4", gif, 15, 2, 640)
    proc = FailingProcess()
    _patch_exec(monkeypatch, proc)

    with pytest.raises(RuntimeError, match="broken pipe"):
        await run_ffmpeg(args)

    assert proc.kill_calls == 1
    assert not gif.exists()
    assert not (tmp_path / "clip.tmp.gif").exists()


async def test_run_ffmpeg_cancellation_terminates_and_cleans_tmp(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    gif = tmp_path / "clip.gif"
    args = build_ffmpeg_args(tmp_path / "clip.mp4", gif, 15, 2, 640)
    proc = FakeProcess(hang=True)
    _patch_exec(monkeypatch, proc)

    task = asyncio.create_task(run_ffmpeg(args, timeout=5))
    await proc.started.wait()
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task

    assert proc.terminate_calls == 1
    assert not gif.exists()
    assert not (tmp_path / "clip.tmp.gif").exists()


async def test_run_ffmpeg_replace_failure_cleans_tmp(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    gif = tmp_path / "clip.gif"
    args = build_ffmpeg_args(tmp_path / "clip.mp4", gif, 15, 2, 640)
    proc = FakeProcess()
    _patch_exec(monkeypatch, proc)

    def failing_replace(src, dst):
        raise OSError("replace failed")

    monkeypatch.setattr(ffmpeg_module.os, "replace", failing_replace)

    with pytest.raises(FFmpegError, match="could not move"):
        await run_ffmpeg(args)

    assert not gif.exists()
    assert not (tmp_path / "clip.tmp.gif").exists()


async def test_run_ffmpeg_empty_args_raises() -> None:
    with pytest.raises(FFmpegError):
        await run_ffmpeg([])


async def test_run_ffmpeg_nonzero_exit_without_stderr(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    gif = tmp_path / "clip.gif"
    args = build_ffmpeg_args(tmp_path / "clip.mp4", gif, 15, 2, 640)
    proc = FakeProcess(returncode=2)
    _patch_exec(monkeypatch, proc)

    with pytest.raises(FFmpegError, match="exit code 2"):
        await run_ffmpeg(args)

    assert not gif.exists()
    assert not (tmp_path / "clip.tmp.gif").exists()


class StubbornProcess(FakeProcess):
    """Process double that ignores terminate until it is killed."""

    def __init__(self) -> None:
        super().__init__(hang=True)
        self._calls = 0

    def terminate(self) -> None:
        self.terminate_calls += 1

    async def communicate(self) -> tuple[bytes, bytes]:
        self._calls += 1
        self.communicate_calls += 1
        if self._calls == 1:
            self.started.set()
            await asyncio.Event().wait()
        if self._calls == 2:
            raise TimeoutError
        return b"", b""


async def test_run_ffmpeg_cancellation_kills_when_terminate_ignored(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    gif = tmp_path / "clip.gif"
    args = build_ffmpeg_args(tmp_path / "clip.mp4", gif, 15, 2, 640)
    proc = StubbornProcess()
    _patch_exec(monkeypatch, proc)

    task = asyncio.create_task(run_ffmpeg(args, timeout=5))
    await proc.started.wait()
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task

    assert proc.terminate_calls == 1
    assert proc.kill_calls == 1
    assert not gif.exists()
    assert not (tmp_path / "clip.tmp.gif").exists()


async def test_run_ffmpeg_missing_binary_raises_ffmpeg_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    gif = tmp_path / "clip.gif"
    args = build_ffmpeg_args(tmp_path / "clip.mp4", gif, 15, 2, 640)
    tmp_path.joinpath("clip.tmp.gif").write_bytes(b"stale")

    async def missing_exec(*args, **kwargs):
        raise FileNotFoundError("ffmpeg")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", missing_exec)

    with pytest.raises(FFmpegError, match="could not start ffmpeg") as excinfo:
        await run_ffmpeg(args)

    assert isinstance(excinfo.value.__cause__, FileNotFoundError)
    assert not gif.exists()
    assert not (tmp_path / "clip.tmp.gif").exists()


async def test_run_ffmpeg_missing_binary_logs_tmp_cleanup_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    gif = tmp_path / "clip.gif"
    args = build_ffmpeg_args(tmp_path / "clip.mp4", gif, 15, 2, 640)
    tmp_dir = tmp_path / "clip.tmp.gif"
    tmp_dir.mkdir()

    async def missing_exec(*args, **kwargs):
        raise FileNotFoundError("ffmpeg")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", missing_exec)

    with (
        caplog.at_level(logging.DEBUG),
        pytest.raises(FFmpegError, match="could not start ffmpeg"),
    ):
        await run_ffmpeg(args)

    assert tmp_dir.is_dir()
    assert "Could not remove temporary file" in caplog.text
