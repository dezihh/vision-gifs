"""Config flow for the Vision GIFs integration."""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import callback

from .config import get_options, options_schema, validate_media_dir
from .const import (
    CONF_DURATION,
    CONF_FPS,
    CONF_MEDIA_DIR,
    CONF_RETENTION_DAYS,
    CONF_WIDTH,
    DOMAIN,
    NAME,
)


class VisionGIFsConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Vision GIFs."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the initial step."""
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()
        if self._async_current_entries():
            return self.async_abort(reason="already_configured")

        if user_input is not None:
            return self.async_create_entry(title=NAME, data={})

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema({}),
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> VisionGIFsOptionsFlow:
        """Create the options flow."""
        return VisionGIFsOptionsFlow()


def _passthrough(value: Any) -> Any:
    """Pass form input through so options_schema can validate it strictly."""
    return value


def _form_schema(values: dict[str, Any]) -> vol.Schema:
    """Return a permissive schema for displaying option defaults."""
    return vol.Schema(
        {
            vol.Required(CONF_MEDIA_DIR, default=values[CONF_MEDIA_DIR]): str,
            vol.Required(CONF_DURATION, default=values[CONF_DURATION]): _passthrough,
            vol.Required(CONF_FPS, default=values[CONF_FPS]): _passthrough,
            vol.Required(CONF_WIDTH, default=values[CONF_WIDTH]): _passthrough,
            vol.Required(
                CONF_RETENTION_DAYS, default=values[CONF_RETENTION_DAYS]
            ): _passthrough,
        }
    )


class VisionGIFsOptionsFlow(OptionsFlow):
    """Handle options for Vision GIFs."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Manage the integration options."""
        defaults = get_options(self.config_entry)
        errors: dict[str, str] = {}

        if user_input is not None:
            try:
                media_dir = await self.hass.async_add_executor_job(
                    validate_media_dir, user_input.get(CONF_MEDIA_DIR)
                )
            except ValueError:
                errors[CONF_MEDIA_DIR] = "invalid_media_dir"
            else:
                try:
                    validated = await self.hass.async_add_executor_job(
                        options_schema(defaults),
                        {**user_input, CONF_MEDIA_DIR: media_dir},
                    )
                except vol.Invalid as err:
                    field = next(
                        (str(part) for part in err.path if isinstance(part, str)),
                        "base",
                    )
                    errors[field] = "invalid_value"
                else:
                    return self.async_create_entry(title="", data=validated)

        values = {**defaults, **(user_input or {})}
        if not isinstance(values.get(CONF_MEDIA_DIR), str):
            values[CONF_MEDIA_DIR] = defaults[CONF_MEDIA_DIR]
        for key in (CONF_DURATION, CONF_FPS, CONF_WIDTH, CONF_RETENTION_DAYS):
            if not isinstance(values.get(key), int):
                values[key] = defaults[key]

        return self.async_show_form(
            step_id="init",
            data_schema=_form_schema(values),
            errors=errors,
        )
