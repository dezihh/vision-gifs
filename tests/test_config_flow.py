"""Config flow tests for Vision GIFs."""

from __future__ import annotations

import probatio
import pytest
import voluptuous as vol
from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import config_validation as cv
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.vision_gifs.config import (
    DEFAULT_OPTIONS,
    get_options,
    options_schema,
    resolve_clips_dir,
    safe_keyframe_stem,
    validate_bool,
    validate_cameras,
    validate_clips_dir,
    validate_media_dir,
)
from custom_components.vision_gifs.config_flow import VisionGIFsOptionsFlow
from custom_components.vision_gifs.const import (
    CONF_CAMERAS,
    CONF_CLIPS_DIR,
    CONF_DELETE_CLIPS_AFTER_CONVERSION,
    CONF_DURATION,
    CONF_FPS,
    CONF_MEDIA_DIR,
    CONF_RETENTION_DAYS,
    CONF_WIDTH,
    DOMAIN,
    NAME,
)


async def test_user_flow_creates_entry_with_integration_name(hass) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == NAME

    entries = hass.config_entries.async_entries(DOMAIN)
    assert len(entries) == 1
    assert entries[0].unique_id == DOMAIN


async def test_user_flow_form_has_no_name_field(hass) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["data_schema"]({}) == {}


async def test_user_flow_aborts_when_already_configured(hass) -> None:
    MockConfigEntry(domain=DOMAIN, title=NAME, data={}).add_to_hass(hass)

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert len(hass.config_entries.async_entries(DOMAIN)) == 1


async def test_user_flow_aborts_on_duplicate_unique_id(hass) -> None:
    MockConfigEntry(domain=DOMAIN, title=NAME, data={}, unique_id=DOMAIN).add_to_hass(
        hass
    )

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert len(hass.config_entries.async_entries(DOMAIN)) == 1


async def test_options_flow_defaults_and_override(hass) -> None:
    entry = MockConfigEntry(domain=DOMAIN, title=NAME, data={})
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "init"
    defaults = result["data_schema"]({})
    assert defaults == {
        **DEFAULT_OPTIONS,
        CONF_CLIPS_DIR: "/media/vision_gifs/clips",
    }

    new_options = {
        CONF_MEDIA_DIR: "/media/custom",
        CONF_CLIPS_DIR: "/media/custom/mp4",
        CONF_DELETE_CLIPS_AFTER_CONVERSION: True,
        CONF_DURATION: 30,
        CONF_FPS: 5,
        CONF_WIDTH: 800,
        CONF_RETENTION_DAYS: 14,
        CONF_CAMERAS: ["camera.front", "camera.back"],
    }
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], new_options
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options == new_options
    assert get_options(entry) == new_options


async def test_options_form_schema_is_frontend_serializable(hass) -> None:
    entry = MockConfigEntry(domain=DOMAIN, title=NAME, data={})
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM

    fields = {
        field["name"]: field
        for field in probatio.to_field_list(
            result["data_schema"], custom_serializer=cv.custom_serializer
        )
    }
    assert fields[CONF_MEDIA_DIR]["type"] == "string"
    assert fields[CONF_MEDIA_DIR]["default"] == DEFAULT_OPTIONS[CONF_MEDIA_DIR]
    assert fields[CONF_CLIPS_DIR]["type"] == "string"
    assert fields[CONF_CLIPS_DIR]["default"] == "/media/vision_gifs/clips"
    delete_field = fields[CONF_DELETE_CLIPS_AFTER_CONVERSION]
    assert delete_field["selector"] == {"boolean": {}}
    assert delete_field["required"] is True
    assert delete_field["default"] is False

    cameras_field = fields[CONF_CAMERAS]
    assert cameras_field["required"] is False
    assert cameras_field["default"] == []
    entity_selector = cameras_field["selector"]["entity"]
    assert (
        entity_selector["domain"] == ["camera"] or entity_selector["domain"] == "camera"
    )
    assert entity_selector["multiple"] is True

    expected_ranges = {
        CONF_DURATION: (2, 120),
        CONF_FPS: (1, 15),
        CONF_WIDTH: (160, 1920),
        CONF_RETENTION_DAYS: (1, 90),
    }
    for field, (minimum, maximum) in expected_ranges.items():
        serialized = fields[field]
        assert serialized["required"] is True
        assert serialized["default"] == DEFAULT_OPTIONS[field]
        number = serialized["selector"]["number"]
        assert number["mode"] == "box"
        assert number["min"] == minimum
        assert number["max"] == maximum
        assert number["step"] == 1


async def test_options_flow_accepts_frontend_number_values(hass) -> None:
    entry = MockConfigEntry(domain=DOMAIN, title=NAME, data={})
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            CONF_MEDIA_DIR: "/media/vision_gifs",
            CONF_DURATION: 30.0,
            CONF_FPS: 5.0,
            CONF_WIDTH: 800.0,
            CONF_RETENTION_DAYS: 14.0,
        },
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options == {
        CONF_MEDIA_DIR: "/media/vision_gifs",
        CONF_CLIPS_DIR: "/media/vision_gifs/clips",
        CONF_DELETE_CLIPS_AFTER_CONVERSION: False,
        CONF_DURATION: 30,
        CONF_FPS: 5,
        CONF_WIDTH: 800,
        CONF_RETENTION_DAYS: 14,
        CONF_CAMERAS: [],
    }
    for field in (CONF_DURATION, CONF_FPS, CONF_WIDTH, CONF_RETENTION_DAYS):
        assert isinstance(entry.options[field], int)
        assert not isinstance(entry.options[field], bool)


async def test_options_flow_rejects_invalid_media_dir(hass) -> None:
    entry = MockConfigEntry(domain=DOMAIN, title=NAME, data={})
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    for bad_dir in (
        "relative/path",
        "/media/../etc",
        "/",
        "/etc",
        "/etc/sub",
        "/config",
        "/config/sub",
    ):
        result = await hass.config_entries.options.async_configure(
            result["flow_id"],
            {
                CONF_MEDIA_DIR: bad_dir,
                CONF_DURATION: 15,
                CONF_FPS: 2,
                CONF_WIDTH: 640,
                CONF_RETENTION_DAYS: 7,
            },
        )
        assert result["type"] is FlowResultType.FORM
        assert result["errors"] == {CONF_MEDIA_DIR: "invalid_media_dir"}
        assert entry.options == {}


@pytest.mark.parametrize(
    ("field", "error"),
    [
        (CONF_MEDIA_DIR, "invalid_media_dir"),
        (CONF_CLIPS_DIR, "invalid_clips_dir"),
    ],
)
async def test_options_flow_rejects_path_outside_allowlist(hass, field, error) -> None:
    entry = MockConfigEntry(domain=DOMAIN, title=NAME, data={})
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    payload = {
        CONF_MEDIA_DIR: "/media/vision_gifs",
        CONF_CLIPS_DIR: "/media/vision_gifs/clips",
        CONF_DURATION: 15,
        CONF_FPS: 2,
        CONF_WIDTH: 640,
        CONF_RETENTION_DAYS: 7,
        field: "/opt/vision-gifs",
    }
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], payload
    )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {field: error}
    assert entry.options == {}


@pytest.mark.parametrize(
    ("field", "value"),
    [
        (CONF_DURATION, 2),
        (CONF_DURATION, 120),
        (CONF_FPS, 1),
        (CONF_FPS, 15),
        (CONF_WIDTH, 160),
        (CONF_WIDTH, 1920),
        (CONF_RETENTION_DAYS, 1),
        (CONF_RETENTION_DAYS, 90),
    ],
)
async def test_options_flow_accepts_boundary_values(hass, field, value) -> None:
    entry = MockConfigEntry(domain=DOMAIN, title=NAME, data={})
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    payload = {
        CONF_MEDIA_DIR: "/media/vision_gifs",
        CONF_DURATION: 15,
        CONF_FPS: 2,
        CONF_WIDTH: 640,
        CONF_RETENTION_DAYS: 7,
        field: value,
    }
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], payload
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options[field] == value


@pytest.mark.parametrize(
    ("field", "value"),
    [
        (CONF_DURATION, 1),
        (CONF_DURATION, 121),
        (CONF_DURATION, 2.5),
        (CONF_DURATION, "3"),
        (CONF_DURATION, "15"),
        (CONF_DURATION, "abc"),
        (CONF_DURATION, True),
        (CONF_FPS, 0),
        (CONF_FPS, 16),
        (CONF_FPS, 2.5),
        (CONF_FPS, "3"),
        (CONF_FPS, True),
        (CONF_WIDTH, 159),
        (CONF_WIDTH, 1921),
        (CONF_WIDTH, 2.5),
        (CONF_WIDTH, "3"),
        (CONF_WIDTH, True),
        (CONF_RETENTION_DAYS, 0),
        (CONF_RETENTION_DAYS, 91),
        (CONF_RETENTION_DAYS, 2.5),
        (CONF_RETENTION_DAYS, "3"),
        (CONF_RETENTION_DAYS, True),
        (CONF_DELETE_CLIPS_AFTER_CONVERSION, "true"),
        (CONF_DELETE_CLIPS_AFTER_CONVERSION, 1),
    ],
)
async def test_options_flow_rejects_invalid_value_per_field(hass, field, value) -> None:
    entry = MockConfigEntry(domain=DOMAIN, title=NAME, data={})
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    payload = {
        CONF_MEDIA_DIR: "/media/vision_gifs",
        CONF_DURATION: 15,
        CONF_FPS: 2,
        CONF_WIDTH: 640,
        CONF_RETENTION_DAYS: 7,
        field: value,
    }
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], payload
    )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {field: "invalid_value"}
    assert entry.options == {}


def test_validate_media_dir() -> None:
    assert validate_media_dir("/media/vision_gifs") == "/media/vision_gifs"
    assert validate_media_dir(" /media/other/ ") == "/media/other"
    for bad in (
        "",
        "   ",
        "media",
        "/media/../etc",
        "/",
        "/etc",
        "/etc/sub",
        "/config",
        "/config/sub",
        None,
        5,
    ):
        try:
            validate_media_dir(bad)
        except ValueError:
            pass
        else:  # pragma: no cover - assertion helper
            raise AssertionError(f"expected {bad!r} to be rejected")


def test_validate_clips_dir() -> None:
    assert validate_clips_dir("/media/vision_gifs/clips") == "/media/vision_gifs/clips"
    assert validate_clips_dir(" /media/clips/ ") == "/media/clips"
    for bad in (
        "",
        "clips",
        "/media/../clips",
        "/",
        "/etc",
        "/etc/sub",
        "/config",
        "/config/sub",
        None,
        5,
    ):
        try:
            validate_clips_dir(bad)
        except ValueError:
            pass
        else:  # pragma: no cover - assertion helper
            raise AssertionError(f"expected {bad!r} to be rejected")


def test_validate_bool() -> None:
    assert validate_bool(True) is True
    assert validate_bool(False) is False
    for bad in (1, 0, "true", None, []):
        with pytest.raises(vol.Invalid):
            validate_bool(bad)


def test_safe_keyframe_stem() -> None:
    assert safe_keyframe_stem("front_door") == "front_door"
    assert safe_keyframe_stem("front.door.gif") == "front.door"
    assert safe_keyframe_stem("../../etc/passwd") == "passwd"
    for bad in ("", ".", "..", "a/b/..", "bad name", "bad?name", "/", 5):
        try:
            safe_keyframe_stem(bad)  # type: ignore[arg-type]
        except ValueError:
            pass
        else:  # pragma: no cover - assertion helper
            raise AssertionError(f"expected {bad!r} to be rejected")


def test_options_schema_defaults_and_validation() -> None:
    schema = options_schema(DEFAULT_OPTIONS)
    assert schema({}) == {
        **DEFAULT_OPTIONS,
        CONF_CLIPS_DIR: "/media/vision_gifs/clips",
    }
    for bad in (
        {CONF_MEDIA_DIR: "/"},
        {CONF_CLIPS_DIR: "/config/clips"},
        {CONF_DELETE_CLIPS_AFTER_CONVERSION: "yes"},
    ):
        try:
            schema(bad)
        except vol.Invalid:
            pass
        else:  # pragma: no cover - assertion helper
            raise AssertionError(f"expected {bad!r} to fail")


def test_get_options_merges_defaults() -> None:
    entry = MockConfigEntry(domain=DOMAIN, title=NAME, data={}, options={CONF_FPS: 4})
    options = get_options(entry)
    assert options[CONF_FPS] == 4
    assert options[CONF_MEDIA_DIR] == DEFAULT_OPTIONS[CONF_MEDIA_DIR]
    assert options[CONF_CLIPS_DIR] == "/media/vision_gifs/clips"
    assert options[CONF_DELETE_CLIPS_AFTER_CONVERSION] is False


def test_get_options_derives_clips_dir_from_custom_media_dir() -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        title=NAME,
        data={},
        options={CONF_MEDIA_DIR: "/media/custom"},
    )
    assert get_options(entry)[CONF_CLIPS_DIR] == "/media/custom/clips"


async def test_get_options_validates_stored_paths(hass, tmp_path) -> None:
    allowed_media = tmp_path / "allowed-media"
    allowed_clips = tmp_path / "allowed-clips"
    entry = MockConfigEntry(
        domain=DOMAIN,
        title=NAME,
        data={},
        options={
            CONF_MEDIA_DIR: str(allowed_media),
            CONF_CLIPS_DIR: str(allowed_clips),
        },
    )
    options = await hass.async_add_executor_job(get_options, entry, hass)
    assert options[CONF_MEDIA_DIR] == str(allowed_media.resolve())
    assert options[CONF_CLIPS_DIR] == str(allowed_clips.resolve())

    malformed = MockConfigEntry(
        domain=DOMAIN,
        title=NAME,
        data={},
        options={
            CONF_MEDIA_DIR: "relative/media",
            CONF_CLIPS_DIR: "/media/../etc",
        },
    )
    options = get_options(malformed)
    assert options[CONF_MEDIA_DIR] == DEFAULT_OPTIONS[CONF_MEDIA_DIR]
    assert options[CONF_CLIPS_DIR] == "/media/vision_gifs/clips"

    disallowed = MockConfigEntry(
        domain=DOMAIN,
        title=NAME,
        data={},
        options={
            CONF_MEDIA_DIR: "/opt/vision-gifs",
            CONF_CLIPS_DIR: "/opt/vision-gifs/clips",
        },
    )
    options = await hass.async_add_executor_job(get_options, disallowed, hass)
    assert options[CONF_MEDIA_DIR] == DEFAULT_OPTIONS[CONF_MEDIA_DIR]
    assert options[CONF_CLIPS_DIR] == "/media/vision_gifs/clips"


async def test_options_flow_rejects_invalid_clips_dir(hass) -> None:
    entry = MockConfigEntry(domain=DOMAIN, title=NAME, data={})
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    for bad_dir in ("relative/clips", "/media/../etc", "/", "/etc/clips", "/config/x"):
        result = await hass.config_entries.options.async_configure(
            result["flow_id"],
            {
                CONF_MEDIA_DIR: "/media/vision_gifs",
                CONF_CLIPS_DIR: bad_dir,
                CONF_DURATION: 15,
                CONF_FPS: 2,
                CONF_WIDTH: 640,
                CONF_RETENTION_DAYS: 7,
            },
        )
        assert result["type"] is FlowResultType.FORM
        assert result["errors"] == {CONF_CLIPS_DIR: "invalid_clips_dir"}
        assert entry.options == {}


async def test_options_flow_cameras_default_empty_and_can_be_cleared(hass) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        title=NAME,
        data={},
        options={CONF_CAMERAS: ["camera.front"]},
    )
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    defaults = result["data_schema"]({})
    assert defaults[CONF_CAMERAS] == ["camera.front"]

    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            CONF_MEDIA_DIR: "/media/vision_gifs",
            CONF_DURATION: 15,
            CONF_FPS: 2,
            CONF_WIDTH: 640,
            CONF_RETENTION_DAYS: 7,
            CONF_CAMERAS: [],
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options[CONF_CAMERAS] == []


@pytest.mark.parametrize(
    "bad_cameras",
    [
        "camera.front",
        "camera.front,camera.back",
        None,
        5,
        ["camera.front", 5],
        [None],
        [""],
        ["camera.Front"],
        ["sensor.front"],
        ["camera."],
        ["camera.front-door"],
        ["camera.front", "camera.front"],
    ],
)
async def test_options_flow_rejects_invalid_cameras(hass, bad_cameras) -> None:
    entry = MockConfigEntry(domain=DOMAIN, title=NAME, data={})
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            CONF_MEDIA_DIR: "/media/vision_gifs",
            CONF_DURATION: 15,
            CONF_FPS: 2,
            CONF_WIDTH: 640,
            CONF_RETENTION_DAYS: 7,
            CONF_CAMERAS: bad_cameras,
        },
    )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {CONF_CAMERAS: "invalid_cameras"}
    assert entry.options == {}


def test_validate_cameras() -> None:
    assert validate_cameras([]) == []
    cameras = ["camera.front", "camera.back_door_2"]
    assert validate_cameras(cameras) == cameras
    assert validate_cameras(cameras) is not cameras
    for bad in (
        "camera.front",
        "camera.front,camera.back",
        None,
        5,
        ["camera.front", "camera.front"],
        ["camera.front", 5],
        [""],
        ["camera.Front"],
        ["camera.front\n"],
        ["sensor.front"],
    ):
        try:
            validate_cameras(bad)
        except ValueError:
            pass
        else:  # pragma: no cover - assertion helper
            raise AssertionError(f"expected {bad!r} to be rejected")


def test_get_options_handles_missing_or_invalid_cameras() -> None:
    legacy = MockConfigEntry(domain=DOMAIN, title=NAME, data={}, options={CONF_FPS: 4})
    options = get_options(legacy)
    assert options[CONF_FPS] == 4
    assert options[CONF_CAMERAS] == []

    for bad in ("camera.front", ["sensor.front"], ["camera.front", "camera.front"], 5):
        broken = MockConfigEntry(
            domain=DOMAIN,
            title=NAME,
            data={},
            options={CONF_CAMERAS: bad},
        )
        assert get_options(broken)[CONF_CAMERAS] == []

    entry = MockConfigEntry(
        domain=DOMAIN,
        title=NAME,
        data={},
        options={CONF_CAMERAS: ["camera.front"]},
    )
    assert get_options(entry)[CONF_CAMERAS] == ["camera.front"]


@pytest.mark.parametrize(
    "bad_options",
    [
        {CONF_DURATION: 1},
        {CONF_DURATION: 121},
        {CONF_DURATION: "15"},
        {CONF_FPS: 0},
        {CONF_FPS: 16},
        {CONF_FPS: True},
        {CONF_WIDTH: 159},
        {CONF_WIDTH: 1921},
        {CONF_WIDTH: None},
        {CONF_RETENTION_DAYS: 0},
        {CONF_RETENTION_DAYS: 91},
        {CONF_RETENTION_DAYS: 1.5},
    ],
)
def test_get_options_falls_back_for_invalid_numeric_values(bad_options) -> None:
    entry = MockConfigEntry(domain=DOMAIN, title=NAME, data={}, options=bad_options)
    options = get_options(entry)
    for key in bad_options:
        assert options[key] == DEFAULT_OPTIONS[key]


@pytest.mark.parametrize(
    "good_options",
    [
        {CONF_DURATION: 2},
        {CONF_DURATION: 120},
        {CONF_FPS: 1},
        {CONF_FPS: 15},
        {CONF_WIDTH: 160},
        {CONF_WIDTH: 1920},
        {CONF_RETENTION_DAYS: 1},
        {CONF_RETENTION_DAYS: 90},
    ],
)
def test_get_options_keeps_valid_numeric_boundaries(good_options) -> None:
    entry = MockConfigEntry(domain=DOMAIN, title=NAME, data={}, options=good_options)
    options = get_options(entry)
    for key, value in good_options.items():
        assert options[key] == value


def test_resolve_clips_dir_falls_back_to_media_dir() -> None:
    assert resolve_clips_dir("/media/custom", None) == "/media/custom/clips"
    assert resolve_clips_dir("/media/custom", "") == "/media/custom/clips"
    assert resolve_clips_dir("/media/custom", "   ") == "/media/custom/clips"
    assert resolve_clips_dir("/media/custom", "/media/other") == "/media/other"


async def test_options_flow_keeps_delete_clips_setting_when_field_omitted(
    hass,
) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        title=NAME,
        data={},
        options={CONF_DELETE_CLIPS_AFTER_CONVERSION: True},
    )
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            CONF_MEDIA_DIR: "/media/vision_gifs",
            CONF_DURATION: 15,
            CONF_FPS: 2,
            CONF_WIDTH: 640,
            CONF_RETENTION_DAYS: 7,
        },
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options[CONF_DELETE_CLIPS_AFTER_CONVERSION] is True
    assert entry.options[CONF_CLIPS_DIR] == "/media/vision_gifs/clips"


@pytest.mark.parametrize(
    ("field", "error"),
    [
        (CONF_MEDIA_DIR, "invalid_media_dir"),
        (CONF_CLIPS_DIR, "invalid_clips_dir"),
    ],
)
async def test_options_flow_redisplay_defaults_non_string_dirs(
    hass, field, error
) -> None:
    entry = MockConfigEntry(domain=DOMAIN, title=NAME, data={})
    entry.add_to_hass(hass)
    flow = VisionGIFsOptionsFlow()
    flow.hass = hass
    flow.handler = entry.entry_id

    payload = {
        CONF_MEDIA_DIR: "/media/vision_gifs",
        CONF_CLIPS_DIR: "/media/vision_gifs/clips",
        CONF_DURATION: 15,
        CONF_FPS: 2,
        CONF_WIDTH: 640,
        CONF_RETENTION_DAYS: 7,
        field: None,
    }
    result = await flow.async_step_init(payload)

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {field: error}
    assert entry.options == {}
