"""The Vision GIFs integration."""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.exceptions import ConfigEntryNotReady, HomeAssistantError
from homeassistant.helpers.event import async_track_time_interval

from .config import get_options, validate_int
from .const import (
    CONF_CLIPS_DIR,
    CONF_DURATION,
    CONF_MEDIA_DIR,
    DOMAIN,
    MAX_DURATION,
    MIN_DURATION,
)
from .frontend import async_register_frontend, unregister_frontend
from .pipeline import (
    ATTR_CAMERA_ENTITY,
    ATTR_KEY_FRAME,
    VisionGIFsPipeline,
    validate_camera_entity,
)
from .storage import ManifestError

_LOGGER = logging.getLogger(__name__)
PLATFORMS: list[Platform] = [Platform.BUTTON]
SERVICE_RECORD = "record"
SERVICE_ATTACH = "attach"
SERVICE_CLEANUP = "cleanup"
RETENTION_INTERVAL = timedelta(hours=1)


def _identity(value: Any) -> Any:
    """Pass a value through so the pipeline can raise ServiceValidationError."""
    return value


SERVICE_RECORD_SCHEMA = vol.Schema(
    {
        vol.Optional(ATTR_CAMERA_ENTITY): _identity,
        vol.Optional(CONF_DURATION): vol.All(
            validate_int, vol.Range(min=MIN_DURATION, max=MAX_DURATION)
        ),
    }
)

SERVICE_ATTACH_SCHEMA = vol.Schema(
    {
        vol.Optional(ATTR_CAMERA_ENTITY): _identity,
        vol.Optional(ATTR_KEY_FRAME): _identity,
    }
)

SERVICE_CLEANUP_SCHEMA = vol.Schema({})


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Vision GIFs from a config entry."""
    options = await hass.async_add_executor_job(get_options, entry, hass)
    for key in (CONF_MEDIA_DIR, CONF_CLIPS_DIR):
        if not await hass.async_add_executor_job(
            hass.config.is_allowed_path, options[key]
        ):
            raise ConfigEntryNotReady(
                f"Configured {key} is not an allowed Home Assistant path: "
                f"{options[key]}"
            )
    pipeline = VisionGIFsPipeline(hass, options)
    try:
        await pipeline.async_setup()
    except (OSError, ManifestError) as err:
        raise ConfigEntryNotReady(
            f"Could not initialize Vision GIFs media directory: {err}"
        ) from err

    runtime: dict[str, Any] = {
        "pipeline": pipeline,
        "remove_timer": None,
    }
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = runtime
    platforms_loaded = False
    try:
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
        platforms_loaded = True

        await async_register_frontend(hass)

        async def _async_run_retention(_now: Any = None) -> None:
            try:
                await pipeline.cleanup()
            except HomeAssistantError as err:
                _LOGGER.warning("Retention cleanup failed: %s", err)

        runtime["remove_timer"] = async_track_time_interval(
            hass, _async_run_retention, RETENTION_INTERVAL
        )
        _async_register_services(hass, pipeline)
        entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    except BaseException:
        if platforms_loaded:
            await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
        await _async_cleanup_entry(hass, entry.entry_id, runtime)
        raise
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a Vision GIFs config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        runtime = hass.data.get(DOMAIN, {}).get(entry.entry_id)
        await _async_cleanup_entry(hass, entry.entry_id, runtime)
    return unload_ok


async def _async_cleanup_entry(
    hass: HomeAssistant,
    entry_id: str,
    runtime: dict[str, Any] | None,
) -> None:
    """Tear down runtime state and global side effects for one entry."""
    hass.data.get(DOMAIN, {}).pop(entry_id, None)
    if runtime is not None:
        remove_timer = runtime.get("remove_timer")
        if remove_timer is not None:
            remove_timer()
    for service in (SERVICE_RECORD, SERVICE_ATTACH, SERVICE_CLEANUP):
        if hass.services.has_service(DOMAIN, service):
            hass.services.async_remove(DOMAIN, service)
    if runtime is not None:
        await runtime["pipeline"].async_shutdown()
    unregister_frontend(hass)


def _async_register_services(hass: HomeAssistant, pipeline: VisionGIFsPipeline) -> None:
    async def _async_handle_record(call: ServiceCall) -> dict[str, Any]:
        camera_entity = validate_camera_entity(call.data.get(ATTR_CAMERA_ENTITY))
        return await pipeline.record(
            camera_entity,
            call.data.get(CONF_DURATION),
        )

    async def _async_handle_attach(call: ServiceCall) -> dict[str, Any]:
        camera_entity = validate_camera_entity(call.data.get(ATTR_CAMERA_ENTITY))
        return await pipeline.attach(
            camera_entity,
            call.data.get(ATTR_KEY_FRAME),
        )

    async def _async_handle_cleanup(call: ServiceCall) -> dict[str, Any]:
        return await pipeline.cleanup()

    # Home Assistant's schema stub expects probatio; voluptuous is accepted.
    hass.services.async_register(
        DOMAIN,
        SERVICE_RECORD,
        _async_handle_record,
        schema=SERVICE_RECORD_SCHEMA,  # type: ignore[arg-type]
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_ATTACH,
        _async_handle_attach,
        schema=SERVICE_ATTACH_SCHEMA,  # type: ignore[arg-type]
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_CLEANUP,
        _async_handle_cleanup,
        schema=SERVICE_CLEANUP_SCHEMA,  # type: ignore[arg-type]
        supports_response=SupportsResponse.OPTIONAL,
    )


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload the config entry when its options change."""
    await hass.config_entries.async_reload(entry.entry_id)
