"""Shared test fixtures for Vision GIFs."""

from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """Enable loading custom integrations in all tests."""
    yield


@pytest.fixture(autouse=True)
def allow_test_paths(hass, tmp_path):
    """Allow the test temporary and media paths in Home Assistant's allowlist."""
    hass.config.allowlist_external_dirs.update({str(tmp_path), "/media"})
    yield
