# Examples

Ready-to-adapt Home Assistant automation examples for Vision GIFs. All entity
IDs, provider names, and model names are generic placeholders; replace them
with the values from your own installation. See the main [README](../README.md)
for the integration, service fields, and storage details.

| File | Purpose |
|---|---|
| `record-on-motion.yaml` | Motion sensor triggers `vision_gifs.record`; sends an optional notification with `gif_path` when the GIF is ready. |
| `record-on-doorbell.yaml` | Doorbell press triggers `vision_gifs.record`; notifies on success and on failure. |
| `llm-vision-attach.yaml` | Optional LLM Vision adapter: blueprint `additional_actions` snippet (in comments) and a standalone automation that calls `vision_gifs.attach` with `key_frame` from the LLM Vision response. |

LLM Vision is optional; the core recording, storage, and cleanup behavior works
without it.
