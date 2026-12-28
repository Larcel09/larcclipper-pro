"""Lightweight 480p proxy video downloader & filmstrip thumbnail generator for Highlights Editor."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from .constants import SUBPROCESS_FLAGS
from .helpers import (
    build_ytdlp_base_env,
    build_ytdlp_common_args,
    resolve_managed_binary,
    run_hidden,
    validate_remote_media_url,
)

ProgressFn = Callable[[float, str], None]
LogFn = Callable[[str], None]

_PCT_RE = re.compile(r"\[download\]\s+(\d+(?:\.\d+)?)%")


def extract_filmstrip_thumbs(
    video_path: Path,
    thumbs_dir: Path,
    *,
    bin_dir: Optional[str | Path] = None,
    count: int = 12,
    duration: float = 0.0,
) -> List[str]:
    """Generate a compact strip of JPEG frames for the Highlights Editor timeline."""
    ffmpeg = resolve_managed_binary("ffmpeg", bin_dir)
    if ffmpeg is None or not video_path.is_file():
        return []

    thumbs_dir.mkdir(parents=True, exist_ok=True)
    existing = sorted(str(p) for p in thumbs_dir.glob("thumb_*.jpg"))
    if len(existing) >= max(4, count // 2):
        return existing

    # Compute fps to yield ~`count` evenly spaced frames across the whole video using keyframes only
    fps = max(0.01, count / max(duration, 12.0)) if duration > 0 else 0.1
    out_pattern = str(thumbs_dir / "thumb_%02d.jpg")
    resolved_video = video_path.resolve()
    cmd = [
        str(ffmpeg),
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-skip_frame",
        "nokey",
        "-i",
        str(resolved_video),
        "-vf",
        f"fps={fps:.5f},scale=240:-2",
        "-frames:v",
        str(count),
        "-q:v",
        "6",
        out_pattern,
    ]
    run_hidden(cmd, timeout=90.0)
    thumbs = sorted(str(p) for p in thumbs_dir.glob("thumb_*.jpg"))
    if not thumbs:
        # Fallback for short/intra-sparse clips where keyframe skipping yielded zero frames
        fallback_cmd = [
            str(ffmpeg),
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-i",
            str(resolved_video),
            "-vf",
            f"fps={fps:.5f},scale=240:-2",
            "-frames:v",
            str(count),
            "-q:v",
            "6",
            out_pattern,
        ]
        run_hidden(fallback_cmd, timeout=90.0)
        thumbs = sorted(str(p) for p in thumbs_dir.glob("thumb_*.jpg"))
    return thumbs


def download_proxy_video(
    url: str,
    session_dir: str | Path,
    *,
    bin_dir: Optional[str | Path] = None,
    cookies_path: Optional[str | Path] = None,
    duration: float = 0.0,
    on_progress: Optional[ProgressFn] = None,
    on_log: Optional[LogFn] = None,
) -> Dict[str, Any]:
    """Download a fast 480p MP4 proxy video into ``session_dir/proxy.mp4``."""
    sdir = Path(session_dir)
    sdir.mkdir(parents=True, exist_ok=True)
    proxy_path = sdir / "proxy.mp4"
    thumbs_dir = sdir / "thumbs"

    # Reuse cached proxy if already downloaded in this session
    if proxy_path.is_file() and proxy_path.stat().st_size > 10_000:
        if on_progress:
            on_progress(100.0, "Proxy video ready (cached)")
        thumbs = extract_filmstrip_thumbs(
            proxy_path, thumbs_dir, bin_dir=bin_dir, duration=duration
        )
        return {"proxy_path": str(proxy_path), "cached": True, "thumbs": thumbs}

    # Local source file: transcode fast 480p preview or hardlink/copy directly if already MP4
    if not url.startswith(("http://", "https://")) and Path(url).is_file():
        src = Path(url).resolve()
        ffmpeg = resolve_managed_binary("ffmpeg", bin_dir)
        if src.suffix.lower() == ".mp4" and src.stat().st_size <= 250 * 1024 * 1024:
            try:
                if proxy_path.exists():
                    proxy_path.unlink()
                os.link(str(src), str(proxy_path))
            except OSError:
                shutil.copy2(str(src), str(proxy_path))
        elif ffmpeg is not None:
            if on_log:
                on_log("Generating 480p preview proxy from local video...")
            if on_progress:
                on_progress(25.0, "Generating 480p preview proxy...")
            proc = run_hidden(
                [
                    str(ffmpeg),
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-y",
                    "-i",
                    str(src),
                    "-vf",
                    "scale=-2:480",
                    "-c:v",
                    "libx264",
                    "-preset",
                    "ultrafast",
                    "-crf",
                    "28",
                    "-c:a",
                    "aac",
                    "-b:a",
                    "96k",
                    "-movflags",
                    "+faststart",
                    str(proxy_path),
                ],
                timeout=300.0,
            )
            if proc.returncode != 0 or not proxy_path.is_file():
                if src.suffix.lower() == ".mp4":
                    shutil.copy2(str(src), str(proxy_path))
                else:
                    err = (proc.stderr or proc.stdout or f"exit {proc.returncode}").strip()
                    raise RuntimeError(f"Failed transcoding local preview proxy: {err[:240]}")
        elif src.suffix.lower() == ".mp4":
            shutil.copy2(str(src), str(proxy_path))
        else:
            raise RuntimeError("FFmpeg is required to preview non-MP4 local videos. Install FFmpeg in Settings -> Dependencies.")

        thumbs = extract_filmstrip_thumbs(
            proxy_path, thumbs_dir, bin_dir=bin_dir, duration=duration
        )
        if on_progress:
            on_progress(100.0, "Proxy video ready")
        return {"proxy_path": str(proxy_path), "cached": False, "thumbs": thumbs}

    url = validate_remote_media_url(url)
    ytdlp = resolve_managed_binary("yt-dlp", bin_dir)
    if ytdlp is None:
        raise RuntimeError("yt-dlp is not installed. Download it in Settings -> Dependencies.")

    if on_log:
        on_log("Downloading lightweight 480p proxy video for Highlights Editor preview...")
    if on_progress:
        on_progress(3.0, "Starting 480p proxy download...")

    fmt = (
        "bestvideo[height<=480][ext=mp4]+bestaudio[ext=m4a]/"
        "best[height<=480][ext=mp4]/"
        "best[height<=480]/best"
    )
    cmd = [
        str(ytdlp),
        *build_ytdlp_common_args(bin_dir=bin_dir, cookies_path=cookies_path),
        "--no-playlist",
        "--newline",
        "-f",
        fmt,
        "--merge-output-format",
        "mp4",
        "-o",
        str(proxy_path),
        "--",
        url,
    ]

    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=build_ytdlp_base_env(bin_dir),
        creationflags=SUBPROCESS_FLAGS,
    )

    last_lines: List[str] = []
    try:
        assert proc.stdout is not None
        for line in proc.stdout:
            stripped = line.strip()
            if not stripped:
                continue
            last_lines.append(stripped)
            if len(last_lines) > 20:
                last_lines.pop(0)
            m = _PCT_RE.search(stripped)
            if m and on_progress:
                pct = min(92.0, float(m.group(1)) * 0.9 + 2.0)
                on_progress(round(pct, 1), f"Downloading 480p proxy ({m.group(1)}%)...")

        ret = proc.wait(timeout=600)
    except Exception:
        try:
            proc.kill()
        except OSError:
            pass
        try:
            proc.wait(timeout=5)
        except Exception:
            pass
        raise
    finally:
        if proc.stdout:
            try:
                proc.stdout.close()
            except OSError:
                pass
    if ret != 0 or not proxy_path.is_file():
        tail = " | ".join(last_lines[-4:])
        raise RuntimeError(f"Proxy video download failed (exit {ret}): {tail[:300]}")

    if on_progress:
        on_progress(95.0, "Generating timeline filmstrip thumbnails...")
    thumbs = extract_filmstrip_thumbs(
        proxy_path, thumbs_dir, bin_dir=bin_dir, duration=duration
    )
    if on_progress:
        on_progress(100.0, "Proxy video ready")
    if on_log:
        on_log(f"480p proxy ready ({proxy_path.stat().st_size / (1024 * 1024):.1f} MB).")

    return {"proxy_path": str(proxy_path), "cached": False, "thumbs": thumbs}
