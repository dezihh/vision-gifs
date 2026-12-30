"""Manifest storage and retention cleanup for the Vision GIFs integration."""

from __future__ import annotations

import asyncio
import copy
import json
import logging
import os
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from homeassistant.core import HomeAssistant

from .const import (
    CLIPS_DIRNAME,
    GIFS_DIRNAME,
    MANIFEST_FILENAME,
)

_LOGGER = logging.getLogger(__name__)
_ALLOWED_SUFFIXES = frozenset({".mp4", ".gif"})
_SECONDS_PER_DAY = 86400


class ManifestError(Exception):
    """Raised when the manifest file cannot be read or parsed."""


class ManifestStore:
    """Store clip entries in memory and persist them to manifest.json."""

    def __init__(
        self,
        hass: HomeAssistant,
        media_dir: str | Path,
        *,
        manifest_lock: asyncio.Lock | None = None,
    ) -> None:
        """Initialize the store for the given media directory."""
        self.hass = hass
        self.media_dir = Path(media_dir)
        self.clips_dir = self.media_dir / CLIPS_DIRNAME
        self.gifs_dir = self.media_dir / GIFS_DIRNAME
        self.manifest_path = self.media_dir / MANIFEST_FILENAME
        self.manifest_lock = manifest_lock or asyncio.Lock()
        self._entries: dict[str, dict[str, Any]] = {}

    @property
    def managed_root(self) -> Path:
        """Return the resolved media root used for containment checks."""
        return self.media_dir.resolve()

    def ensure_dirs(self) -> None:
        """Create the media, clips and gifs directories."""
        self.media_dir.mkdir(parents=True, exist_ok=True)
        self.clips_dir.mkdir(parents=True, exist_ok=True)
        self.gifs_dir.mkdir(parents=True, exist_ok=True)

    async def async_ensure_dirs(self) -> None:
        """Create required directories in the executor."""
        await self.hass.async_add_executor_job(self.ensure_dirs)

    def clip_path(self, clip_id: str) -> Path:
        """Return the canonical clip path for a clip id."""
        return self.clips_dir / f"{clip_id}.mp4"

    def gif_path(self, clip_id: str) -> Path:
        """Return the canonical GIF path for a clip id."""
        return self.gifs_dir / f"{clip_id}.gif"

    def load_sync(self) -> dict[str, dict[str, Any]]:
        """Read the manifest from disk synchronously."""
        try:
            with open(self.manifest_path, encoding="utf-8") as handle:
                data = json.load(handle)
        except FileNotFoundError:
            return {}
        except (OSError, ValueError) as err:
            raise ManifestError(
                f"Could not read manifest {self.manifest_path}: {err}"
            ) from err
        if not isinstance(data, dict):
            raise ManifestError("Manifest must be a JSON object")
        entries: dict[str, dict[str, Any]] = {}
        for clip_id, entry in data.items():
            if not isinstance(clip_id, str) or not isinstance(entry, dict):
                raise ManifestError("Manifest entries must be objects keyed by clip id")
            if not _is_valid_stored_entry(entry):
                _LOGGER.warning("Skipping malformed manifest entry %s", clip_id)
                continue
            entries[clip_id] = entry
        return entries

    def save_sync(self) -> None:
        """Write the manifest atomically using a temporary file and os.replace."""
        self.media_dir.mkdir(parents=True, exist_ok=True)
        tmp_path = self.manifest_path.with_name(f"{self.manifest_path.name}.tmp")
        try:
            with open(tmp_path, "w", encoding="utf-8") as handle:
                json.dump(self._entries, handle, indent=2, sort_keys=True)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp_path, self.manifest_path)
        except OSError:
            _unlink_quiet(tmp_path)
            raise

    async def async_load(self) -> None:
        """Load the manifest in the executor."""
        async with self.manifest_lock:
            self._entries = await self.hass.async_add_executor_job(self.load_sync)

    async def async_save(self) -> None:
        """Persist the manifest in the executor."""
        async with self.manifest_lock:
            await self._async_save_locked()

    async def _async_save_locked(self) -> None:
        await self.hass.async_add_executor_job(self.save_sync)

    async def async_add(self, entry: Mapping[str, Any]) -> dict[str, Any]:
        """Add a manifest entry for a clip."""
        clip_id = entry.get("clip_id")
        if not isinstance(clip_id, str) or not clip_id:
            raise ValueError("Manifest entry requires a non-empty 'clip_id'")
        stored = _normalize_entry(entry)
        async with self.manifest_lock:
            if clip_id in self._entries:
                raise ValueError(f"Manifest entry already exists: {clip_id}")
            self._entries[clip_id] = stored
            try:
                await self._async_save_locked()
            except Exception:
                self._entries.pop(clip_id, None)
                raise
        return copy.deepcopy(stored)

    async def async_update(
        self,
        clip_id: str,
        updates: Mapping[str, Any] | None = None,
        **changes: Any,
    ) -> dict[str, Any]:
        """Update an existing manifest entry."""
        merged = dict(updates or {})
        merged.update(changes)
        if "clip_id" in merged and merged["clip_id"] != clip_id:
            raise ValueError("clip_id must not be changed")
        async with self.manifest_lock:
            if clip_id not in self._entries:
                raise KeyError(clip_id)
            previous = copy.deepcopy(self._entries[clip_id])
            updated = {**previous, **_normalize_entry(merged)}
            updated["clip_id"] = clip_id
            self._entries[clip_id] = updated
            try:
                await self._async_save_locked()
            except Exception:
                self._entries[clip_id] = previous
                raise
        return copy.deepcopy(updated)

    async def async_remove(self, clip_id: str) -> bool:
        """Remove a manifest entry and persist the manifest."""
        async with self.manifest_lock:
            previous = self._entries.pop(clip_id, None)
            if previous is None:
                return False
            try:
                await self._async_save_locked()
            except Exception:
                self._entries[clip_id] = previous
                raise
        return True

    async def async_get(self, clip_id: str) -> dict[str, Any] | None:
        """Return a copy of a single manifest entry."""
        async with self.manifest_lock:
            entry = self._entries.get(clip_id)
            return copy.deepcopy(entry) if entry is not None else None

    async def async_list(self) -> list[dict[str, Any]]:
        """Return copies of all manifest entries."""
        async with self.manifest_lock:
            return [copy.deepcopy(entry) for entry in self._entries.values()]

    def _managed_path(self, raw_path: Any) -> Path | None:
        if not isinstance(raw_path, str) or not raw_path:
            return None
        candidate = Path(raw_path)
        if not candidate.is_absolute():
            return None
        try:
            resolved = candidate.resolve()
        except OSError, RuntimeError:
            return None
        if resolved.suffix.lower() not in _ALLOWED_SUFFIXES:
            return None
        if not resolved.is_relative_to(self.managed_root):
            return None
        return resolved

    def _remove_entry_files(self, entry: Mapping[str, Any]) -> None:
        for key in ("clip_path", "gif_path"):
            resolved = self._managed_path(entry.get(key))
            if resolved is None:
                continue
            try:
                resolved.unlink(missing_ok=True)
            except OSError as err:
                _LOGGER.warning("Could not delete %s: %s", resolved, err)

    def cleanup_expired_sync(
        self,
        retention_days: int,
        now_ts: float | None = None,
    ) -> int:
        """Delete expired unattached entries and their files synchronously."""
        now = time.time() if now_ts is None else now_ts
        cutoff = now - retention_days * _SECONDS_PER_DAY
        expired_ids: list[str] = []
        for clip_id, entry in self._entries.items():
            if entry.get("attached") is True:
                continue
            finished_at = entry.get("finished_at")
            if isinstance(finished_at, bool) or not isinstance(
                finished_at, (int, float)
            ):
                continue
            if finished_at >= cutoff:
                continue
            expired_ids.append(clip_id)
        if not expired_ids:
            return 0
        removed_entries = {
            clip_id: self._entries.pop(clip_id)
            for clip_id in expired_ids
            if clip_id in self._entries
        }
        try:
            self.save_sync()
        except Exception:
            self._entries.update(removed_entries)
            raise
        for entry in removed_entries.values():
            self._remove_entry_files(entry)
        return len(expired_ids)

    async def cleanup_expired(
        self,
        retention_days: int,
        now_ts: float | None = None,
    ) -> int:
        """Delete expired unattached entries and their files in the executor."""
        async with self.manifest_lock:
            return await self.hass.async_add_executor_job(
                self.cleanup_expired_sync, retention_days, now_ts
            )


def _is_valid_stored_entry(entry: Mapping[str, Any]) -> bool:
    for key in ("clip_id", "gif_path"):
        value = entry.get(key)
        if not isinstance(value, str) or not value:
            return False
    return True


def _normalize_entry(entry: Mapping[str, Any]) -> dict[str, Any]:
    normalized = dict(entry)
    for key in ("clip_path", "gif_path"):
        if isinstance(normalized.get(key), Path):
            normalized[key] = str(normalized[key])
    return normalized


def _unlink_quiet(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass
