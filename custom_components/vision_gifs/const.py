"""Constants for the Vision GIFs integration."""

DOMAIN = "vision_gifs"
NAME = "Vision GIFs"

CONF_MEDIA_DIR = "media_dir"
CONF_DURATION = "duration"
CONF_FPS = "fps"
CONF_WIDTH = "width"
CONF_RETENTION_DAYS = "retention_days"
CONF_CAMERAS = "cameras"

DEFAULT_MEDIA_DIR = "/media/vision_gifs"
DEFAULT_DURATION = 15
DEFAULT_FPS = 2
DEFAULT_WIDTH = 640
DEFAULT_RETENTION_DAYS = 7
DEFAULT_CAMERAS: list[str] = []

STABLE_INTERVAL = 0.5
STABLE_DURATION = 2.0
STABLE_TIMEOUT = 60.0
ATTACH_WINDOW = 180
FFMPEG_TIMEOUT = 60

MANIFEST_FILENAME = "manifest.json"
CLIPS_DIRNAME = "clips"
GIFS_DIRNAME = "gifs"
