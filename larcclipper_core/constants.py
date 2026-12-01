"""Core constants, default paths, subprocess flags, and download URLs."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Dict, Tuple

APP_NAME = "LarcClipperPro"
APP_DISPLAY_NAME = "LarcClipper Pro"
APP_VERSION = "0.2.0"

SUBPROCESS_FLAGS: int = (
    getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    if sys.platform == "win32"
    else 0
)

ASPECT_DIMENSIONS: Dict[str, Tuple[int, int]] = {
    "9:16": (1080, 1920),
    "1:1": (1080, 1080),
    "4:5": (1080, 1350),
    "16:9": (1920, 1080),
    "4:3": (1440, 1080),
}

REFRAME_MODES = (
    "face_tracking",
    "center_blur",
    "center_black",
    "split_screen",
    "corner_pip",
)

# Official dependency download URLs (all direct upstream, zero third-party proxies)
DEPENDENCY_URLS_WIN64: Dict[str, str] = {
    "yt-dlp": "https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp.exe",
    "ffmpeg": "https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip",
    "deno": "https://github.com/denoland/deno/releases/latest/download/deno-x86_64-pc-windows-msvc.zip",
    "face_landmarker": (
        "https://storage.googleapis.com/mediapipe-models/"
        "face_landmarker/face_landmarker/float16/1/face_landmarker.task"
    ),
}

DEPENDENCY_URLS_LINUX: Dict[str, str] = {
    "yt-dlp": "https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp_linux",
    "ffmpeg": "https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-linux64-gpl.tar.xz",
    "deno": "https://github.com/denoland/deno/releases/latest/download/deno-x86_64-unknown-linux-gnu.zip",
    "face_landmarker": DEPENDENCY_URLS_WIN64["face_landmarker"],
}

FACE_LANDMARKER_FILENAME = "face_landmarker.task"
MIN_FACE_LANDMARKER_BYTES = 100_000  # Official float16 model is ~3.7 MB

DEFAULT_REPLIZ_BASE_URL = "https://api.repliz.com/public"

DEFAULT_CLIP_PADDING_BEFORE = 1.0
DEFAULT_CLIP_PADDING_AFTER = 1.0


def get_app_data_dir() -> Path:
    """Return the persistent per-user LarcClipper Pro data directory.

    Honors ``LARCCLIPPER_DATA_DIR`` when set (useful for tests/isolation).
    """
    override = os.environ.get("LARCCLIPPER_DATA_DIR", "").strip()
    if override:
        base = Path(override)
    elif sys.platform == "win32":
        local_app_data = os.environ.get("LOCALAPPDATA")
        if local_app_data:
            base = Path(local_app_data) / APP_NAME
        else:
            base = Path.home() / "AppData" / "Local" / APP_NAME
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support" / APP_NAME
    else:
        xdg = os.environ.get("XDG_DATA_HOME")
        base = (Path(xdg) if xdg else Path.home() / ".local" / "share") / APP_NAME

    base.mkdir(parents=True, exist_ok=True)
    return base


def get_default_binaries_dir() -> Path:
    """Return the managed external binaries folder (%LOCALAPPDATA%\\LarcClipperPro\\bin)."""
    path = get_app_data_dir() / "bin"
    path.mkdir(parents=True, exist_ok=True)
    return path


def get_default_sessions_dir() -> Path:
    """Return the persistent clipping sessions folder."""
    path = get_app_data_dir() / "sessions"
    path.mkdir(parents=True, exist_ok=True)
    return path


def get_cookies_path() -> Path:
    """Return the persisted YouTube Netscape cookies.txt path."""
    return get_app_data_dir() / "cookies.txt"


def get_config_path() -> Path:
    """Return the persisted config.json path."""
    return get_app_data_dir() / "config.json"


def get_dependency_urls() -> Dict[str, str]:
    """Return platform-appropriate official dependency URLs."""
    if sys.platform == "win32":
        return dict(DEPENDENCY_URLS_WIN64)
    return dict(DEPENDENCY_URLS_LINUX)
