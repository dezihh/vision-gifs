"""Structure and manifest tests for the Vision GIFs integration."""

from __future__ import annotations

import json
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
INTEGRATION = ROOT / "custom_components" / "vision_gifs"


def _load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def test_manifest_has_required_keys() -> None:
    manifest = _load_json(INTEGRATION / "manifest.json")
    assert manifest["domain"] == "vision_gifs"
    assert manifest["name"] == "Vision GIFs"
    assert manifest["version"] == "1.0.2"
    assert manifest["config_flow"] is True
    assert manifest["codeowners"]
    assert manifest["documentation"].startswith("https://")
    assert manifest["issue_tracker"].startswith("https://")
    assert manifest["iot_class"] in {
        "assumed_state",
        "calculated",
        "cloud_polling",
        "cloud_push",
        "local_polling",
        "local_push",
    }
    assert isinstance(manifest["requirements"], list)


def test_integration_files_exist() -> None:
    for name in (
        "__init__.py",
        "const.py",
        "config_flow.py",
        "services.yaml",
        "strings.json",
        "translations/en.json",
        "brand/icon.png",
        "frontend/vision-gallery-card.js",
    ):
        assert (INTEGRATION / name).is_file(), name


def test_manifest_depends_on_http() -> None:
    manifest = _load_json(INTEGRATION / "manifest.json")
    assert manifest["dependencies"] == ["http"]


def test_manifest_declares_hacs_categories() -> None:
    manifest = _load_json(INTEGRATION / "manifest.json")
    assert manifest["categories"] == [
        "security_safety.cameras",
        "security_safety.doorbells_intercoms",
    ]


def test_strings_match_english_translation() -> None:
    strings = _load_json(INTEGRATION / "strings.json")
    english = _load_json(INTEGRATION / "translations" / "en.json")
    assert strings == english
    assert strings["config"]["abort"]["already_configured"]


def test_strings_have_no_raw_angle_brackets() -> None:
    strings = _load_json(INTEGRATION / "strings.json")
    english = _load_json(INTEGRATION / "translations" / "en.json")
    for translations in (strings, english):
        assert "<" not in json.dumps(translations)


def test_hacs_manifest() -> None:
    hacs = _load_json(ROOT / "hacs.json")
    assert hacs["name"] == "Vision GIFs"


def test_example_yaml_files_are_valid() -> None:
    examples = sorted((ROOT / "examples").glob("*.yaml"))
    assert examples
    for path in examples:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        assert isinstance(data, (list, dict)), path.name
        assert data, path.name
        if isinstance(data, list):
            assert all(isinstance(item, dict) for item in data), path.name
            assert all("actions" in item for item in data), path.name
        else:
            assert isinstance(data.get("views"), list), path.name
