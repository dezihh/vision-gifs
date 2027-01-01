"""Button platform for Vision GIFs."""

from __future__ import annotations

from typing import Any

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .config import get_options
from .const import CONF_CAMERAS, DOMAIN
from .pipeline import ATTR_CAMERA_ENTITY, VisionGIFsPipeline


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up one record button per configured camera."""
    pipeline: VisionGIFsPipeline = hass.data[DOMAIN][entry.entry_id]["pipeline"]
    options = await hass.async_add_executor_job(get_options, entry, hass)
    cameras = options[CONF_CAMERAS]
    async_add_entities(
        VisionGIFsRecordButton(entry, pipeline, camera) for camera in cameras
    )


class VisionGIFsRecordButton(ButtonEntity):
    """Record a clip from one configured camera using default options."""

    _attr_has_entity_name = True
    _attr_translation_key = "record"

    def __init__(
        self,
        entry: ConfigEntry,
        pipeline: VisionGIFsPipeline,
        camera_entity: str,
    ) -> None:
        """Initialize the record button for a camera."""
        self._pipeline = pipeline
        self._camera_entity = camera_entity
        camera_slug = camera_entity.removeprefix("camera.")
        self._attr_unique_id = f"{entry.entry_id}_record_{camera_slug}"
        self._attr_translation_placeholders = {"camera": camera_slug}

    @property
    def camera_entity(self) -> str:
        """Return the camera entity recorded by this button."""
        return self._camera_entity

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the configured camera entity as a state attribute."""
        return {ATTR_CAMERA_ENTITY: self._camera_entity}

    async def async_press(self) -> None:
        """Record a clip with the configured default duration.

        Errors propagate unchanged, matching the ``vision_gifs.record`` service
        handler so callers see the same HomeAssistantError or
        ServiceValidationError.
        """
        await self._pipeline.record(self._camera_entity)
