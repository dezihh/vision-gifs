# Vision GIFs

<p align="center">
  <strong>A snapshot never tells the whole story.<br>Vision GIFs does.</strong>
</p>

<p align="center">
  <a href="docs/assets/vision-gifs-story.webp">
    <img src="docs/assets/vision-gifs-story.webp" alt="Vision GIFs: motion-triggered camera clip shown as an animated preview" width="420">
  </a><br>
  <sub><strong>Vision GIFs</strong> — the whole story.<br>Motion → clip → animated preview.</sub>
</p>

Vision GIFs is a Home Assistant custom integration that creates short GIF
previews from camera recordings. The core is generic: a service records a clip
through Home Assistant's `camera.record` service, waits for the file to become
stable, converts it with `ffmpeg`, stores it together with a JSON manifest, and
cleans up expired files according to a retention policy.

LLM Vision is optional. The core works without LLM Vision and without access to
LLM Vision's `events.db`; the optional adapter only attaches a finished GIF to
a key frame name via the `vision_gifs.attach` service. The integration also
bundles `vision-gallery-card`, a dashboard card that shows LLM Vision timeline
events together with their attached GIF and LLM description.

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

## Configuration

1. Go to **Settings → Devices & services → Add integration**.
2. Search for **Vision GIFs**.
3. Confirm the setup (the integration has no setup fields and uses the title
   `Vision GIFs`).

The integration is single-instance. Adding it a second time aborts with
`already_configured`.

Options are available via **Configure** on the integration entry. The options
form shows human-readable labels and a short description for every option:

| Option (UI label) | Default | Range / validation |
|---|---|---|
| `media_dir` — GIF location (media directory) | `/media/vision_gifs` | Base directory for generated GIFs (`gifs/` subfolder) and `manifest.json`. Absolute path, no `..` segments; `/` and anything under `/etc` or `/config` are rejected. |
| `clips_dir` — Original MP4 location (clips directory) | `<media_dir>/clips` | Directory for original recorded MP4 clips. Same path validation as `media_dir`. |
| `delete_clips_after_conversion` — Delete original MP4 clip immediately after GIF creation | `false` | When enabled, the original MP4 clip is deleted right after the GIF is generated; the GIF stays and the manifest entry keeps `clip_path: null`. When disabled, clips are removed after `retention_days`. |
| `cameras` — Cameras for record buttons | `[]` | Optional list of unique `camera.*` entity IDs (for example `camera.front`), matched by `^camera\.[a-z0-9_]+$`. Each configured camera gets a record button. |
| `duration` | `15` | Recording duration in seconds, integer `2`–`120`. |
| `fps` | `2` | GIF frames per second, integer `1`–`15`. |
| `width` | `640` | GIF width in pixels, integer `160`–`1920` (height follows the aspect ratio). |
| `retention_days` | `7` | Retention period in days, integer `1`–`90`. Attached GIFs stay protected; their original MP4 clips are still removed after this period. |

Invalid option values are rejected in the options form; changing an option
reloads the integration entry.

## Entities

For each entry in the `cameras` option, the integration creates a **Record**
button entity (for example `button.record_front`). Pressing the button starts a
recording of that camera using the configured `duration`, `fps`, `width`, and
`media_dir` options. The entity exposes its camera as the `camera_entity` state
attribute. Removed cameras lose their button after the entry reloads, and
buttons are unavailable while the integration entry is not loaded.

The `vision_gifs.record` service remains available for parameterized calls that
override the duration or need the response payload.

## Services

All services accept an optional response (`SupportsResponse.OPTIONAL`).

### `vision_gifs.record`

Record a clip from a camera and generate a GIF preview. Recordings from the same
camera are serialized; up to two `ffmpeg` conversions run concurrently.

| Field | Required | Description |
|---|---|---|
| `camera_entity` | yes | Camera entity ID, e.g. `camera.front`. Must match `camera.<entity>`. |
| `duration` | no | Recording duration in seconds, integer `2`–`120`. Defaults to the configured `duration` option. |

Response:

```json
{
  "clip_id": "0b7f3c1e-2f7a-4e5c-9d38-6f1a8b2c3d4e",
  "camera_entity": "camera.front",
  "gif_path": "/media/vision_gifs/gifs/0b7f3c1e-2f7a-4e5c-9d38-6f1a8b2c3d4e.gif",
  "status": "ready"
}
```

Example automation action:

```yaml
actions:
  - action: vision_gifs.record
    data:
      camera_entity: camera.front
      duration: 10
    response_variable: recording
```

The integration calls `camera.record` with `blocking: true`, then waits for the
clip file to be non-empty and unchanged for 2 seconds (polling up to 60 seconds
in total). Conversion uses the configured `duration`, `fps`, and `width` with an
`ffmpeg` timeout of 60 seconds. Runtime failures raise `HomeAssistantError`,
remove temporary/partial files, and do not add a manifest entry. Values rejected
by the service schema (for example a non-integer or out-of-range `duration`)
raise voluptuous `vol.Invalid`. Semantic validation errors in the service
handler (such as an invalid `camera_entity` or `key_frame`) raise
`ServiceValidationError`.

### `vision_gifs.attach`

Attach the newest eligible finished GIF of a camera to an optional key frame
name. A candidate must belong to the same camera, be unattached, and have
finished within the last 180 seconds.

| Field | Required | Description |
|---|---|---|
| `camera_entity` | yes | Camera entity whose GIF should be attached. |
| `key_frame` | no | Optional key frame name. Only the base name is used and its stem is sanitized (`^[\w.-]+$`); the GIF is renamed to `<camera_slug>.<stem>.gif` in the GIF directory, where `camera_slug` is the camera entity ID without the `camera.` prefix. |

Response:

```json
{
  "attached": true,
  "gif_path": "/media/vision_gifs/gifs/front.doorbell.gif"
}
```

If no candidate is found, the service returns
`{"attached": false, "gif_path": null}` without raising an error. The target file
is named `<camera_slug>.<stem>.gif` (`camera_slug` is the entity ID without the
`camera.` prefix, for example `/media/vision_gifs/gifs/front.doorbell_event.gif`),
so different cameras never overwrite each other's key frame GIFs. Repeated calls
with the same `camera_entity` and `key_frame` are idempotent: an existing target
file is not moved or overwritten again. Without `key_frame`, the GIF keeps its
canonical `<clip_id>.gif` name.

Example automation actions with a key frame reference:

```yaml
actions:
  - action: vision_gifs.record
    data:
      camera_entity: camera.front
    response_variable: recording
  - action: vision_gifs.attach
    data:
      camera_entity: camera.front
      key_frame: doorbell_event
    response_variable: attachment
```

### `vision_gifs.cleanup`

Run the retention cleanup immediately. The service has no fields. `removed` is
the number of deleted manifest entries plus retired original clips of attached
entries.

Response:

```json
{
  "removed": 1
}
```

## Storage and retention

Files are stored as follows:

- `<clips_dir>/<clip_id>.mp4` – recorded clip (default `<media_dir>/clips`)
- `<media_dir>/gifs/<clip_id>.gif` – generated GIF (or
  `<camera_slug>.<stem>.gif` after an attach with `key_frame`)
- `<media_dir>/manifest.json` – atomic JSON manifest of all clips

With `delete_clips_after_conversion` enabled, the MP4 clip is removed after a
successful GIF conversion; the manifest keeps the entry with `clip_path: null`.

Retention runs hourly in the background and on every `vision_gifs.cleanup`
call. Only files referenced by manifest entries are considered, and only paths
that resolve inside `clips_dir` (for `.mp4`) or `<media_dir>/gifs` (for `.gif`)
are deleted. Unattached entries whose `finished_at` is older than
`retention_days` are removed together with their files. Entries with
`attached: true` keep their GIF permanently, but their original MP4 clip is
still deleted after `retention_days` and its manifest `clip_path` is cleared.
Foreign files in the media directories are never touched, and symlinks escaping
the managed directories are ignored.

## Limitations

- Only record buttons are provided as entities; no sensor or binary sensor
  platforms are included. Use `vision_gifs.record` for parameterized calls and
  service responses.
- No built-in motion-state trigger: call `vision_gifs.record` from your own
  automations (motion sensor, doorbell, etc.).
- Attached GIFs are not automatically pruned; remove them manually if needed.
- Named key frames are only applied when the rename target stays inside the GIF
  directory.

## LLM Vision (optional)

LLM Vision support is optional and decoupled from the core. The integration
never reads LLM Vision's `events.db`; it only consumes key-frame names passed to
`vision_gifs.attach`, which maps the newest eligible GIF of a camera to a
`key_frame`-derived file name. The core recording, storage, and retention
behavior does not require LLM Vision.

## Usage paths

Vision GIFs supports two independent paths. The full step-by-step walkthroughs,
complete YAML, card behavior, and troubleshooting are in
[`docs/usage-paths.md`](docs/usage-paths.md).

### Direct path (no LLM Vision)

Use `vision_gifs.record` directly from a motion sensor, doorbell, dashboard
button, script, or any automation. No LLM is involved. The direct path returns
the GIF path in the service response for notifications and Media Browser
viewing:

- [`examples/record-on-motion.yaml`](examples/record-on-motion.yaml)
- [`examples/record-on-motion-persistent-notification.yaml`](examples/record-on-motion-persistent-notification.yaml) – built-in notification center, no extra dependency
- [`examples/record-on-motion-telegram.yaml`](examples/record-on-motion-telegram.yaml) – sends the recorded GIF to Telegram
- [`examples/record-on-doorbell.yaml`](examples/record-on-doorbell.yaml)

### LLM Vision path (optional)

Record a GIF, analyze the event with the official
`llmvision.stream_analyzer` service using `store_in_timeline: true` and
`generate_title: true`, then call `vision_gifs.attach` with
`response.key_frame`. The bundled `vision-gallery-card` displays the LLM title,
description, camera, time, and attached animated GIF. This works with official
LLM Vision only; no patched LLM Vision and no `events.db` access are required.
See the complete automation in
[`examples/llm-vision-attach.yaml`](examples/llm-vision-attach.yaml), a ready
dashboard in
[`examples/llm-vision-dashboard.yaml`](examples/llm-vision-dashboard.yaml), and
the full guide in [`docs/usage-paths.md`](docs/usage-paths.md).

## Examples / Recipes

The [`examples/`](examples/) directory contains ready-to-adapt automation
examples. All entity IDs, providers, and models in those files are generic
placeholders; replace them with values from your installation. See
[`examples/README.md`](examples/README.md) for the overview.

### Direct variant

Trigger `vision_gifs.record` from your own motion sensor or doorbell automation
and store the response in a variable. The response's `gif_path` can be included
in an optional notification using your own notify action:

```yaml
actions:
  - action: vision_gifs.record
    data:
      camera_entity: camera.front_door
      duration: 15
    response_variable: gif_result
    continue_on_error: true
  - if:
      - condition: template
        value_template: >-
          {{ gif_result is defined
             and gif_result is not none
             and gif_result.status | default('') == 'ready'
             and gif_result.gif_path | default('') != '' }}
    then:
      - action: notify.notify
        data:
          message: "GIF preview recorded: {{ gif_result.gif_path }}"
```

See [`examples/record-on-motion.yaml`](examples/record-on-motion.yaml) and
[`examples/record-on-doorbell.yaml`](examples/record-on-doorbell.yaml) for
complete automations, including the failure notification variant.

### LLM Vision variant

This variant is optional and requires LLM Vision to be installed and configured
separately. It assumes an LLM Vision service call that returns a service
response containing `key_frame` (`llmvision.stream_analyzer` or
`llmvision.image_analyzer` with `response_variable: response`), for example:

```yaml
- action: llmvision.stream_analyzer
  data:
    image_entity:
      - camera.front_door
    provider: your_provider
    model: your_model
    message: Describe what happened at the front door.
    store_in_timeline: true
    generate_title: true
  response_variable: response
- action: vision_gifs.attach
  data:
    camera_entity: camera.front_door
    key_frame: "{{ response.key_frame }}"
  response_variable: gif_attachment
```

The same call can be placed in the `additional_actions` input of an LLM Vision
blueprint. `vision_gifs.record` must have run for the same camera first: the
attach window is 180 seconds after the GIF finished. The integration never
reads LLM Vision's `events.db` and does not modify LLM Vision. The adapter is
optional; the core works without LLM Vision. See
[`examples/llm-vision-attach.yaml`](examples/llm-vision-attach.yaml) for both
variants.

### Gallery card (LLM Vision)

The integration bundles `vision-gallery-card` and automatically registers it as
a frontend module when the integration is loaded; no separate HACS plugin or
Lovelace resource is required. The card reads the official LLM Vision timeline
API (`/api/llmvision/timeline/events`) and resolves the attached GIF through
`media_source` using the event camera and key-frame stem. It does not read
`events.db` and does not require a patched LLM Vision.

Use `store_in_timeline: true` (and optionally `generate_title: true`) in the
`llmvision.stream_analyzer` call so the event has an LLM description, then call
`vision_gifs.attach` with `response.key_frame`:

```yaml
type: custom:vision-gallery-card
header: LLM Vision events
limit: 8
days: 7
cameras: []
media_ratio: 40
media_root: vision_gifs
```

The optional `media_ratio` sets the image column to a percentage of each
desktop event row (10–90); the text column takes the remaining width. Omit it
to keep the default 280 px media column. On narrow screens the layout stacks
vertically.

The card resolves GIFs through Home Assistant's local media source under
`<media_root>/gifs` (default `vision_gifs`, matching the default `media_dir`
`/media/vision_gifs`). If you changed `media_dir` to another folder under
`/media`, set `media_root` to that folder relative to `/media`; a custom
location outside the local media source falls back to the LLM Vision key frame.

Each entry shows the event title, camera, time, LLM description, and animated
GIF. Clicking an entry opens a fullscreen viewer with wheel/pinch zoom, drag
pan, and download; if no GIF is available, the card falls back to the LLM Vision
key frame.

## Viewing the output

No extra software is required for recording, GIF output, attach, retention,
Media Browser access, or notifications.

- **Home Assistant Media Browser:** files are stored under `media_dir`
  (default `/media/vision_gifs`), with GIFs in `<media_dir>/gifs` and clips in
  `<clips_dir>` (defaults `/media/vision_gifs/gifs` and
  `/media/vision_gifs/clips`). Open **Media → Local media** (or the
  corresponding media source) to browse them. With a custom `media_dir`, browse
  the matching location; if it is under `/media`, set the card's `media_root`
  option accordingly.
- **Notifications:** include the `gif_path` returned by `vision_gifs.record`
  in your notification, or send the GIF file directly with
  `telegram_bot.send_animation`. This is optional and requires your own notify
  action; see
  [`examples/record-on-motion-persistent-notification.yaml`](examples/record-on-motion-persistent-notification.yaml)
  for a built-in notification-center example and
  [`examples/record-on-motion-telegram.yaml`](examples/record-on-motion-telegram.yaml)
  for a Telegram GIF notification.
- **LLM Vision gallery card:** the bundled `vision-gallery-card` is registered
  automatically by the integration and shows LLM Vision events with their
  description and animated GIF. It is optional UI for the LLM Vision adapter;
  everything listed above works without LLM Vision. See
  [Gallery card (LLM Vision)](#gallery-card-llm-vision).

## License

MIT — see [LICENSE](LICENSE).
