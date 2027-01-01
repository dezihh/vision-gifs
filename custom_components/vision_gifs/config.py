"""Configuration helpers for the Vision GIFs integration."""

from __future__ import annotations

import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import (
    CAMERA_ENTITY_RE,
    CLIPS_DIRNAME,
    CONF_CAMERAS,
    CONF_CLIPS_DIR,
    CONF_DELETE_CLIPS_AFTER_CONVERSION,
    CONF_DURATION,
    CONF_FPS,
    CONF_MEDIA_DIR,
    CONF_RETENTION_DAYS,
    CONF_WIDTH,
    DEFAULT_CAMERAS,
    DEFAULT_CLIPS_DIR,
    DEFAULT_DELETE_CLIPS_AFTER_CONVERSION,
    DEFAULT_DURATION,
    DEFAULT_FPS,
    DEFAULT_MEDIA_DIR,
    DEFAULT_RETENTION_DAYS,
    DEFAULT_WIDTH,
    MAX_DURATION,
    MAX_FPS,
    MAX_RETENTION_DAYS,
    MAX_WIDTH,
    MIN_DURATION,
    MIN_FPS,
    MIN_RETENTION_DAYS,
    MIN_WIDTH,
)

DEFAULT_OPTIONS: dict[str, Any] = {
    CONF_MEDIA_DIR: DEFAULT_MEDIA_DIR,
    CONF_CLIPS_DIR: DEFAULT_CLIPS_DIR,
    CONF_DELETE_CLIPS_AFTER_CONVERSION: DEFAULT_DELETE_CLIPS_AFTER_CONVERSION,
    CONF_DURATION: DEFAULT_DURATION,
    CONF_FPS: DEFAULT_FPS,
    CONF_WIDTH: DEFAULT_WIDTH,
    CONF_RETENTION_DAYS: DEFAULT_RETENTION_DAYS,
    CONF_CAMERAS: list(DEFAULT_CAMERAS),
}

_FORBIDDEN_MEDIA_DIRS = (Path("/etc"), Path("/config"))
_KEYFRAME_STEM_RE = re.compile(r"^[\w.-]+$")


def _validate_directory(
    raw: Any,
    name: str,
    hass: HomeAssistant | None = None,
) -> str:
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError(f"{name} must be a non-empty string")
    candidate = raw.strip()
    path = Path(candidate)
    if not path.is_absolute():
        raise ValueError(f"{name} must be an absolute path")
    if ".." in path.parts:
        raise ValueError(f"{name} must not contain '..' segments")
    resolved = path.resolve()
    if resolved == Path("/") or any(
        resolved.is_relative_to(forbidden) for forbidden in _FORBIDDEN_MEDIA_DIRS
    ):
        raise ValueError(f"{name} {resolved} is not allowed")
    if hass is not None and not hass.config.is_allowed_path(str(resolved)):
        raise ValueError(f"{name} {resolved} is not an allowed Home Assistant path")
    return str(resolved)


def validate_media_dir(raw: Any, hass: HomeAssistant | None = None) -> str:
    """Validate and normalize a configured media directory.

    When ``hass`` is provided, also check Home Assistant's path allowlist.
    Call this from the executor when ``hass`` is provided because the allowlist
    check performs blocking filesystem access.
    """
    return _validate_directory(raw, "media_dir", hass)


def validate_clips_dir(raw: Any, hass: HomeAssistant | None = None) -> str:
    """Validate and normalize a configured clips directory.

    When ``hass`` is provided, also check Home Assistant's path allowlist.
    """
    return _validate_directory(raw, "clips_dir", hass)


def validate_bool(value: Any) -> bool:
    """Validate that a value is a boolean without coercing other types."""
    if not isinstance(value, bool):
        raise vol.Invalid("expected boolean")
    return value


def validate_int(value: Any) -> int:
    """Validate that a value is an integer without coercing floats or strings."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise vol.Invalid("expected integer")
    return value


def validate_cameras(raw: Any) -> list[str]:
    """Validate a configured list of camera entity IDs."""
    if not isinstance(raw, list):
        raise ValueError("cameras must be a list of camera entity IDs")
    cameras: list[str] = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, str) or not item or not CAMERA_ENTITY_RE.match(item):
            raise ValueError(f"Invalid camera entity: {item!r}")
        if item in seen:
            raise ValueError(f"Duplicate camera entity: {item!r}")
        seen.add(item)
        cameras.append(item)
    return cameras


def safe_keyframe_stem(key_frame: str) -> str:
    """Derive a safe file stem from a key_frame value."""
    if not isinstance(key_frame, str):
        raise ValueError("key_frame must be a string")
    name = Path(key_frame).name
    stem = Path(name).stem
    if not stem or stem in {".", ".."} or not _KEYFRAME_STEM_RE.match(stem):
        raise ValueError(f"Invalid key_frame: {key_frame!r}")
    return stem


def _media_dir_field(value: Any) -> str:
    try:
        return validate_media_dir(value)
    except ValueError as err:
        raise vol.Invalid("invalid_media_dir") from err


def _clips_dir_field(value: Any) -> str:
    try:
        return validate_clips_dir(value)
    except ValueError as err:
        raise vol.Invalid("invalid_clips_dir") from err


def _cameras_field(value: Any) -> list[str]:
    try:
        return validate_cameras(value)
    except ValueError as err:
        raise vol.Invalid("invalid_cameras") from err


def resolve_clips_dir(media_dir: Any, clips_dir: Any) -> str:
    """Return the configured clips directory or the default below media_dir."""
    if isinstance(clips_dir, str) and clips_dir.strip():
        return clips_dir
    return str(Path(str(media_dir)) / CLIPS_DIRNAME)


def options_schema(defaults: Mapping[str, Any]) -> vol.Schema:
    """Return the voluptuous schema for integration options."""
    media_dir_default = defaults.get(CONF_MEDIA_DIR, DEFAULT_MEDIA_DIR)
    clips_dir_default = resolve_clips_dir(
        media_dir_default, defaults.get(CONF_CLIPS_DIR)
    )
    return vol.Schema(
        {
            vol.Required(
                CONF_MEDIA_DIR,
                default=media_dir_default,
            ): _media_dir_field,
            vol.Required(
                CONF_CLIPS_DIR,
                default=clips_dir_default,
            ): _clips_dir_field,
            vol.Required(
                CONF_DELETE_CLIPS_AFTER_CONVERSION,
                default=defaults.get(
                    CONF_DELETE_CLIPS_AFTER_CONVERSION,
                    DEFAULT_DELETE_CLIPS_AFTER_CONVERSION,
                ),
            ): validate_bool,
            vol.Required(
                CONF_DURATION,
                default=defaults.get(CONF_DURATION, DEFAULT_DURATION),
            ): vol.All(validate_int, vol.Range(min=MIN_DURATION, max=MAX_DURATION)),
            vol.Required(
                CONF_FPS,
                default=defaults.get(CONF_FPS, DEFAULT_FPS),
            ): vol.All(validate_int, vol.Range(min=MIN_FPS, max=MAX_FPS)),
            vol.Required(
                CONF_WIDTH,
                default=defaults.get(CONF_WIDTH, DEFAULT_WIDTH),
            ): vol.All(validate_int, vol.Range(min=MIN_WIDTH, max=MAX_WIDTH)),
            vol.Required(
                CONF_RETENTION_DAYS,
                default=defaults.get(CONF_RETENTION_DAYS, DEFAULT_RETENTION_DAYS),
            ): vol.All(
                validate_int,
                vol.Range(min=MIN_RETENTION_DAYS, max=MAX_RETENTION_DAYS),
            ),
            vol.Optional(
                CONF_CAMERAS,
                default=defaults.get(CONF_CAMERAS, DEFAULT_CAMERAS),
            ): _cameras_field,
        }
    )


def get_options(
    entry: ConfigEntry,
    hass: HomeAssistant | None = None,
) -> dict[str, Any]:
    """Return effective options for a config entry.

    Stored directory options are validated and fall back to the defaults when
    malformed or outside the allowed paths. Pass ``hass`` from the executor to
    enforce Home Assistant's path allowlist.
    """
    options = {**DEFAULT_OPTIONS, **dict(entry.options)}
    try:
        media_dir = validate_media_dir(options.get(CONF_MEDIA_DIR), hass)
    except ValueError:
        media_dir = DEFAULT_MEDIA_DIR
    options[CONF_MEDIA_DIR] = media_dir

    raw_clips_dir = options.get(CONF_CLIPS_DIR)
    if isinstance(raw_clips_dir, str) and raw_clips_dir.strip():
        try:
            clips_dir = validate_clips_dir(raw_clips_dir, hass)
        except ValueError:
            clips_dir = resolve_clips_dir(media_dir, None)
    else:
        clips_dir = resolve_clips_dir(media_dir, None)
    options[CONF_CLIPS_DIR] = clips_dir

    try:
        options[CONF_CAMERAS] = validate_cameras(options.get(CONF_CAMERAS))
    except ValueError:
        options[CONF_CAMERAS] = list(DEFAULT_CAMERAS)

    for key, default, minimum, maximum in (
        (CONF_DURATION, DEFAULT_DURATION, MIN_DURATION, MAX_DURATION),
        (CONF_FPS, DEFAULT_FPS, MIN_FPS, MAX_FPS),
        (CONF_WIDTH, DEFAULT_WIDTH, MIN_WIDTH, MAX_WIDTH),
        (
            CONF_RETENTION_DAYS,
            DEFAULT_RETENTION_DAYS,
            MIN_RETENTION_DAYS,
            MAX_RETENTION_DAYS,
        ),
    ):
        value = options.get(key)
        if (
            isinstance(value, bool)
            or not isinstance(value, int)
            or not minimum <= value <= maximum
        ):
            options[key] = default
    return options
