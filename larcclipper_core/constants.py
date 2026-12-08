"""Core constants, default paths, subprocess flags, and download URLs."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Dict, Tuple

APP_NAME = "LarcClipperPro"
APP_DISPLAY_NAME = "LarcClipper Pro"
APP_VERSION = "0.3.8"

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
    "streamer_split",
    "corner_pip",
    "original",
)

# Official dependency download URLs (all direct upstream, zero third-party proxies)
# Windows uses GyanD/codexffmpeg 8.1.2 full_build (GnuTLS TLS backend + stable 8.1 NVENC SDK 13.0)
# rather than BtbN Schannel/nightly builds; Linux uses BtbN stable n8.1 (NVENC SDK 13.0, driver >= 570).
DEPENDENCY_URLS_WIN64: Dict[str, str] = {
    "yt-dlp": "https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp.exe",
    "ffmpeg": "https://github.com/GyanD/codexffmpeg/releases/download/8.1.2/ffmpeg-8.1.2-full_build.zip",
    "deno": "https://github.com/denoland/deno/releases/latest/download/deno-x86_64-pc-windows-msvc.zip",
    "face_landmarker": (
        "https://storage.googleapis.com/mediapipe-models/"
        "face_landmarker/face_landmarker/float16/1/face_landmarker.task"
    ),
    # Optional on-demand offline transcription (excluded from core "all" onboarding)
    "whisper_cli": "https://github.com/ggml-org/whisper.cpp/releases/latest/download/whisper-bin-x64.zip",
    "whisper_model": "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-base.bin",
}

DEPENDENCY_URLS_LINUX: Dict[str, str] = {
    "yt-dlp": "https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp_linux",
    "ffmpeg": "https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-n8.1-latest-linux64-gpl-8.1.tar.xz",
    "deno": "https://github.com/denoland/deno/releases/latest/download/deno-x86_64-unknown-linux-gnu.zip",
    "face_landmarker": DEPENDENCY_URLS_WIN64["face_landmarker"],
    # whisper_cli prebuilt archive is Windows x64 only; ggml-base.bin model is cross-platform
    "whisper_model": DEPENDENCY_URLS_WIN64["whisper_model"],
}

FACE_LANDMARKER_FILENAME = "face_landmarker.task"
MIN_FACE_LANDMARKER_BYTES = 100_000  # Official float16 model is ~3.7 MB

WHISPER_DIRNAME = "whisper"
WHISPER_CLI_NAME = "whisper-cli"
WHISPER_MODEL_FILENAME = "ggml-base.bin"
MIN_WHISPER_MODEL_BYTES = 50_000_000  # Official ggml-base.bin is ~148 MB

DEFAULT_REPLIZ_BASE_URL = "https://api.repliz.com/public"

DEFAULT_CLIP_PADDING_BEFORE = 1.5
DEFAULT_CLIP_PADDING_AFTER = 2.5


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
    """Return the fixed managed ``bin`` folder next to the application executable.

    Resolution priority:
    1. ``LARCCLIPPER_BIN_DIR`` (explicit override from Tauri shell or tests)
    2. ``<LARCCLIPPER_LAUNCHER_DIR>/bin`` (Single-EXE SFX launcher folder)
    3. ``<sys.executable dir>/bin`` (frozen sidecar binary folder)
    4. ``<app_data_dir>/bin`` (development / fallback when exe folder is read-only)
    """
    explicit = os.environ.get("LARCCLIPPER_BIN_DIR", "").strip()
    if explicit:
        path = Path(explicit).expanduser()
        path.mkdir(parents=True, exist_ok=True)
        return path

    launcher_dir = os.environ.get("LARCCLIPPER_LAUNCHER_DIR", "").strip()
    if launcher_dir:
        candidate = Path(launcher_dir).expanduser() / "bin"
        try:
            candidate.mkdir(parents=True, exist_ok=True)
            return candidate
        except OSError:
            pass

    if getattr(sys, "frozen", False):
        candidate = Path(sys.executable).resolve().parent / "bin"
        try:
            candidate.mkdir(parents=True, exist_ok=True)
            return candidate
        except OSError:
            pass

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
