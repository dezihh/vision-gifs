# Reference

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
| `media_dir` — GIF location (media directory) | `/media/vision_gifs` | Base directory for generated GIFs (`gifs/` subfolder) and `manifest.json`. Absolute path, no `..` segments, inside an allowed Home Assistant path (`hass.config.is_allowed_path`, for example a configured media directory or `allowlist_external_dirs`); `/` and anything under `/etc` or `/config` are rejected. |
| `clips_dir` — Original MP4 location (clips directory) | `<media_dir>/clips` | Directory for original recorded MP4 clips. Same path validation as `media_dir`. |
| `delete_clips_after_conversion` — Delete original MP4 clip immediately after GIF creation | `false` | When enabled, the original MP4 clip is deleted right after the GIF is generated; the GIF stays and the manifest entry keeps `clip_path: null`. When disabled, clips are removed after `retention_days`. |
| `cameras` — Cameras for record buttons | `[]` | Optional list of unique `camera.*` entity IDs (for example `camera.front`), matched by `^camera\.[a-z0-9_]+$`. Each configured camera gets a record button. |
| `duration` | `15` | Recording duration in seconds, integer `2`–`120`. |
| `fps` | `2` | GIF frames per second, integer `1`–`15`. |
| `width` | `640` | GIF width in pixels, integer `160`–`1920` (height follows the aspect ratio). |
| `retention_days` | `7` | Retention period in days, integer `1`–`90`. Attached GIFs stay protected; their original MP4 clips are still removed after this period. |

Invalid option values are rejected in the options form; changing an option
reloads the integration entry.

When options are saved, a derived `clips_dir` is stored as a concrete path.
Changing `media_dir` later does not move an existing `clips_dir` automatically;
update `clips_dir` explicitly if needed.

The default `/media/vision_gifs` assumes that `/media` is the media folder
(Home Assistant OS or Docker). Custom folders outside your media folders must
be listed in `allowlist_external_dirs`; the options form and stored options
are validated against this allowlist. Invalid stored paths fall back to the
defaults.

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
canonical `<clip_id>.gif` name. Missing or invalid GIF sources raise
`HomeAssistantError` and leave the manifest entry unattached; manifest update
failures are wrapped the same way.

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

Malformed manifest entries, including entries missing required fields or whose
`clip_id` does not match their JSON key, are skipped with a warning on load.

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

See the [Gallery card](../README.md#gallery-card) and
[Gallery card options](#gallery-card-options) for the optional bundled UI.

## Gallery card options

The bundled `vision-gallery-card` is configured per dashboard card. Step-by-step
usage and troubleshooting are in [Usage paths](usage-paths.md).

| Option | Default | Description |
|---|---|---|
| `header` | `AI Analysis` | Card title; set to an empty string to hide it. |
| `limit` | `8` | Number of timeline events to fetch. |
| `days` | `7` | Only show events from the last N days. |
| `cameras` | `[]` | Optional list of `camera.*` entity IDs to filter events. |
| `media_ratio` | `—` (max 280 px) | Percentage of each desktop event row used by the image column (clamped to 10–90); the text column takes the rest. Omit to keep the default layout. On screens ≤ 600 px the layout stacks vertically. |
| `media_root` | `vision_gifs` | Folder below the Home Assistant local media source (`/media`) that contains `gifs/`. Set it to the `media_dir` path relative to `/media` if you changed the default. |
| `show_title` | `true` | Show the event title in the card list and fullscreen viewer. Set to `false` to hide it. |
| `show_time` | `true` | Show the event time in the card list and fullscreen viewer. Set to `false` to hide it. |
| `show_camera` | `true` | Show the camera name in the card list and fullscreen viewer. Set to `false` to hide it; the fullscreen `GIF` badge stays visible. |
| `show_description` | `true` | Show the event description in the card list and fullscreen viewer. Set to `false` to hide it. |

The card reads `/api/llmvision/timeline/events?limit=...&days=...` using the
logged-in Home Assistant user and resolves GIFs through `media_source` under
`<media_root>/gifs`. It does not read `events.db` and does not patch LLM Vision.
If `media_dir` is outside the local media source mapping, the card cannot resolve
the GIF and falls back to the key frame.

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
  [`examples/record-on-motion-persistent-notification.yaml`](../examples/record-on-motion-persistent-notification.yaml)
  for a built-in notification-center example and
  [`examples/record-on-motion-telegram.yaml`](../examples/record-on-motion-telegram.yaml)
  for a Telegram GIF notification.
- **LLM Vision gallery card:** the bundled `vision-gallery-card` is registered
  automatically by the integration and shows LLM Vision events with their
  description and animated GIF. It is optional UI for the LLM Vision adapter;
  everything listed above works without LLM Vision. See
  [Gallery card](../README.md#gallery-card).
