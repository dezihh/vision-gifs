"""Configuration helpers for the Vision GIFs integration."""

from __future__ import annotations

import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry

from .const import (
    CONF_DURATION,
    CONF_FPS,
    CONF_MEDIA_DIR,
    CONF_RETENTION_DAYS,
    CONF_WIDTH,
    DEFAULT_DURATION,
    DEFAULT_FPS,
    DEFAULT_MEDIA_DIR,
    DEFAULT_RETENTION_DAYS,
    DEFAULT_WIDTH,
)

DEFAULT_OPTIONS: dict[str, Any] = {
    CONF_MEDIA_DIR: DEFAULT_MEDIA_DIR,
    CONF_DURATION: DEFAULT_DURATION,
    CONF_FPS: DEFAULT_FPS,
    CONF_WIDTH: DEFAULT_WIDTH,
    CONF_RETENTION_DAYS: DEFAULT_RETENTION_DAYS,
}

_FORBIDDEN_MEDIA_DIRS = (Path("/etc"), Path("/config"))
_KEYFRAME_STEM_RE = re.compile(r"^[\w.-]+$")


def validate_media_dir(raw: Any) -> str:
    """Validate and normalize a configured media directory."""
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("media_dir must be a non-empty string")
    candidate = raw.strip()
    path = Path(candidate)
    if not path.is_absolute():
        raise ValueError("media_dir must be an absolute path")
    if ".." in path.parts:
        raise ValueError("media_dir must not contain '..' segments")
    resolved = path.resolve()
    if resolved == Path("/") or any(
        resolved.is_relative_to(forbidden) for forbidden in _FORBIDDEN_MEDIA_DIRS
    ):
        raise ValueError(f"media_dir {resolved} is not allowed")
    return str(resolved)


def validate_int(value: Any) -> int:
    """Validate that a value is an integer without coercing floats or strings."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise vol.Invalid("expected integer")
    return value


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


def options_schema(defaults: Mapping[str, Any]) -> vol.Schema:
    """Return the voluptuous schema for integration options."""
    return vol.Schema(
        {
            vol.Required(
                CONF_MEDIA_DIR,
                default=defaults.get(CONF_MEDIA_DIR, DEFAULT_MEDIA_DIR),
            ): _media_dir_field,
            vol.Required(
                CONF_DURATION,
                default=defaults.get(CONF_DURATION, DEFAULT_DURATION),
            ): vol.All(validate_int, vol.Range(min=2, max=120)),
            vol.Required(
                CONF_FPS,
                default=defaults.get(CONF_FPS, DEFAULT_FPS),
            ): vol.All(validate_int, vol.Range(min=1, max=15)),
            vol.Required(
                CONF_WIDTH,
                default=defaults.get(CONF_WIDTH, DEFAULT_WIDTH),
            ): vol.All(validate_int, vol.Range(min=160, max=1920)),
            vol.Required(
                CONF_RETENTION_DAYS,
                default=defaults.get(CONF_RETENTION_DAYS, DEFAULT_RETENTION_DAYS),
            ): vol.All(validate_int, vol.Range(min=1, max=90)),
        }
    )


def get_options(entry: ConfigEntry) -> dict[str, Any]:
    """Return effective options for a config entry."""
    return {**DEFAULT_OPTIONS, **dict(entry.options)}
