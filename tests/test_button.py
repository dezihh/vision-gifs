"""Tests for the Vision GIFs record button platform."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
from homeassistant.components.button import DATA_COMPONENT as BUTTON_COMPONENT
from homeassistant.config_entries import ConfigEntryState
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.vision_gifs.const import (
    CONF_CAMERAS,
    CONF_DURATION,
    CONF_FPS,
    CONF_MEDIA_DIR,
    CONF_RETENTION_DAYS,
    CONF_WIDTH,
    DOMAIN,
    NAME,
)


class FakeProcess:
    """Minimal subprocess double for ffmpeg."""

    def __init__(self) -> None:
        self.returncode = 0
        self.stderr = b""
        self.output_path: str | None = None

    def kill(self) -> None:
        pass

    def terminate(self) -> None:
        pass

    async def communicate(self) -> tuple[bytes, bytes]:
        assert self.output_path is not None
        Path(self.output_path).write_bytes(b"GIF")
        return b"", self.stderr


def _patch_ffmpeg(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_exec(*args, **kwargs):
        proc = FakeProcess()
        proc.output_path = args[-1]
        return proc

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)


def _register_camera_record(hass) -> list[dict]:
    calls: list[dict] = []

    async def handler(call) -> None:
        calls.append(dict(call.data))
        Path(call.data["filename"]).write_bytes(b"video")

    hass.services.async_register("camera", "record", handler)
    return calls


async def _setup_entry(hass, tmp_path: Path, options: dict | None = None):
    entry = MockConfigEntry(
        domain=DOMAIN,
        title=NAME,
        data={},
        options={CONF_MEDIA_DIR: str(tmp_path), **(options or {})},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    return entry


def _button_entries(hass, entry) -> list[er.RegistryEntry]:
    registry = er.async_get(hass)
    return [
        registry_entry
        for registry_entry in er.async_entries_for_config_entry(
            registry, entry.entry_id
        )
        if registry_entry.domain == "button"
    ]


def _loaded_button_ids(hass) -> set[str]:
    component = hass.data.get(BUTTON_COMPONENT)
    if component is None:
        return set()
    return {entity.entity_id for entity in component.entities}


async def test_buttons_created_per_camera_with_stable_ids(hass, tmp_path: Path) -> None:
    entry = await _setup_entry(
        hass,
        tmp_path,
        {CONF_CAMERAS: ["camera.front", "camera.back_door"]},
    )

    entries = _button_entries(hass, entry)
    assert len(entries) == 2
    by_camera = {}
    for registry_entry in entries:
        state = hass.states.get(registry_entry.entity_id)
        assert state is not None
        camera_entity = state.attributes["camera_entity"]
        by_camera[camera_entity] = registry_entry
        assert registry_entry.unique_id == (
            f"{entry.entry_id}_record_{camera_entity.removeprefix('camera.')}"
        )

    assert set(by_camera) == {"camera.front", "camera.back_door"}
    assert by_camera["camera.front"].entity_id == "button.record_front"
    assert by_camera["camera.back_door"].entity_id == "button.record_back_door"
    assert hass.states.get("button.record_front").name == "Record front"
    front_entity = hass.data[BUTTON_COMPONENT].get_entity("button.record_front")
    assert front_entity.camera_entity == "camera.front"

    original_ids = {e.entity_id: e.unique_id for e in entries}
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert {
        e.entity_id: e.unique_id for e in _button_entries(hass, entry)
    } == original_ids

    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_no_cameras_creates_no_buttons(hass, tmp_path: Path) -> None:
    entry = await _setup_entry(hass, tmp_path)

    assert _loaded_button_ids(hass) == set()
    assert hass.states.async_entity_ids("button") == []

    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_press_records_with_configured_duration(
    hass, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    entry = await _setup_entry(
        hass,
        tmp_path,
        {CONF_CAMERAS: ["camera.front"], CONF_DURATION: 5},
    )
    recorded = _register_camera_record(hass)
    _patch_ffmpeg(monkeypatch)
    entity_id = _button_entries(hass, entry)[0].entity_id
    manifest_path = tmp_path / "manifest.json"

    assert recorded == []
    assert not manifest_path.exists()

    await hass.services.async_call(
        "button", "press", {"entity_id": entity_id}, blocking=True
    )
    await hass.async_block_till_done()

    assert len(recorded) == 1
    clip_path = Path(recorded[0]["filename"])
    assert recorded[0]["entity_id"] == "camera.front"
    assert recorded[0]["duration"] == 5
    assert clip_path.exists()
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert len(manifest) == 1
    clip_id, stored = next(iter(manifest.items()))
    assert clip_path.name == f"{clip_id}.mp4"
    assert stored["camera_entity"] == "camera.front"
    assert Path(stored["gif_path"]).read_bytes() == b"GIF"
    assert hass.states.get(entity_id).state is not None

    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_press_failure_propagates_and_entity_stays_available(
    hass, tmp_path: Path
) -> None:
    entry = await _setup_entry(hass, tmp_path, {CONF_CAMERAS: ["camera.front"]})

    async def failing_record(call) -> None:
        raise HomeAssistantError("camera busy")

    hass.services.async_register("camera", "record", failing_record)
    entity_id = _button_entries(hass, entry)[0].entity_id

    with pytest.raises(HomeAssistantError, match="camera busy"):
        await hass.services.async_call(
            "button", "press", {"entity_id": entity_id}, blocking=True
        )
    await hass.async_block_till_done()

    state = hass.states.get(entity_id)
    assert state is not None
    assert state.state != "unavailable"
    assert list((tmp_path / "clips").iterdir()) == []
    assert list((tmp_path / "gifs").iterdir()) == []
    assert not (tmp_path / "manifest.json").exists()

    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_unload_removes_buttons_and_options_reload_updates_them(
    hass, tmp_path: Path
) -> None:
    entry = await _setup_entry(hass, tmp_path, {CONF_CAMERAS: ["camera.front"]})
    assert _loaded_button_ids(hass) == {"button.record_front"}

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert _loaded_button_ids(hass) == set()
    unloaded_state = hass.states.get("button.record_front")
    assert unloaded_state is None or unloaded_state.state == "unavailable"
    assert entry.state is ConfigEntryState.NOT_LOADED

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert _loaded_button_ids(hass) == {"button.record_front"}

    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            CONF_MEDIA_DIR: str(tmp_path),
            CONF_DURATION: 15,
            CONF_FPS: 2,
            CONF_WIDTH: 640,
            CONF_RETENTION_DAYS: 7,
            CONF_CAMERAS: ["camera.back"],
        },
    )
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.state is ConfigEntryState.LOADED
    assert _loaded_button_ids(hass) == {"button.record_back"}
    removed_state = hass.states.get("button.record_front")
    assert removed_state is None or removed_state.state == "unavailable"
    assert hass.states.get("button.record_back") is not None
    assert hass.states.get("button.record_back").state != "unavailable"

    assert await hass.config_entries.async_unload(entry.entry_id)
