# Usage paths

Vision GIFs supports two independent ways to use camera events. Both use the
same recording and storage services, so you can start with the direct path and
add LLM Vision later without changing your existing automations.

| Path | Trigger | Analysis | Output | Extra integration |
|---|---|---|---|---|
| **Direct** | Motion sensor, doorbell, button, script, or your own automation | None | GIF + optional clip and notification | None |
| **LLM Vision** | Motion sensor, doorbell, or your own automation | Optional LLM Vision event | GIF attached to an LLM Vision key frame + timeline event | LLM Vision (optional) |

The integration never reads or modifies LLM Vision's `events.db`. The LLM
Vision path only uses the official LLM Vision services and the official
timeline API.

## Path A — Direct camera event → GIF (no LLM Vision)

Use this path when you only want a short animated preview from a camera event.
No LLM Vision installation is required.

### 1. Check the prerequisites

- Vision GIFs is installed and configured with at least one camera.
- `ffmpeg` is available in the Home Assistant container.
- The configured `media_dir` is writable by Home Assistant.
- Your camera entity provides `camera.record` (for example
  `camera.front_door`).

### 2. Trigger `vision_gifs.record`

The simplest automation records on motion and notifies with the resulting GIF
path. The complete ready-to-copy file is
[`examples/record-on-motion.yaml`](../examples/record-on-motion.yaml):

```yaml
- alias: Record GIF preview on front door motion
  description: Record a 15 second clip and notify when the GIF preview is ready.
  mode: single
  max_exceeded: silent
  triggers:
    - trigger: state
      entity_id: binary_sensor.front_door_motion
      from: "off"
      to: "on"
  conditions: []
  actions:
    - alias: Record GIF preview
      action: vision_gifs.record
      data:
        camera_entity: camera.front_door
        duration: 15
      response_variable: gif_result
      continue_on_error: true

    - alias: Notify when the GIF preview is ready
      if:
        - condition: template
          value_template: >-
            {{ gif_result is defined
               and gif_result is not none
               and gif_result.status | default('') == 'ready'
               and gif_result.gif_path | default('') != '' }}
      then:
        - alias: Send notification (replace notify.notify if needed)
          action: notify.notify
          data:
            title: Front door motion
            message: "GIF preview recorded: {{ gif_result.gif_path }}"
```

### 3. Use a doorbell, input button, or the built-in record button

- **Doorbell:** see
  [`examples/record-on-doorbell.yaml`](../examples/record-on-doorbell.yaml),
  which also includes a failure notification.
- **Dashboard button:** add cameras to the `cameras` integration option. The
  integration creates `button.record_<camera>` entities that record using the
  configured defaults.
- **Any other event:** call `vision_gifs.record` from any automation, script,
  or service call:

```yaml
action: vision_gifs.record
data:
  camera_entity: camera.front_door
  duration: 10
response_variable: gif_result
```

### 4. Find the GIF

The response contains `gif_path`, for example:

```json
{
  "clip_id": "0b7f3c1e-2f7a-4e5c-9d38-6f1a8b2c3d4e",
  "camera_entity": "camera.front_door",
  "gif_path": "/media/vision_gifs/gifs/0b7f3c1e-2f7a-4e5c-9d38-6f1a8b2c3d4e.gif",
  "status": "ready"
}
```

Browse it in **Media → Local media → `vision_gifs` → `gifs`** (or under the
configured `media_dir`), or include `gif_path` in a notification. The original
MP4 clip is stored under `clips_dir` and removed according to retention or
`delete_clips_after_conversion`.

Optional: attach the GIF to a stable name with `vision_gifs.attach` when
another automation or dashboard needs a predictable file name:

```yaml
- action: vision_gifs.attach
  data:
    camera_entity: camera.front_door
    key_frame: front_door_latest
  response_variable: attachment
```

The file is stored as
`<media_dir>/gifs/front_door.front_door_latest.gif`; attach must run within
180 seconds after the GIF finished.

### 5. Notification options

The direct automation examples include an optional notification action. Pick
the target that fits your installation:

| Option | Dependency | Behaviour |
|---|---|---|
| `notify.notify` / mobile app | Your notify service | Sends a push message or chat message; credentials stay in your own notify integration. |
| `persistent_notification.create` | None (Home Assistant core) | Shows a message in the Home Assistant notification center (bell icon) with a link to the GIF path. It stays until dismissed. |
| `telegram_bot.send_animation` | Telegram Bot integration | Sends the recorded GIF file (`gif_path`) as an animated Telegram message; add title/caption as needed. |

For a built-in, zero-dependency notification example, use
[`examples/record-on-motion-persistent-notification.yaml`](../examples/record-on-motion-persistent-notification.yaml).
For Telegram, use
[`examples/record-on-motion-telegram.yaml`](../examples/record-on-motion-telegram.yaml)
after configuring the Telegram Bot integration. For other push targets,
replace the notification action with your own `notify.*` service.

## Path B — LLM Vision event → analysis + GIF

Use this path when LLM Vision should describe the event and store it in its
timeline. The bundle includes a dashboard card that displays each timeline
event together with the attached animated GIF and the complete LLM description.
No patched LLM Vision is needed.

### 1. Prepare LLM Vision

Install and configure LLM Vision separately, including a provider/model and
the timeline. The following examples use these official LLM Vision services:

- `llmvision.stream_analyzer` — analyze a short stream recording;
- `store_in_timeline: true` — store the title and description in the official
  timeline API;
- `generate_title: true` — create a concise event title.

The Vision GIFs integration never accesses LLM Vision's database. It only
passes the returned `key_frame` to `vision_gifs.attach`.

### 2. Full automation example

The complete ready-to-copy file is
[`examples/llm-vision-attach.yaml`](../examples/llm-vision-attach.yaml):

```yaml
- alias: Attach Vision GIFs preview to LLM Vision key frame
  description: Record a GIF, analyze the event with LLM Vision, and attach the GIF to the returned key frame.
  mode: single
  max_exceeded: silent
  triggers:
    - trigger: state
      entity_id: binary_sensor.front_door_motion
      from: "off"
      to: "on"
  conditions: []
  actions:
    - parallel:
        - alias: Record GIF preview
          action: vision_gifs.record
          data:
            camera_entity: camera.front_door
            duration: 15
          response_variable: gif_result
          continue_on_error: true

        - alias: Analyze event with LLM Vision
          action: llmvision.stream_analyzer
          data:
            image_entity:
              - camera.front_door
            duration: 10
            provider: your_provider
            model: your_model
            message: Describe what happened at the front door.
            max_frames: 3
            store_in_timeline: true
            generate_title: true
          response_variable: response
          continue_on_error: true

    - alias: Attach GIF to LLM Vision key frame
      if:
        - condition: template
          value_template: >-
            {{ gif_result is defined
               and gif_result is not none
               and gif_result.status | default('') == 'ready'
               and response is defined
               and response is not none
               and response.key_frame | default('') != '' }}
      then:
        - action: vision_gifs.attach
          data:
            camera_entity: camera.front_door
            key_frame: "{{ response.key_frame }}"
          response_variable: gif_attachment
```

Notes:

- `vision_gifs.record` and `llmvision.stream_analyzer` run in parallel so the
  GIF and the AI description cover the same moments. `vision_gifs.attach` runs
  after both finish; it needs a ready GIF for the **same camera** and picks the
  newest unattached, finished GIF of that camera within 180 seconds.
- Use `response.key_frame` from `llmvision.stream_analyzer`. The integration
  renames the GIF to `<camera_slug>.<keyframe_stem>.gif` and the timeline event
  keeps the LLM Vision key frame.
- If LLM Vision takes more than 180 seconds after the GIF finished,
  `vision_gifs.attach` returns `attached: false`; shorten the prompt/model time
  or increase the recording duration.
- If you use the LLM Vision `event_summary` blueprint, enable its timeline
  storage (`store_in_timeline: true`) and add the `additional_actions` snippet
  shown in the comments of
  [`examples/llm-vision-attach.yaml`](../examples/llm-vision-attach.yaml).
- The event is stored with its LLM title and description only if
  `store_in_timeline: true` is set. Without it, the dashboard card has no event
  to display.

### 3. Add the bundled gallery card

The integration bundles `custom:vision-gallery-card` and loads it as a frontend
module automatically. **Do not install a separate card or add a Lovelace
resource** — the card is already available after the integration loads (reload
your browser once after installing or updating).

Add the card to any dashboard:

```yaml
type: custom:vision-gallery-card
header: LLM Vision events
limit: 8
days: 7
cameras: []
media_ratio: 40
```

A fuller sample dashboard is in
[`examples/llm-vision-dashboard.yaml`](../examples/llm-vision-dashboard.yaml).

Card options:

| Option | Default | Description |
|---|---|---|
| `header` | `AI Analysis` | Card title; set to an empty string to hide it. |
| `limit` | `8` | Number of timeline events to fetch. |
| `days` | `7` | Only show events from the last N days. |
| `cameras` | `[]` | Optional list of `camera.*` entity IDs to filter events. |
| `media_ratio` | `—` (max 280 px) | Percentage of each desktop event row used by the image column (clamped to 10–90); the text column takes the rest. Omit to keep the default layout. On screens ≤ 600 px the layout stacks vertically. |
| `media_root` | `vision_gifs` | Folder below the Home Assistant local media source (`/media`) that contains `gifs/`. Set it to the `media_dir` path relative to `/media` if you changed the default. |

The card reads `/api/llmvision/timeline/events?limit=...&days=...` using the
logged-in Home Assistant user and resolves GIFs through `media_source` under
`<media_root>/gifs`. It does not read `events.db` and does not patch LLM Vision.
If `media_dir` is outside the local media source mapping, the card cannot resolve
the GIF and falls back to the key frame.

Each event entry shows:

- title, camera name and local event time;
- the complete LLM-generated description;
- the animated GIF if `vision_gifs.attach` found one;
- the LLM Vision key frame as a fallback if no GIF exists.

Clicking an entry opens a fullscreen viewer with wheel/pinch zoom, drag pan,
and download. Press `Escape`, click the backdrop, or use the browser back
button to close it.

### 4. How event and GIF are joined

1. `llmvision.stream_analyzer` stores an event with `key_frame` such as
   `/media/llmvision/snapshots/64bbf847-camera0.jpg` and the LLM description.
2. `vision_gifs.attach` renames the newest GIF of the event camera to
   `<media_dir>/gifs/<camera_slug>.<keyframe_stem>.gif`.
3. The card normalizes the key frame to
   `<media_root>/gifs/<camera_slug>.<keyframe_stem>.gif` and resolves it through
   `media_source/resolve_media`. If the file does not exist, it falls back to
   the key-frame image returned by LLM Vision.

The integration also supports events whose `key_frame` itself points directly
to a `.gif` file.

### 5. Troubleshooting

| Symptom | Check |
|---|---|
| Card shows “No events found” | Is `store_in_timeline: true` set in `llmvision.stream_analyzer`? Is the event in the LLM Vision timeline? Is it within `days`? |
| Event shows only a still image | Did `vision_gifs.attach` run successfully (`attached: true`)? Did it run within 180 seconds after the GIF finished? Is the camera entity identical in record, analyze and attach? |
| `attach` returns `attached: false` | Check the timing window, camera entity and the source GIF under `<media_dir>/gifs/`. |
| No “No activity” events appear | The card hides events whose titles match “no activity” / “keine Aktivität”. Write a descriptive prompt if you want an event for every trigger. |
| Card is missing after installation | Reload the browser after the integration has loaded. The integration serves `/vision_gifs/frontend/vision-gallery-card.js` automatically and registers it after the frontend starts; check the Home Assistant log for Vision GIFs frontend warnings. |
| Old GIF key-frame events | The card handles both JPG key frames with a separate attached GIF and direct GIF key frames. |

## Which path should I use?

- Use the **direct path** if you only need a short GIF and notifications. It
  has fewer moving parts and works without any LLM.
- Use the **LLM Vision path** if you want a searchable timeline with natural
  language titles/descriptions and the bundled event gallery with GIFs.
- Both paths can run side by side on different cameras or triggers. Direct
  recordings do not create LLM Vision events unless you explicitly call
  `llmvision.stream_analyzer`.
