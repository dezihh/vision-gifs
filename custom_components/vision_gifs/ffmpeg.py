"""FFmpeg helpers for the Vision GIFs integration."""

from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import Sequence
from pathlib import Path

from .const import FFMPEG_TIMEOUT

_LOGGER = logging.getLogger(__name__)
_STDERR_LOG_LIMIT = 500


class FFmpegError(Exception):
    """Raised when ffmpeg cannot produce a GIF."""


class FFmpegTimeoutError(FFmpegError):
    """Raised when ffmpeg exceeds the configured timeout."""


def build_ffmpeg_args(
    video_path: str | Path,
    gif_path: str | Path,
    duration: float,
    fps: int,
    width: int,
) -> list[str]:
    """Build the ffmpeg command line for converting a clip to a GIF."""
    video_filter = (
        f"fps={fps},scale={width}:-1:flags=lanczos,"
        "split[s0][s1];[s0]palettegen[p];[s1][p]paletteuse"
    )
    return [
        "ffmpeg",
        "-y",
        "-loglevel",
        "error",
        "-t",
        f"{duration:.2f}",
        "-i",
        str(video_path),
        "-vf",
        video_filter,
        "-loop",
        "0",
        "-an",
        str(gif_path),
    ]


def _tmp_gif_path(gif_path: Path) -> Path:
    """Return the temporary output path used while ffmpeg is running."""
    return gif_path.with_suffix(".tmp.gif")


def _unlink_quiet(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        _LOGGER.debug("Could not remove temporary file %s", path)


async def _cleanup_tmp(path: Path) -> None:
    await asyncio.to_thread(_unlink_quiet, path)


def _decode_stderr(stderr: bytes | None) -> str:
    if not stderr:
        return ""
    return stderr.decode("utf-8", "ignore")


async def run_ffmpeg(
    args: Sequence[str],
    timeout: float = FFMPEG_TIMEOUT,
) -> Path:
    """Run ffmpeg, writing to a temporary GIF and atomically replacing the target."""
    if not args:
        raise FFmpegError("ffmpeg arguments must not be empty")

    final_path = Path(args[-1])
    tmp_path = _tmp_gif_path(final_path)
    argv = [*args[:-1], str(tmp_path)]

    try:
        proc = await asyncio.create_subprocess_exec(
            *argv,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except OSError as err:
        await _cleanup_tmp(tmp_path)
        raise FFmpegError(f"could not start ffmpeg: {err}") from err

    try:
        _, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except TimeoutError as err:
        proc.kill()
        await proc.communicate()
        await _cleanup_tmp(tmp_path)
        raise FFmpegTimeoutError(f"ffmpeg timed out after {timeout} seconds") from err
    except asyncio.CancelledError:
        proc.terminate()
        try:
            await asyncio.wait_for(proc.communicate(), timeout=1)
        except TimeoutError:
            proc.kill()
            await proc.communicate()
        await asyncio.shield(_cleanup_tmp(tmp_path))
        raise
    except BaseException:
        proc.kill()
        await proc.communicate()
        await _cleanup_tmp(tmp_path)
        raise

    if proc.returncode != 0:
        stderr_tail = _decode_stderr(stderr)[-_STDERR_LOG_LIMIT:]
        _LOGGER.error(
            "ffmpeg failed with exit code %s: %s", proc.returncode, stderr_tail
        )
        await _cleanup_tmp(tmp_path)
        raise FFmpegError(
            f"ffmpeg failed with exit code {proc.returncode}: {stderr_tail}"
        )

    exists = await asyncio.to_thread(tmp_path.exists)
    if not exists:
        await _cleanup_tmp(tmp_path)
        raise FFmpegError("ffmpeg produced no output file")

    try:
        await asyncio.to_thread(os.replace, tmp_path, final_path)
    except OSError as err:
        await _cleanup_tmp(tmp_path)
        raise FFmpegError(f"could not move ffmpeg output to {final_path}") from err

    return final_path
