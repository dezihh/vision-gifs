"""Tests for setting up and unloading Vision GIFs."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntryState
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.vision_gifs.const import CONF_MEDIA_DIR, DOMAIN


async def test_setup_and_unload_entry(hass, tmp_path) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Vision GIFs",
        data={},
        options={CONF_MEDIA_DIR: str(tmp_path)},
    )
    entry.add_to_hass(hass)

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    assert entry.entry_id in hass.data[DOMAIN]

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.NOT_LOADED
    assert entry.entry_id not in hass.data[DOMAIN]


async def test_setup_retries_when_media_dir_cannot_be_created(hass, tmp_path) -> None:
    blocker = tmp_path / "not-a-directory"
    blocker.write_bytes(b"file")
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Vision GIFs",
        data={},
        options={CONF_MEDIA_DIR: str(blocker)},
    )
    entry.add_to_hass(hass)

    assert not await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_RETRY
