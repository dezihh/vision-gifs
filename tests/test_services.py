"""Tests for Vision GIFs service registration and handlers."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
import voluptuous as vol
from homeassistant.config_entries import ConfigEntryState
from homeassistant.exceptions import ServiceValidationError

from custom_components.vision_gifs import SERVICE_ATTACH, SERVICE_RECORD
from custom_components.vision_gifs.const import (
    CONF_DURATION,
    CONF_MEDIA_DIR,
    DOMAIN,
)
from tests.helpers import patch_ffmpeg_exec, register_camera_record, setup_entry


async def test_record_service_uses_configured_duration_and_returns_response(
    hass, tmp_path: Path, monkeypatch
) -> None:
    entry = await setup_entry(
        hass,
        tmp_path,
        {CONF_MEDIA_DIR: str(tmp_path), CONF_DURATION: 5},
    )
    recorded = register_camera_record(hass)
    patch_ffmpeg_exec(monkeypatch)

    response = await hass.services.async_call(
        DOMAIN,
        SERVICE_RECORD,
        {"camera_entity": "camera.front"},
        blocking=True,
        return_response=True,
    )

    clip_id = response["clip_id"]
    assert set(response) == {"clip_id", "camera_entity", "gif_path", "status"}
    assert response["camera_entity"] == "camera.front"
    assert response["status"] == "ready"
    assert response["gif_path"] == str(tmp_path / "gifs" / f"{clip_id}.gif")
    assert Path(response["gif_path"]).read_bytes() == b"GIF"
    assert recorded == [
        {
            "entity_id": "camera.front",
            "filename": str(tmp_path / "clips" / f"{clip_id}.mp4"),
            "duration": 5,
        }
    ]
    assert (tmp_path / "clips" / f"{clip_id}.mp4").exists()
    manifest = json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))
    assert manifest[clip_id]["camera_entity"] == "camera.front"
    assert manifest[clip_id]["attached"] is False

    assert await hass.config_entries.async_unload(entry.entry_id)
    assert not hass.services.has_service(DOMAIN, SERVICE_RECORD)


async def test_record_service_uses_explicit_duration(
    hass, tmp_path: Path, monkeypatch
) -> None:
    await setup_entry(
        hass,
        tmp_path,
        {CONF_MEDIA_DIR: str(tmp_path), CONF_DURATION: 5},
    )
    recorded = register_camera_record(hass)
    patch_ffmpeg_exec(monkeypatch)

    await hass.services.async_call(
        DOMAIN,
        SERVICE_RECORD,
        {"camera_entity": "camera.front", "duration": 9},
        blocking=True,
        return_response=True,
    )

    assert recorded[0]["duration"] == 9


@pytest.mark.parametrize(
    "service_data",
    [
        {},
        {"camera_entity": "sensor.front"},
        {"camera_entity": "camera"},
        {"camera_entity": "camera."},
        {"camera_entity": "camera.front\n"},
        {"camera_entity": ""},
        {"camera_entity": None},
        {"camera_entity": 5},
    ],
)
async def test_record_service_rejects_invalid_camera_entity(
    hass, tmp_path: Path, monkeypatch, service_data: dict
) -> None:
    await setup_entry(hass, tmp_path)
    recorded = register_camera_record(hass)
    patch_ffmpeg_exec(monkeypatch)

    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_RECORD,
            service_data,
            blocking=True,
            return_response=True,
        )

    assert recorded == []
    assert list((tmp_path / "clips").iterdir()) == []
    assert list((tmp_path / "gifs").iterdir()) == []
    assert not (tmp_path / "manifest.json").exists()


@pytest.mark.parametrize(
    "duration",
    [1, 121, "not-a-number", None, 2.5, 2.0, "3", True],
)
async def test_record_service_rejects_invalid_duration(
    hass, tmp_path: Path, monkeypatch, duration
) -> None:
    await setup_entry(hass, tmp_path)
    recorded = register_camera_record(hass)
    patch_ffmpeg_exec(monkeypatch)

    with pytest.raises(vol.Invalid):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_RECORD,
            {"camera_entity": "camera.front", "duration": duration},
            blocking=True,
            return_response=True,
        )

    assert recorded == []
    assert list((tmp_path / "clips").iterdir()) == []
    assert list((tmp_path / "gifs").iterdir()) == []
    assert not (tmp_path / "manifest.json").exists()


async def test_unload_failure_keeps_runtime_and_service(
    hass, tmp_path: Path, monkeypatch
) -> None:
    entry = await setup_entry(hass, tmp_path)
    runtime = hass.data[DOMAIN][entry.entry_id]
    pipeline = runtime["pipeline"]
    shutdown = AsyncMock()
    monkeypatch.setattr(pipeline, "async_shutdown", shutdown)
    monkeypatch.setattr(
        hass.config_entries,
        "async_unload_platforms",
        AsyncMock(return_value=False),
    )

    assert not await hass.config_entries.async_unload(entry.entry_id)

    assert entry.state is ConfigEntryState.FAILED_UNLOAD
    assert hass.data[DOMAIN][entry.entry_id] is runtime
    assert hass.services.has_service(DOMAIN, SERVICE_RECORD)
    shutdown.assert_not_awaited()
    runtime["remove_timer"]()


async def test_unload_ok_cancels_active_record_and_cleans_up(
    hass, tmp_path: Path, monkeypatch
) -> None:
    entry = await setup_entry(hass, tmp_path)
    started = asyncio.Event()

    async def blocking_record(call) -> None:
        Path(call.data["filename"]).write_bytes(b"partial")
        started.set()
        await asyncio.Event().wait()

    hass.services.async_register("camera", "record", blocking_record)
    patch_ffmpeg_exec(monkeypatch)

    task = asyncio.create_task(
        hass.services.async_call(
            DOMAIN,
            SERVICE_RECORD,
            {"camera_entity": "camera.front", "duration": 2},
            blocking=True,
            return_response=True,
        )
    )
    await started.wait()
    assert len(list((tmp_path / "clips").iterdir())) == 1

    assert await hass.config_entries.async_unload(entry.entry_id)

    await asyncio.gather(task, return_exceptions=True)
    assert task.cancelled()
    assert entry.entry_id not in hass.data[DOMAIN]
    assert not hass.services.has_service(DOMAIN, SERVICE_RECORD)


@pytest.mark.parametrize(
    "service_data",
    [
        {},
        {"camera_entity": "sensor.front"},
        {"camera_entity": None},
        {"camera_entity": "camera.front", "key_frame": "bad name"},
        {"camera_entity": "camera.front", "key_frame": ".."},
    ],
)
async def test_attach_service_rejects_invalid_input(
    hass, tmp_path: Path, service_data: dict
) -> None:
    entry = await setup_entry(hass, tmp_path)

    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_ATTACH,
            service_data,
            blocking=True,
            return_response=True,
        )

    assert await hass.config_entries.async_unload(entry.entry_id)
    assert list((tmp_path / "clips").iterdir()) == []
    assert list((tmp_path / "gifs").iterdir()) == []
    assert not (tmp_path / "manifest.json").exists()
