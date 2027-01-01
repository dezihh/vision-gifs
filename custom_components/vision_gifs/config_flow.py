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
from homeassistant.helpers import selector

from .config import (
    get_options,
    options_schema,
    validate_cameras,
    validate_clips_dir,
    validate_media_dir,
)
from .const import (
    CONF_CAMERAS,
    CONF_CLIPS_DIR,
    CONF_DELETE_CLIPS_AFTER_CONVERSION,
    CONF_DURATION,
    CONF_FPS,
    CONF_MEDIA_DIR,
    CONF_RETENTION_DAYS,
    CONF_WIDTH,
    DOMAIN,
    MAX_DURATION,
    MAX_FPS,
    MAX_RETENTION_DAYS,
    MAX_WIDTH,
    MIN_DURATION,
    MIN_FPS,
    MIN_RETENTION_DAYS,
    MIN_WIDTH,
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
            # Home Assistant's schema stub expects probatio; voluptuous is accepted.
            data_schema=vol.Schema({}),  # type: ignore[arg-type]
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> VisionGIFsOptionsFlow:
        """Create the options flow."""
        return VisionGIFsOptionsFlow()


_NUMERIC_FIELDS = (CONF_DURATION, CONF_FPS, CONF_WIDTH, CONF_RETENTION_DAYS)
_NUMBER_RANGES: dict[str, tuple[int, int]] = {
    CONF_DURATION: (MIN_DURATION, MAX_DURATION),
    CONF_FPS: (MIN_FPS, MAX_FPS),
    CONF_WIDTH: (MIN_WIDTH, MAX_WIDTH),
    CONF_RETENTION_DAYS: (MIN_RETENTION_DAYS, MAX_RETENTION_DAYS),
}


class _FormNumberSelector(selector.NumberSelector):
    """Number selector that only describes the field to the frontend.

    The flow manager validates the form schema before the step handler runs.
    Strict validation stays in ``options_schema`` so invalid input keeps the
    per-field ``invalid_value`` error path instead of aborting schema
    validation.
    """

    def __call__(self, data: Any) -> Any:
        """Return the raw value for validation in the step handler."""
        return data


def _number_selector(field: str) -> _FormNumberSelector:
    """Return a frontend-serializable number selector for an options field."""
    minimum, maximum = _NUMBER_RANGES[field]
    return _FormNumberSelector(
        selector.NumberSelectorConfig(
            mode=selector.NumberSelectorMode.BOX,
            min=minimum,
            max=maximum,
            step=1,
        )
    )


class _FormEntitySelector(selector.EntitySelector):
    """Entity selector that only describes the field to the frontend.

    Mirrors ``_FormNumberSelector`` so strict camera validation stays in
    ``options_schema`` and invalid input keeps the per-field error path.
    """

    def __call__(self, data: Any) -> Any:
        """Return the raw value for validation in the step handler."""
        return data


def _camera_selector() -> _FormEntitySelector:
    """Return a frontend-serializable multi-select camera selector."""
    return _FormEntitySelector(
        selector.EntitySelectorConfig(domain="camera", multiple=True)
    )


class _FormBooleanSelector(selector.BooleanSelector):
    """Boolean selector that only describes the field to the frontend."""

    def __call__(self, data: Any) -> Any:
        """Return the raw value for strict validation in the options schema."""
        return data


def _form_schema(values: dict[str, Any]) -> vol.Schema:
    """Return a frontend-serializable schema for displaying option defaults."""
    schema: dict[Any, Any] = {
        vol.Required(CONF_MEDIA_DIR, default=values[CONF_MEDIA_DIR]): str,
        vol.Required(CONF_CLIPS_DIR, default=values[CONF_CLIPS_DIR]): str,
        vol.Required(
            CONF_DELETE_CLIPS_AFTER_CONVERSION,
            default=values[CONF_DELETE_CLIPS_AFTER_CONVERSION],
        ): _FormBooleanSelector(),
        vol.Optional(CONF_CAMERAS, default=values[CONF_CAMERAS]): _camera_selector(),
    }
    for field in _NUMERIC_FIELDS:
        schema[vol.Required(field, default=values[field])] = _number_selector(field)
    return vol.Schema(schema)


def _normalize_number_values(user_input: dict[str, Any]) -> dict[str, Any]:
    """Convert integral floats from the UI selector to ints for options_schema."""
    normalized = dict(user_input)
    for key in _NUMERIC_FIELDS:
        value = normalized.get(key)
        if isinstance(value, float) and value.is_integer():
            normalized[key] = int(value)
    return normalized


class VisionGIFsOptionsFlow(OptionsFlow):
    """Handle options for Vision GIFs."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Manage the integration options."""
        defaults = await self.hass.async_add_executor_job(
            get_options, self.config_entry, self.hass
        )
        errors: dict[str, str] = {}
        normalized_input = (
            _normalize_number_values(user_input) if user_input is not None else {}
        )

        if user_input is not None:
            validated_dirs: dict[str, str] = {}
            for field, validator in (
                (CONF_MEDIA_DIR, validate_media_dir),
                (CONF_CLIPS_DIR, validate_clips_dir),
            ):
                raw_value = (
                    user_input[field] if field in user_input else defaults.get(field)
                )
                try:
                    validated_dirs[field] = await self.hass.async_add_executor_job(
                        validator, raw_value, self.hass
                    )
                except ValueError:
                    errors[field] = f"invalid_{field}"
            if not errors:
                try:
                    validated = await self.hass.async_add_executor_job(
                        options_schema(defaults),
                        {**normalized_input, **validated_dirs},
                    )
                except vol.Invalid as err:
                    field = next(
                        (str(part) for part in err.path if isinstance(part, str)),
                        "base",
                    )
                    error_key = {
                        CONF_CAMERAS: "invalid_cameras",
                        CONF_MEDIA_DIR: "invalid_media_dir",
                        CONF_CLIPS_DIR: "invalid_clips_dir",
                    }.get(field, "invalid_value")
                    errors[field] = error_key
                else:
                    return self.async_create_entry(title="", data=validated)

        values = {**defaults, **normalized_input}
        for key in (CONF_MEDIA_DIR, CONF_CLIPS_DIR):
            if not isinstance(values.get(key), str):
                values[key] = defaults[key]
        if not isinstance(values.get(CONF_DELETE_CLIPS_AFTER_CONVERSION), bool):
            values[CONF_DELETE_CLIPS_AFTER_CONVERSION] = defaults[
                CONF_DELETE_CLIPS_AFTER_CONVERSION
            ]
        for key in _NUMERIC_FIELDS:
            value = values.get(key)
            if isinstance(value, bool) or not isinstance(value, int):
                values[key] = defaults[key]
        try:
            values[CONF_CAMERAS] = validate_cameras(values.get(CONF_CAMERAS))
        except ValueError:
            values[CONF_CAMERAS] = defaults[CONF_CAMERAS]

        return self.async_show_form(
            step_id="init",
            # Home Assistant's schema stub expects probatio; voluptuous is accepted.
            data_schema=_form_schema(values),  # type: ignore[arg-type]
            errors=errors,
        )
