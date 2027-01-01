# Vision GIFs

**Don't just get told something moved. See what happened next.**

<p align="center">
  <img src="docs/assets/vision-gifs-story.webp" alt="A snapshot shows a friendly delivery; the animated clip shows the parcel being thrown onto the lawn" width="800">
</p>

Vision GIFs is a Home Assistant integration that turns a motion or doorbell
trigger into a short animated preview.

- 🎥 **Works with your cameras:** any camera that supports `camera.record`
- 🪶 **No NVR required:** just Home Assistant and `ffmpeg`
- 🏠 **Converts at home:** GIFs are created on your own Home Assistant
- 🧠 **Better with LLM Vision, fine without it:** add AI titles and descriptions if you like
- 🖼️ **Gallery card included:** LLM Vision events with their GIFs, no extra plugin
- 🧹 **Cleans up after itself:** unattached GIFs expire automatically

## Quick start

1. [Install](#installation) the integration and restart Home Assistant. It is not
   in the catalog yet, so add it as a custom repository or
   [copy it manually](#manual-installation).
2. Add **Vision GIFs** under **Settings → Devices & services**.
3. Call it from any automation:

```yaml
- action: vision_gifs.record
  data:
    camera_entity: camera.front_door
    duration: 15
  response_variable: recording
```

`recording.gif_path` points to your new GIF.

## Two ways to use it

| | Direct | With LLM Vision |
|---|---|---|
| You get | A GIF for notifications and the Media Browser | A GIF plus AI title and description in the gallery card |
| You need | A camera and `ffmpeg` | Additionally [LLM Vision](https://github.com/valentinfrlch/ha-llmvision) |
| Start here | [Record on motion](examples/record-on-motion.yaml) · [Telegram](examples/record-on-motion-telegram.yaml) | [Automation](examples/llm-vision-attach.yaml) · [Dashboard](examples/llm-vision-dashboard.yaml) |

Full walkthroughs and troubleshooting: [Usage paths](docs/usage-paths.md)

## Gallery card

Using LLM Vision? The card is loaded by the integration itself. Reload your
browser once, then add:

```yaml
type: custom:vision-gallery-card
header: LLM Vision events
limit: 8
days: 7
```

It shows title, camera, time, description and GIF. Click an entry for the
fullscreen viewer with zoom and download.

`media_ratio` controls the image/text column split, and `media_root` follows a
custom `media_dir`. `show_title`, `show_time`, `show_camera`, and
`show_description` (each default `true`) hide individual text elements in the
card list and fullscreen viewer. All card options are documented in the
[Reference](docs/reference.md#gallery-card-options).

<p align="center">
  <img src="docs/assets/gallery_card.png" alt="Gallery card listing camera events with GIF, title, time and AI description" width="494">
</p>

## Installation

The integration is not yet listed in the Marketplace catalog, so searching the
catalog for **Vision GIFs** will not find it until the listing is published.
Until then, install the repository using one of the custom-install methods
below. They all install the same integration, and none of them requires a
separate dashboard-card package: the bundled `vision-gallery-card` is served
automatically by the integration.

### Marketplace custom repository

1. Open **Settings → Marketplace** (available in Home Assistant versions with
   the built-in Marketplace).
2. Select **Add from link** (the label may be localized in your UI). If
   prompted, connect your GitHub account using the code shown; the repository
   is public, so no access to private repositories is needed.
3. Paste `https://github.com/dezihh/vision-gifs` and choose the **Integration**
   category if asked.
4. Open **Vision GIFs** and select **Install**.
5. Restart Home Assistant when the Marketplace asks for it, then add the
   integration under **Settings → Devices & services**.

Updates are then handled from the Marketplace like any other custom repository.
This path does not depend on the catalog listing.

### HACS custom repository (Home Assistant before 2026.11)

1. Open HACS in Home Assistant.
2. Add `https://github.com/dezihh/vision-gifs` as a custom repository of type
   **Integration**.
3. Install **Vision GIFs** and restart Home Assistant.

### Manual installation

Use this path if Marketplace/HACS is unavailable or you want to test a local
checkout.

```bash
git clone https://github.com/dezihh/vision-gifs.git /tmp/vision-gifs
cp -R /tmp/vision-gifs/custom_components/vision_gifs /config/custom_components/
```

Restart Home Assistant afterward. The target `custom_components` directory is
the one inside your Home Assistant configuration folder (commonly `/config`).
To update, refresh the checkout (`git pull`), copy
`custom_components/vision_gifs` over the existing directory again, and restart
Home Assistant.

### Prerequisites

- **`ffmpeg` must be available in the Home Assistant container** (for example
  `/usr/bin/ffmpeg`). The integration invokes the `ffmpeg` binary directly and
  does not install it as a Python dependency. Verify with `ffmpeg -version` in
  the Home Assistant container before setting up the integration.
- The configured media directory must be writable by Home Assistant. The
  default `/media/vision_gifs` lives inside Home Assistant's media share.
- At least one camera integration providing `camera.record` is required.

## Good to know

- You trigger the recording with your own automation; there is no built-in motion trigger.
- Recording starts after the trigger, so the very first moment of an event can be missing.
- The default is 2 frames per second. Raise `fps` for smoother GIFs at the cost of larger files.
- Attached GIFs stay protected from automatic cleanup; their original MP4 clips
  still follow retention settings.

## Documentation

- [Usage paths](docs/usage-paths.md): step-by-step guides
- [Reference](docs/reference.md): options, services, entities, storage
- [Examples](examples/README.md): ready-to-adapt automations

## License

MIT — see [LICENSE](LICENSE).
