"""Frontend card registration for Vision GIFs."""

from __future__ import annotations

import logging
from functools import partial
from pathlib import Path
from typing import Any

from homeassistant.components.frontend import (
    DATA_EXTRA_MODULE_URL,
    add_extra_js_url,
    remove_extra_js_url,
)
from homeassistant.components.http import StaticPathConfig
from homeassistant.const import EVENT_HOMEASSISTANT_STARTED
from homeassistant.core import Event, HomeAssistant, callback

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

CARD_URL = "/vision_gifs/frontend/vision-gallery-card.js"
CARD_FILE = Path(__file__).parent / "frontend" / "vision-gallery-card.js"
DATA_FRONTEND = f"{DOMAIN}_frontend"


@callback
def _add_extra_module_url(hass: HomeAssistant, state: dict[str, Any]) -> bool:
    """Load the card module if the frontend component is ready."""
    if DATA_EXTRA_MODULE_URL not in hass.data:
        return False
    add_extra_js_url(hass, CARD_URL)
    state["url_registered"] = True
    return True


@callback
def _register_when_started(
    hass: HomeAssistant, state: dict[str, Any], _event: Event | None = None
) -> None:
    """Retry frontend registration after Home Assistant finishes starting."""
    state["listener"] = None
    if not _add_extra_module_url(hass, state):
        _LOGGER.warning(
            "Vision GIFs gallery card could not be registered because the "
            "Home Assistant frontend is not loaded"
        )


async def async_register_frontend(hass: HomeAssistant) -> None:
    """Register the bundled gallery card and load it in the frontend."""
    state = hass.data.setdefault(
        DATA_FRONTEND,
        {
            "static_registered": False,
            "url_registered": False,
            "listener": None,
        },
    )
    if not state.get("static_registered"):
        await hass.http.async_register_static_paths(
            [
                StaticPathConfig(
                    CARD_URL,
                    str(CARD_FILE),
                    cache_headers=False,
                )
            ]
        )
        state["static_registered"] = True
    if state.get("url_registered"):
        return
    if _add_extra_module_url(hass, state):
        return
    _LOGGER.warning(
        "Home Assistant frontend is not ready yet; Vision GIFs will register "
        "the gallery card when Home Assistant starts"
    )
    if state.get("listener") is None:
        state["listener"] = hass.bus.async_listen_once(
            EVENT_HOMEASSISTANT_STARTED,
            partial(_register_when_started, hass, state),
        )


def unregister_frontend(hass: HomeAssistant) -> None:
    """Remove the bundled gallery card from the extra frontend modules."""
    state = hass.data.get(DATA_FRONTEND)
    if not state:
        return
    listener = state.get("listener")
    if listener is not None:
        listener()
        state["listener"] = None
    if state.get("url_registered"):
        remove_extra_js_url(hass, CARD_URL)
        state["url_registered"] = False
