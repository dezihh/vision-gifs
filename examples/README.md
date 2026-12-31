# Examples

Ready-to-adapt Home Assistant automation examples for Vision GIFs. All entity
IDs, provider names, and model names are generic placeholders; replace them
with the values from your own installation. See the main [README](../README.md)
for the integration, service fields, and storage details.

| File | Purpose |
|---|---|
| `record-on-motion.yaml` | Direct path: motion sensor triggers `vision_gifs.record`; sends an optional notification with `gif_path` when the GIF is ready. |
| `record-on-motion-persistent-notification.yaml` | Direct path notification: built-in Home Assistant notification-center message (bell icon), no extra dependency. |
| `record-on-motion-telegram.yaml` | Direct path notification: sends the recorded GIF file to Telegram with `telegram_bot.send_animation`; requires the Telegram Bot integration. |
| `record-on-doorbell.yaml` | Direct path: doorbell press triggers `vision_gifs.record`; notifies on success and on failure. |
| `llm-vision-attach.yaml` | LLM Vision path: blueprint `additional_actions` snippet (in comments) and a standalone automation that stores the event in the LLM Vision timeline, calls `vision_gifs.attach` with `key_frame`, and feeds the bundled `vision-gallery-card`. |
| `llm-vision-dashboard.yaml` | LLM Vision path: example dashboard with a live camera card and the bundled `vision-gallery-card`. |

The complete walkthroughs for both paths (direct and LLM Vision), including
camera setup, notification options, card behavior, and troubleshooting, are in
[`docs/usage-paths.md`](../docs/usage-paths.md).

LLM Vision is optional; the core recording, storage, and cleanup behavior works
without it. The LLM Vision example uses only official services and the official
timeline API; no patched LLM Vision is needed. Installation without a
Marketplace catalog entry is covered in the main [README](../README.md#installation).
