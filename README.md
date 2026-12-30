# Vision GIFs

Vision GIFs is a Home Assistant custom integration that creates
motion-triggered GIF previews for Home Assistant events. The core is generic
(motion, recording, GIF generation, storage); LLM Vision is an optional
integration point through key frames and is not required.

> Status: early development skeleton. The integration currently provides the
> Home Assistant config flow and setup/unload scaffolding only. The GIF
> pipeline is not implemented yet.

## Installation

### HACS

1. Open HACS in Home Assistant.
2. Add `https://github.com/dezihh/vision-gifs` as a custom repository of type
   **Integration**.
3. Install **Vision GIFs** and restart Home Assistant.

### Manual

Copy `custom_components/vision_gifs` into your Home Assistant configuration
directory under `custom_components/vision_gifs`, then restart Home Assistant.

## Configuration

1. Go to **Settings → Devices & services → Add integration**.
2. Search for **Vision GIFs**.
3. Confirm the integration name (default: `Vision GIFs`).

The integration is single-instance. Adding it a second time aborts with
`already_configured`.

## Limitations

- No GIF generation, recording, or storage pipeline yet.
- No services are registered yet.
- No entity platforms are provided yet.
- LLM Vision integration is planned as an optional adapter and is not required
  for the core feature set.

## LLM Vision (optional)

LLM Vision support is intended to be optional. The core integration works
without LLM Vision and without access to LLM Vision's `events.db`; any future
adapter will only consume key-frame references.

## License

MIT — see [LICENSE](LICENSE).
