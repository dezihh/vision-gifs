"""The Vision GIFs integration."""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.exceptions import ConfigEntryNotReady

from .config import get_options
from .const import CONF_DURATION, DOMAIN
from .pipeline import ATTR_CAMERA_ENTITY, VisionGIFsPipeline
from .storage import ManifestError

PLATFORMS: list[Platform] = []
SERVICE_RECORD = "record"


def _identity(value: Any) -> Any:
    """Pass a value through so the pipeline can raise ServiceValidationError."""
    return value


SERVICE_RECORD_SCHEMA = vol.Schema(
    {
        vol.Optional(ATTR_CAMERA_ENTITY): _identity,
        vol.Optional(CONF_DURATION): vol.All(
            vol.Coerce(int), vol.Range(min=2, max=120)
        ),
    }
)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Vision GIFs from a config entry."""
    pipeline = VisionGIFsPipeline(hass, get_options(entry))
    try:
        await pipeline.async_setup()
    except (OSError, ManifestError) as err:
        raise ConfigEntryNotReady(
            f"Could not initialize Vision GIFs media directory: {err}"
        ) from err

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = {"pipeline": pipeline}
    _async_register_services(hass, pipeline)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a Vision GIFs config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        runtime = hass.data.get(DOMAIN, {}).pop(entry.entry_id, None)
        if hass.services.has_service(DOMAIN, SERVICE_RECORD):
            hass.services.async_remove(DOMAIN, SERVICE_RECORD)
        if runtime is not None:
            await runtime["pipeline"].async_shutdown()
    return unload_ok


def _async_register_services(hass: HomeAssistant, pipeline: VisionGIFsPipeline) -> None:
    async def _async_handle_record(call: ServiceCall) -> dict[str, Any]:
        return await pipeline.record(
            call.data.get(ATTR_CAMERA_ENTITY),
            call.data.get(CONF_DURATION),
        )

    hass.services.async_register(
        DOMAIN,
        SERVICE_RECORD,
        _async_handle_record,
        schema=SERVICE_RECORD_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload the config entry when its options change."""
    await hass.config_entries.async_reload(entry.entry_id)
