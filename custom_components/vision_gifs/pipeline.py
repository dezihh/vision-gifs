"""Async recording and GIF generation pipeline for Vision GIFs."""

from __future__ import annotations

import asyncio
import logging
import os
import re
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Iterable, Mapping
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError

from .config import DEFAULT_OPTIONS, resolve_clips_dir, safe_keyframe_stem
from .const import (
    ATTACH_WINDOW,
    CONF_CLIPS_DIR,
    CONF_DELETE_CLIPS_AFTER_CONVERSION,
    CONF_DURATION,
    CONF_FPS,
    CONF_MEDIA_DIR,
    CONF_RETENTION_DAYS,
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
ATTR_KEY_FRAME = "key_frame"
ATTR_FILENAME = "filename"
ATTR_ENTITY_ID = "entity_id"
MIN_DURATION = 2
MAX_DURATION = 120


def _resolve_keyframe_target_sync(gifs_dir: Path, stem: str) -> Path | None:
    """Resolve a key frame target and verify it stays in the GIF directory."""
    gifs_root = gifs_dir.resolve()
    target = (gifs_dir / f"{stem}.gif").resolve()
    if not target.is_relative_to(gifs_root) or target.parent != gifs_root:
        return None
    return target


def _resolve_gif_source_sync(source: Path, gifs_dir: Path) -> Path:
    """Validate that a source path is a GIF inside the GIF directory."""
    gifs_root = gifs_dir.resolve()
    resolved_source = source.resolve()
    if (
        not resolved_source.is_relative_to(gifs_root)
        or resolved_source.suffix.lower() != ".gif"
    ):
        raise OSError(f"Source escapes the GIF directory or is not a GIF: {source}")
    return resolved_source


def _ensure_gif_source_exists_sync(source: Path, gifs_dir: Path) -> None:
    """Ensure a GIF source exists inside the GIF directory."""
    resolved_source = _resolve_gif_source_sync(source, gifs_dir)
    if not resolved_source.exists():
        raise OSError(f"GIF source does not exist: {source}")


def _attach_rename_sync(source: Path, target: Path, gifs_dir: Path) -> None:
    """Rename a GIF into its key frame target after path checks."""
    gifs_root = gifs_dir.resolve()
    resolved_source = _resolve_gif_source_sync(source, gifs_dir)
    resolved_target = target.resolve()
    if (
        not resolved_target.is_relative_to(gifs_root)
        or resolved_target.parent != gifs_root
    ):
        raise OSError(f"Target escapes the GIF directory: {target}")
    if resolved_source == resolved_target:
        return
    if resolved_source.exists():
        os.replace(resolved_source, resolved_target)
    elif not resolved_target.exists():
        raise OSError(f"Neither {source} nor {target} exists for GIF attach")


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


def _unlink_file_sync(path: Path) -> None:
    path.unlink(missing_ok=True)


class _CameraLock:
    """Per-camera lock with the number of active and waiting holders."""

    __slots__ = ("lock", "users")

    def __init__(self) -> None:
        self.lock = asyncio.Lock()
        self.users = 0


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
        wall_clock: Callable[[], float] = time.time,
    ) -> None:
        """Initialize the pipeline with effective integration options."""
        self.hass = hass
        self.options = {**DEFAULT_OPTIONS, **dict(options)}
        self.media_dir = Path(self.options[CONF_MEDIA_DIR])
        clips_dir = Path(
            resolve_clips_dir(self.media_dir, self.options.get(CONF_CLIPS_DIR))
        )
        self.manifest_lock = asyncio.Lock()
        self.store = ManifestStore(
            hass,
            self.media_dir,
            clips_dir=clips_dir,
            manifest_lock=self.manifest_lock,
        )
        self.ffmpeg_semaphore = asyncio.Semaphore(2)
        self._attach_lock = asyncio.Lock()
        self._wall_clock = wall_clock
        self._poll_interval = poll_interval
        self._stable_duration = stable_duration
        self._stable_timeout = stable_timeout
        self._clock = clock
        self._sleep = sleep or asyncio.sleep
        self._ffmpeg_timeout = ffmpeg_timeout
        self._uuid_factory = uuid_factory or (lambda: str(uuid.uuid4()))
        self._camera_locks: dict[str, _CameraLock] = {}
        self._active_tasks: set[asyncio.Task[Any]] = set()

    async def async_setup(self) -> None:
        """Create media directories and load the manifest."""
        await self.store.async_ensure_dirs()
        await self.store.async_load()

    async def async_shutdown(self) -> None:
        """Cancel all active record, attach, and cleanup tasks and wait for them."""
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

    @asynccontextmanager
    async def _camera_lock(self, camera_entity: str) -> AsyncIterator[None]:
        entry = self._camera_locks.get(camera_entity)
        if entry is None:
            entry = _CameraLock()
            self._camera_locks[camera_entity] = entry
        entry.users += 1
        try:
            async with entry.lock:
                yield
        finally:
            entry.users -= 1
            if entry.users == 0 and self._camera_locks.get(camera_entity) is entry:
                del self._camera_locks[camera_entity]

    def _validate_camera_entity(self, camera_entity: Any) -> None:
        if not isinstance(camera_entity, str) or not _CAMERA_ENTITY_RE.match(
            camera_entity
        ):
            raise ServiceValidationError(
                f"camera_entity must be a camera entity, got {camera_entity!r}"
            )

    async def _async_resolve_keyframe(
        self, camera_entity: str, key_frame: Any
    ) -> tuple[str, Path] | None:
        """Return the validated key frame stem and its target GIF path."""
        if key_frame is None:
            return None
        try:
            stem = safe_keyframe_stem(key_frame)
        except ValueError as err:
            raise ServiceValidationError(str(err)) from err
        slug = camera_entity.removeprefix("camera.")
        target = await self.hass.async_add_executor_job(
            _resolve_keyframe_target_sync, self.store.gifs_dir, f"{slug}.{stem}"
        )
        if target is None:
            raise ServiceValidationError(
                f"key_frame target escapes the GIF directory: {key_frame!r}"
            )
        return stem, target

    async def attach(
        self,
        camera_entity: Any,
        key_frame: Any = None,
    ) -> dict[str, Any]:
        """Attach the newest eligible GIF of a camera to a key frame name."""
        self._validate_camera_entity(camera_entity)
        task = asyncio.current_task()
        if task is not None:
            self._active_tasks.add(task)
        try:
            async with self._attach_lock:
                resolved_keyframe = await self._async_resolve_keyframe(
                    camera_entity, key_frame
                )
                entries = await self.store.async_list()

                if resolved_keyframe is not None:
                    stem = resolved_keyframe[0]
                    for entry in entries:
                        if (
                            entry.get("attached") is True
                            and entry.get("camera_entity") == camera_entity
                            and entry.get("keyframe_stem") == stem
                        ):
                            return {
                                "attached": True,
                                "gif_path": entry.get("gif_path"),
                            }

                candidate = self._select_attach_candidate(entries, camera_entity)
                if candidate is None:
                    return {"attached": False, "gif_path": None}

                if resolved_keyframe is None:
                    source = Path(candidate["gif_path"])
                    try:
                        await self.hass.async_add_executor_job(
                            _ensure_gif_source_exists_sync,
                            source,
                            self.store.gifs_dir,
                        )
                    except OSError as err:
                        raise HomeAssistantError(
                            f"Could not attach GIF for {camera_entity}: {err}"
                        ) from err
                    updated = await self._async_update_manifest(
                        camera_entity, candidate["clip_id"], attached=True
                    )
                    return {"attached": True, "gif_path": updated.get("gif_path")}

                stem, target = resolved_keyframe
                source = Path(candidate["gif_path"])
                try:
                    await self.hass.async_add_executor_job(
                        _attach_rename_sync, source, target, self.store.gifs_dir
                    )
                except OSError as err:
                    raise HomeAssistantError(
                        f"Could not attach GIF for {camera_entity}: {err}"
                    ) from err
                updated = await self._async_update_manifest(
                    camera_entity,
                    candidate["clip_id"],
                    attached=True,
                    keyframe_stem=stem,
                    gif_path=str(target),
                )
                return {"attached": True, "gif_path": str(updated["gif_path"])}
        finally:
            if task is not None:
                self._active_tasks.discard(task)

    async def _async_update_manifest(
        self,
        camera_entity: str,
        clip_id: str,
        **changes: Any,
    ) -> dict[str, Any]:
        try:
            return await self.store.async_update(clip_id, **changes)
        except Exception as err:
            raise HomeAssistantError(
                f"Could not update manifest for {camera_entity}: {err}"
            ) from err

    def _select_attach_candidate(
        self,
        entries: list[dict[str, Any]],
        camera_entity: str,
    ) -> dict[str, Any] | None:
        now_ts = self._wall_clock()
        best: dict[str, Any] | None = None
        best_finished: float | None = None
        for entry in entries:
            if entry.get("attached") is not False:
                continue
            if entry.get("camera_entity") != camera_entity:
                continue
            finished_at = entry.get("finished_at")
            if isinstance(finished_at, bool) or not isinstance(
                finished_at, (int, float)
            ):
                continue
            age = now_ts - finished_at
            if age < 0 or age > ATTACH_WINDOW:
                continue
            if best_finished is None or finished_at > best_finished:
                best = entry
                best_finished = float(finished_at)
        return best

    async def cleanup(self, now_ts: float | None = None) -> dict[str, Any]:
        """Run retention cleanup using the configured retention period."""
        retention_days = int(self.options[CONF_RETENTION_DAYS])
        task = asyncio.current_task()
        if task is not None:
            self._active_tasks.add(task)
        try:
            try:
                removed = await self.store.cleanup_expired(retention_days, now_ts)
            except OSError as err:
                raise HomeAssistantError(
                    f"Could not clean up expired GIFs: {err}"
                ) from err
            return {"removed": removed}
        finally:
            if task is not None:
                self._active_tasks.discard(task)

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
        created_at = self._wall_clock()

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

            manifest_clip_path: str | None = str(clip_path)
            if self.options.get(CONF_DELETE_CLIPS_AFTER_CONVERSION):
                try:
                    await self.hass.async_add_executor_job(_unlink_file_sync, clip_path)
                except OSError as err:
                    _LOGGER.warning(
                        "Could not delete original clip %s: %s", clip_path, err
                    )
                else:
                    manifest_clip_path = None

            entry = {
                "clip_id": clip_id,
                "camera_entity": camera_entity,
                "clip_path": manifest_clip_path,
                "gif_path": str(gif_path),
                "created_at": created_at,
                "finished_at": self._wall_clock(),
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
