# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller --onedir spec for LarcClipper Pro Python Core sidecar."""

from pathlib import Path
from PyInstaller.utils.hooks import collect_all, collect_data_files, collect_submodules

ROOT = Path(SPECPATH).resolve().parent

datas = []
binaries = []
hiddenimports = [
    "larcclipper_core",
    "larcclipper_core.sidecar",
    "larcclipper_core.portrait",
    "larcclipper_core.gpu",
    "larcclipper_core.dependencies",
    "larcclipper_core.highlight_finder",
    "larcclipper_core.clip_processor",
    "larcclipper_core.video_processor",
    "larcclipper_core.hook_generator",
    "larcclipper_core.caption_generator",
    "larcclipper_core.fonts",
    "larcclipper_core.sfx",
    "larcclipper_core.tts_generator",
    "larcclipper_core.watermark",
    "larcclipper_core.session",
    "larcclipper_core.youtube_profiles",
    "larcclipper_core.youtube_studio",
    "mediapipe",
    "mediapipe.tasks",
    "mediapipe.tasks.python",
    "mediapipe.tasks.python.vision",
    "mediapipe.tasks.python.core",
    "cv2",
    "PIL",
    "PIL.Image",
    "PIL.ImageDraw",
    "PIL.ImageFont",
    "openai",
    "edge_tts",
    "requests",
    "certifi",
    "playwright",
    "playwright.sync_api",
    "greenlet",
    "pyee",
]

for pkg in ("cv2", "certifi", "greenlet", "pyee"):
    d, b, h = collect_all(pkg)
    datas += d
    binaries += b
    hiddenimports += h

datas += collect_data_files("openai")
datas += collect_data_files("edge_tts")
datas += collect_data_files("playwright")

import playwright as _playwright_pkg

_playwright_driver_dir = Path(_playwright_pkg.__file__).resolve().parent / "driver"
if _playwright_driver_dir.is_dir():
    _has_pw_node = any(
        dst.replace("\\", "/").rstrip("/") == "playwright/driver"
        and Path(src).name.lower() in ("node.exe", "node")
        for src, dst in datas
    )
    _has_pw_cli = any(
        dst.replace("\\", "/").rstrip("/") == "playwright/driver/package"
        and Path(src).name == "cli.js"
        for src, dst in datas
    )
    if not (_has_pw_node and _has_pw_cli):
        datas.append((str(_playwright_driver_dir), "playwright/driver"))
_bundled_fonts_dir = ROOT / "assets" / "fonts"
if _bundled_fonts_dir.is_dir():
    datas.append((str(_bundled_fonts_dir), "assets/fonts"))
_bundled_sfx_dir = ROOT / "assets" / "sfx"
if _bundled_sfx_dir.is_dir():
    datas.append((str(_bundled_sfx_dir), "assets/sfx"))
hiddenimports += collect_submodules("larcclipper_core")
hiddenimports += collect_submodules("openai")
hiddenimports += collect_submodules("httpx")
hiddenimports += collect_submodules("httpcore")
hiddenimports += collect_submodules("pydantic")
hiddenimports += collect_submodules("edge_tts")
hiddenimports += collect_submodules("aiohttp")
hiddenimports += collect_submodules("playwright")

excludes = [
    "tkinter",
    "_tkinter",
    "matplotlib.tests",
    "scipy",
    "IPython",
    "jupyter",
    "notebook",
    "pytest",
    "pydoc",
    "email.test",
    "torch",
    "tensorflow",
    "yt_dlp",  # yt-dlp runs as managed on-demand external executable in AppData/bin
]

a = Analysis(
    [str(ROOT / "scripts" / "sidecar_entry.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[str(ROOT / "packaging")],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
    optimize=1,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="larcclipper-sidecar",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    disable_windowed_traceback=False,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="larcclipper-sidecar",
)
