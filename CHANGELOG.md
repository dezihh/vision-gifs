# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.0.2] - 2027-01-02

### Changed

- Replace the placeholder brand assets with the Vision GIFs emblem: a trimmed,
  transparent circular `icon.png` (256×256) with `icon@2x.png` (512×512). The
  placeholder `logo.png` is removed; the icon is used as the logo fallback.

## [1.0.1] - 2027-01-01

### Added

- Gallery card options `show_title`, `show_time`, `show_camera`, and
  `show_description` to hide individual text elements in the card list and
  fullscreen viewer (#37); defaults keep the existing layout.

## [1.0.0] - 2027-01-01

Initial public release.

### Added

- Home Assistant integration (`vision_gifs`) for HACS/Marketplace custom
  repositories and manual installation, with a single-instance config flow and
  an options flow.
- `vision_gifs.record` service that records a camera clip through
  `camera.record` and converts it to an animated GIF using `ffmpeg`, with
  configurable `duration`, `fps`, `width`, `media_dir`, `clips_dir`,
  `delete_clips_after_conversion`, and `retention_days` options.
- Record button entity for every configured camera.
- `vision_gifs.attach` service that attaches the newest eligible GIF of a
  camera to an optional LLM Vision `key_frame` name; LLM Vision stays optional
  and no access to LLM Vision's `events.db` is required.
- `vision_gifs.cleanup` service and hourly retention cleanup for expired
  unattached entries and original clips, while attached GIFs stay protected.
- Atomic JSON manifest storage, with malformed or mismatched manifest entries
  skipped on load and recorded paths validated against the Home Assistant path
  allowlist.
- Bundled `vision-gallery-card` frontend card, loaded by the integration, that
  shows LLM Vision events with title, camera, time, description, and animated
  GIF, including a fullscreen viewer with zoom and download.
- Gallery card options `header`, `limit`, `days`, `cameras`, `media_ratio`, and
  `media_root`.
- Documentation and examples: usage paths, technical reference, automation
  recipes for motion, doorbell, persistent notifications, and Telegram, plus a
  parallel `vision_gifs.record` and `llmvision.stream_analyzer` flow.
