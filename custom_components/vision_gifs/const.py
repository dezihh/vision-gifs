"""Constants for the Vision GIFs integration."""

import re

DOMAIN = "vision_gifs"
NAME = "Vision GIFs"

CONF_MEDIA_DIR = "media_dir"
CONF_CLIPS_DIR = "clips_dir"
CONF_DELETE_CLIPS_AFTER_CONVERSION = "delete_clips_after_conversion"
CONF_DURATION = "duration"
CONF_FPS = "fps"
CONF_WIDTH = "width"
CONF_RETENTION_DAYS = "retention_days"
CONF_CAMERAS = "cameras"

DEFAULT_MEDIA_DIR = "/media/vision_gifs"
# Empty means "<media_dir>/clips"; resolved in get_options and the pipeline.
DEFAULT_CLIPS_DIR = ""
DEFAULT_DELETE_CLIPS_AFTER_CONVERSION = False
DEFAULT_DURATION = 15
DEFAULT_FPS = 2
DEFAULT_WIDTH = 640
DEFAULT_RETENTION_DAYS = 7
DEFAULT_CAMERAS: list[str] = []

CAMERA_ENTITY_RE = re.compile(r"^camera\.[a-z0-9_]+\Z")
MIN_DURATION = 2
MAX_DURATION = 120
MIN_FPS = 1
MAX_FPS = 15
MIN_WIDTH = 160
MAX_WIDTH = 1920
MIN_RETENTION_DAYS = 1
MAX_RETENTION_DAYS = 90

STABLE_INTERVAL = 0.5
STABLE_DURATION = 2.0
STABLE_TIMEOUT = 60.0
ATTACH_WINDOW = 180
FFMPEG_TIMEOUT = 60

MANIFEST_FILENAME = "manifest.json"
CLIPS_DIRNAME = "clips"
GIFS_DIRNAME = "gifs"
