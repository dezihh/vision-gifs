"""Shared test doubles and helpers for the Vision GIFs test suite."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, ServiceCall
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.vision_gifs.const import CONF_MEDIA_DIR, DOMAIN, NAME


class FakeProcess:
    """Configurable subprocess double for ffmpeg."""

    def __init__(
        self,
        *,
        returncode: int = 0,
        stderr: bytes = b"",
        produce_output: bool = True,
        hang: bool = False,
    ) -> None:
        self.returncode = returncode
        self.stderr = stderr
        self.produce_output = produce_output
        self.hang = hang
        self.output_path: str | None = None
        self.kill_calls = 0
        self.terminate_calls = 0
        self.communicate_calls = 0
        self.started = asyncio.Event()
        self._released = asyncio.Event()

    def kill(self) -> None:
        self.kill_calls += 1
        self._released.set()

    def terminate(self) -> None:
        self.terminate_calls += 1
        self._released.set()

    async def communicate(self) -> tuple[bytes, bytes]:
        self.communicate_calls += 1
        self.started.set()
        if self.hang and not self._released.is_set():
            await self._released.wait()
        if self.produce_output and self.output_path is not None:
            Path(self.output_path).write_bytes(b"GIF")
        return b"", self.stderr


def patch_ffmpeg_exec(
    monkeypatch: pytest.MonkeyPatch,
    proc: FakeProcess | None = None,
    *,
    returncode: int = 0,
    stderr: bytes = b"",
    produce_output: bool = True,
) -> list:
    """Patch asyncio.create_subprocess_exec to return a FakeProcess."""
    fake_proc = proc or FakeProcess(
        returncode=returncode,
        stderr=stderr,
        produce_output=produce_output,
    )
    calls: list = []

    async def fake_exec(*args, **kwargs):
        calls.append((args, kwargs))
        if fake_proc.produce_output:
            fake_proc.output_path = args[-1]
        return fake_proc

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)
    return calls


async def write_clip(call: ServiceCall) -> None:
    """Write a dummy recording to the requested file."""
    Path(call.data["filename"]).write_bytes(b"video")


def register_camera_record(
    hass: HomeAssistant,
    handler: Callable[[ServiceCall], Awaitable[None]] | None = None,
) -> list[dict[str, Any]]:
    """Register a camera.record service stub and record its call data."""
    calls: list[dict[str, Any]] = []
    record_handler = handler or write_clip

    async def wrapper(call: ServiceCall) -> None:
        calls.append(dict(call.data))
        await record_handler(call)

    hass.services.async_register("camera", "record", wrapper)
    return calls


def make_entry(
    *,
    options: dict[str, Any] | None = None,
    unique_id: str | None = None,
    data: dict[str, Any] | None = None,
) -> MockConfigEntry:
    """Create a MockConfigEntry for the Vision GIFs integration."""
    return MockConfigEntry(
        domain=DOMAIN,
        title=NAME,
        data=data or {},
        options=options or {},
        unique_id=unique_id,
    )


async def setup_entry(
    hass: HomeAssistant,
    tmp_path: Path,
    options: dict[str, Any] | None = None,
) -> MockConfigEntry:
    """Add a configured entry to hass and assert it loads successfully."""
    entry = make_entry(
        options={CONF_MEDIA_DIR: str(tmp_path), **(options or {})},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    return entry
