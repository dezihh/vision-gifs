"""Tests for bundling the gallery card into the frontend."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

from homeassistant.components.frontend import DATA_EXTRA_MODULE_URL
from homeassistant.const import EVENT_HOMEASSISTANT_STARTED
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.vision_gifs.const import CONF_MEDIA_DIR, DOMAIN
from custom_components.vision_gifs.frontend import (
    CARD_FILE,
    CARD_URL,
    DATA_FRONTEND,
    async_register_frontend,
    unregister_frontend,
)


class _FakeUrls:
    """Minimal UrlManager replacement for unit tests."""

    def __init__(self) -> None:
        self.urls: set[str] = set()

    def add(self, url: str) -> None:
        self.urls.add(url)

    def remove(self, url: str) -> None:
        self.urls.remove(url)


async def test_register_frontend_serves_and_loads_card(hass, monkeypatch) -> None:
    registrar = AsyncMock()
    monkeypatch.setattr(
        hass,
        "http",
        SimpleNamespace(async_register_static_paths=registrar),
        raising=False,
    )
    urls = _FakeUrls()
    hass.data[DATA_EXTRA_MODULE_URL] = urls

    await async_register_frontend(hass)
    await async_register_frontend(hass)

    registrar.assert_awaited_once()
    config = registrar.await_args.args[0][0]
    assert config.url_path == CARD_URL
    assert config.path == str(CARD_FILE)
    assert config.cache_headers is False
    assert CARD_FILE.is_file()
    assert urls.urls == {CARD_URL}
    assert hass.data[DATA_FRONTEND] == {
        "static_registered": True,
        "url_registered": True,
        "listener": None,
    }

    unregister_frontend(hass)
    unregister_frontend(hass)

    assert urls.urls == set()
    assert hass.data[DATA_FRONTEND]["url_registered"] is False


async def test_register_frontend_without_loaded_frontend_retries_on_start(
    hass, monkeypatch
) -> None:
    registrar = AsyncMock()
    monkeypatch.setattr(
        hass,
        "http",
        SimpleNamespace(async_register_static_paths=registrar),
        raising=False,
    )
    hass.data.pop(DATA_EXTRA_MODULE_URL, None)

    await async_register_frontend(hass)

    registrar.assert_awaited_once()
    assert hass.data[DATA_FRONTEND]["static_registered"] is True
    assert hass.data[DATA_FRONTEND]["url_registered"] is False
    assert hass.data[DATA_FRONTEND]["listener"] is not None

    urls = _FakeUrls()
    hass.data[DATA_EXTRA_MODULE_URL] = urls
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STARTED)
    await hass.async_block_till_done()

    assert urls.urls == {CARD_URL}
    assert hass.data[DATA_FRONTEND]["url_registered"] is True
    assert hass.data[DATA_FRONTEND]["listener"] is None

    unregister_frontend(hass)
    assert urls.urls == set()


async def test_register_frontend_warns_when_frontend_missing_at_start(
    hass, monkeypatch, caplog
) -> None:
    registrar = AsyncMock()
    monkeypatch.setattr(
        hass,
        "http",
        SimpleNamespace(async_register_static_paths=registrar),
        raising=False,
    )
    hass.data.pop(DATA_EXTRA_MODULE_URL, None)

    await async_register_frontend(hass)
    with caplog.at_level("WARNING"):
        hass.bus.async_fire(EVENT_HOMEASSISTANT_STARTED)
        await hass.async_block_till_done()

    assert "could not be registered" in caplog.text
    assert hass.data[DATA_FRONTEND]["listener"] is None
    assert hass.data[DATA_FRONTEND]["url_registered"] is False
    unregister_frontend(hass)


async def test_setup_and_unload_entry_register_and_remove_card_url(
    hass, tmp_path
) -> None:
    urls = _FakeUrls()
    hass.data[DATA_EXTRA_MODULE_URL] = urls
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Vision GIFs",
        data={},
        options={CONF_MEDIA_DIR: str(tmp_path)},
    )
    entry.add_to_hass(hass)

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert urls.urls == {CARD_URL}
    assert hass.data[DATA_FRONTEND]["url_registered"] is True

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert urls.urls == set()

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert urls.urls == {CARD_URL}

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert urls.urls == set()


def test_unregister_frontend_without_state_is_noop(hass) -> None:
    hass.data.pop(DATA_FRONTEND, None)
    unregister_frontend(hass)
