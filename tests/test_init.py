"""Tests for setting up and unloading Vision GIFs."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntryState
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.vision_gifs import SERVICE_RECORD
from custom_components.vision_gifs.const import (
    CONF_DURATION,
    CONF_MEDIA_DIR,
    CONF_RETENTION_DAYS,
    DOMAIN,
)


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


async def test_setup_retries_when_manifest_is_corrupt(hass, tmp_path) -> None:
    (tmp_path / "manifest.json").write_text("{not json", encoding="utf-8")
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Vision GIFs",
        data={},
        options={CONF_MEDIA_DIR: str(tmp_path)},
    )
    entry.add_to_hass(hass)

    assert not await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_RETRY
    assert DOMAIN not in hass.data or entry.entry_id not in hass.data[DOMAIN]
    assert not hass.services.has_service(DOMAIN, SERVICE_RECORD)


async def test_options_update_reloads_entry(hass, tmp_path) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Vision GIFs",
        data={},
        options={CONF_MEDIA_DIR: str(tmp_path)},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            CONF_MEDIA_DIR: str(tmp_path),
            CONF_DURATION: 20,
            CONF_RETENTION_DAYS: 3,
        },
    )
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.state is ConfigEntryState.LOADED
    assert entry.options[CONF_DURATION] == 20
    assert entry.options[CONF_RETENTION_DAYS] == 3
    assert hass.services.has_service(DOMAIN, SERVICE_RECORD)
    assert await hass.config_entries.async_unload(entry.entry_id)
