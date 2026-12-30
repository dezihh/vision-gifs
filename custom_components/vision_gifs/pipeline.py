"""Async recording and GIF generation pipeline for Vision GIFs."""

from __future__ import annotations

import asyncio
import logging
import re
import time
import uuid
from collections.abc import Awaitable, Callable, Iterable, Mapping
from pathlib import Path
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError

from .config import DEFAULT_OPTIONS
from .const import (
    CONF_DURATION,
    CONF_FPS,
    CONF_MEDIA_DIR,
    CONF_WIDTH,
    FFMPEG_TIMEOUT,
    STABLE_DURATION,
    STABLE_INTERVAL,
    STABLE_TIMEOUT,
)
from .ffmpeg import FFmpegError, build_ffmpeg_args, run_ffmpeg
from .storage import ManifestStore

_LOGGER = logging.getLogger(__name__)
_CAMERA_ENTITY_RE = re.compile(r"^camera\.[a-z0-9_]+$")
ATTR_CAMERA_ENTITY = "camera_entity"
ATTR_FILENAME = "filename"
ATTR_ENTITY_ID = "entity_id"
MIN_DURATION = 2
MAX_DURATION = 120


def _file_size_sync(path: Path) -> int:
    """Return the current file size or 0 if the file is missing."""
    try:
        return path.stat().st_size
    except OSError:
        return 0


def _unlink_quiet(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        _LOGGER.debug("Could not remove file %s", path)


def _cleanup_paths(paths: Iterable[Path]) -> None:
    for path in paths:
        _unlink_quiet(path)


class VisionGIFsPipeline:
    """Coordinate recordings, GIF conversion and manifest updates."""

    def __init__(
        self,
        hass: HomeAssistant,
        options: Mapping[str, Any],
        *,
        poll_interval: float = STABLE_INTERVAL,
        stable_duration: float = STABLE_DURATION,
        stable_timeout: float = STABLE_TIMEOUT,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] | None = None,
        ffmpeg_timeout: float = FFMPEG_TIMEOUT,
        uuid_factory: Callable[[], str] | None = None,
    ) -> None:
        """Initialize the pipeline with effective integration options."""
        self.hass = hass
        self.options = {**DEFAULT_OPTIONS, **dict(options)}
        self.media_dir = Path(self.options[CONF_MEDIA_DIR])
        self.manifest_lock = asyncio.Lock()
        self.store = ManifestStore(
            hass, self.media_dir, manifest_lock=self.manifest_lock
        )
        self.ffmpeg_semaphore = asyncio.Semaphore(2)
        self._poll_interval = poll_interval
        self._stable_duration = stable_duration
        self._stable_timeout = stable_timeout
        self._clock = clock
        self._sleep = sleep or asyncio.sleep
        self._ffmpeg_timeout = ffmpeg_timeout
        self._uuid_factory = uuid_factory or (lambda: str(uuid.uuid4()))
        self._camera_locks: dict[str, asyncio.Lock] = {}
        self._active_tasks: set[asyncio.Task[Any]] = set()

    async def async_setup(self) -> None:
        """Create media directories and load the manifest."""
        await self.store.async_ensure_dirs()
        await self.store.async_load()

    async def async_shutdown(self) -> None:
        """Cancel all active record operations and wait for them to finish."""
        tasks = [task for task in self._active_tasks if not task.done()]
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self._active_tasks.clear()

    async def record(
        self,
        camera_entity: str,
        duration: int | None = None,
    ) -> dict[str, Any]:
        """Record a clip from a camera and convert it to a GIF."""
        self._validate_camera_entity(camera_entity)
        resolved_duration = self._resolve_duration(duration)
        task = asyncio.current_task()
        if task is not None:
            self._active_tasks.add(task)
        try:
            async with self._camera_lock(camera_entity):
                return await self._record(camera_entity, resolved_duration)
        finally:
            if task is not None:
                self._active_tasks.discard(task)

    def _camera_lock(self, camera_entity: str) -> asyncio.Lock:
        lock = self._camera_locks.get(camera_entity)
        if lock is None:
            lock = asyncio.Lock()
            self._camera_locks[camera_entity] = lock
        return lock

    def _validate_camera_entity(self, camera_entity: Any) -> None:
        if not isinstance(camera_entity, str) or not _CAMERA_ENTITY_RE.match(
            camera_entity
        ):
            raise ServiceValidationError(
                f"camera_entity must be a camera entity, got {camera_entity!r}"
            )

    def _resolve_duration(self, duration: Any) -> int:
        if duration is None:
            return int(self.options[CONF_DURATION])
        if (
            isinstance(duration, bool)
            or not isinstance(duration, int)
            or duration < MIN_DURATION
            or duration > MAX_DURATION
        ):
            raise ServiceValidationError(
                f"duration must be an integer between {MIN_DURATION} and "
                f"{MAX_DURATION}, got {duration!r}"
            )
        return duration

    async def _record(self, camera_entity: str, duration: int) -> dict[str, Any]:
        clip_id = self._uuid_factory()
        clip_path = self.store.clip_path(clip_id)
        gif_path = self.store.gif_path(clip_id)
        tmp_gif_path = gif_path.with_suffix(".tmp.gif")
        created_at = time.time()

        try:
            await self._async_record_clip(camera_entity, duration, clip_path)

            args = build_ffmpeg_args(
                clip_path,
                gif_path,
                duration,
                int(self.options[CONF_FPS]),
                int(self.options[CONF_WIDTH]),
            )
            try:
                async with self.ffmpeg_semaphore:
                    await run_ffmpeg(args, timeout=self._ffmpeg_timeout)
            except FFmpegError as err:
                raise HomeAssistantError(
                    f"Could not create GIF for {camera_entity}: {err}"
                ) from err

            entry = {
                "clip_id": clip_id,
                "camera_entity": camera_entity,
                "clip_path": str(clip_path),
                "gif_path": str(gif_path),
                "created_at": created_at,
                "finished_at": time.time(),
                "attached": False,
                "keyframe_stem": None,
            }
            try:
                await self.store.async_add(entry)
            except (OSError, ValueError) as err:
                raise HomeAssistantError(
                    f"Could not save manifest entry for {camera_entity}: {err}"
                ) from err

            return {
                "clip_id": clip_id,
                "camera_entity": camera_entity,
                "gif_path": str(gif_path),
                "status": "ready",
            }
        except BaseException:
            await self._async_cleanup_files(clip_path, tmp_gif_path, gif_path)
            raise

    async def _async_record_clip(
        self,
        camera_entity: str,
        duration: int,
        clip_path: Path,
    ) -> None:
        try:
            async with asyncio.timeout(duration + self._stable_timeout):
                await self.hass.services.async_call(
                    "camera",
                    "record",
                    {
                        ATTR_ENTITY_ID: camera_entity,
                        ATTR_FILENAME: str(clip_path),
                        CONF_DURATION: duration,
                    },
                    blocking=True,
                )
                await self._wait_for_stable_clip(clip_path)
        except TimeoutError as err:
            raise HomeAssistantError(
                f"Timed out waiting for a stable clip from {camera_entity}: {err}"
            ) from err
        except HomeAssistantError:
            raise
        except Exception as err:
            raise HomeAssistantError(
                f"Recording failed for {camera_entity}: {err}"
            ) from err

    async def _wait_for_stable_clip(self, clip_path: Path) -> None:
        deadline = self._clock() + self._stable_timeout
        last_size: int | None = None
        stable_since: float | None = None
        saw_content = False

        while True:
            size = await self.hass.async_add_executor_job(_file_size_sync, clip_path)
            now = self._clock()
            if size > 0:
                saw_content = True
                if last_size == size:
                    if (
                        stable_since is not None
                        and now - stable_since >= self._stable_duration
                    ):
                        return
                else:
                    last_size = size
                    stable_since = now
                    if self._stable_duration <= 0:
                        return
            else:
                last_size = None
                stable_since = None

            if now >= deadline:
                if saw_content:
                    raise TimeoutError(
                        f"Clip {clip_path} did not stabilize within "
                        f"{self._stable_timeout:.1f} seconds"
                    )
                raise TimeoutError(
                    f"Clip {clip_path} was not created or remained empty"
                )
            await self._sleep(self._poll_interval)

    async def _async_cleanup_files(self, *paths: Path) -> None:
        await self.hass.async_add_executor_job(_cleanup_paths, paths)
