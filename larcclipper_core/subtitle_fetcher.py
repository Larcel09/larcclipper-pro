"""Fetch video metadata, heatmap, and available subtitle tracks via managed yt-dlp or ffprobe."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from .helpers import (
    build_ytdlp_base_env,
    build_ytdlp_common_args,
    resolve_managed_binary,
    run_hidden,
    validate_remote_media_url,
)
from .prompts import LANGUAGE_NAMES

LogFn = Callable[[str], None]

_PRIORITY_LANGS = ("id", "en", "en-US", "en-GB", "ms", "es", "fr", "de", "ja", "ko")


def _label_for_lang(code: str, info_list: Any) -> str:
    if isinstance(info_list, list):
        for entry in info_list:
            if isinstance(entry, dict) and entry.get("name"):
                return str(entry["name"])
    base = code.lower().split("-")[0].split("_")[0]
    return LANGUAGE_NAMES.get(base, code.upper())


def _rank_lang(code: str) -> tuple[int, str]:
    low = code.lower()
    for i, pref in enumerate(_PRIORITY_LANGS):
        if low == pref.lower() or low.startswith(f"{pref.lower()}-"):
            return (i, low)
    return (99, low)


def _extract_tracks(raw_map: Any, auto: bool) -> List[Dict[str, Any]]:
    if not isinstance(raw_map, dict):
        return []
    tracks: List[Dict[str, Any]] = []
    for code, formats in raw_map.items():
        if not code or code == "live_chat":
            continue
        exts = []
        if isinstance(formats, list):
            exts = sorted({str(f.get("ext", "")) for f in formats if isinstance(f, dict) and f.get("ext")})
        tracks.append(
            {
                "code": code,
                "name": _label_for_lang(code, formats),
                "auto": auto,
                "formats": exts,
                "has_json3": "json3" in exts,
            }
        )
    tracks.sort(key=lambda t: _rank_lang(t["code"]))
    return tracks


def inspect_local_video(
    file_path: str | Path,
    bin_dir: Optional[str | Path] = None,
) -> Dict[str, Any]:
    """Probe a local video file with managed ffprobe."""
    path = Path(str(file_path)).resolve()
    if not path.is_file():
        raise FileNotFoundError(f"Local video file not found: {path}")

    ffprobe = resolve_managed_binary("ffprobe", bin_dir)
    duration = 0.0
    width = 0
    height = 0
    fps = 30.0
    has_audio = False

    if ffprobe is not None:
        proc = run_hidden(
            [
                str(ffprobe),
                "-v",
                "quiet",
                "-print_format",
                "json",
                "-show_format",
                "-show_streams",
                str(path),
            ],
            timeout=20.0,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            data = json.loads(proc.stdout)
            fmt = data.get("format") or {}
            duration = float(fmt.get("duration") or 0.0)
            for stream in data.get("streams") or []:
                ctype = stream.get("codec_type")
                if ctype == "video" and width == 0:
                    width = int(stream.get("width") or 0)
                    height = int(stream.get("height") or 0)
                    for raw_rate in (stream.get("avg_frame_rate"), stream.get("r_frame_rate")):
                        r_rate = str(raw_rate or "").strip()
                        if "/" in r_rate:
                            num_s, den_s = r_rate.split("/", 1)
                            try:
                                num, den = float(num_s), float(den_s)
                                if den > 0 and num > 0:
                                    fps = num / den
                                    break
                            except ValueError:
                                continue
                elif ctype == "audio":
                    has_audio = True

    return {
        "source_type": "local",
        "video_id": path.stem,
        "url": str(path),
        "title": path.stem,
        "channel": "Local Video",
        "duration": round(duration, 2),
        "thumbnail": "",
        "description": "",
        "width": width,
        "height": height,
        "fps": round(fps, 3),
        "has_audio": has_audio,
        "heatmap": [],
        "subtitles": [],
        "automatic_captions": [],
        "recommended_subtitle": None,
    }


def fetch_video_subtitles(
    url: str,
    *,
    bin_dir: Optional[str | Path] = None,
    cookies_path: Optional[str | Path] = None,
    on_log: Optional[LogFn] = None,
) -> Dict[str, Any]:
    """Fetch video metadata, heatmap, and available subtitle languages for a URL or local file."""
    target = (url or "").strip()
    if not target:
        raise ValueError("Video URL or local path is required.")

    # Handle local video path seamlessly
    if not target.startswith(("http://", "https://")) and Path(target).is_file():
        return inspect_local_video(target, bin_dir=bin_dir)

    target = validate_remote_media_url(target)
    ytdlp = resolve_managed_binary("yt-dlp", bin_dir)
    if ytdlp is None:
        raise RuntimeError(
            "yt-dlp is not installed. Download it first in Settings -> Dependencies."
        )

    if on_log:
        on_log(f"Inspecting video metadata & subtitle tracks for {target} ...")

    cmd = [
        str(ytdlp),
        *build_ytdlp_common_args(bin_dir=bin_dir, cookies_path=cookies_path),
        "--dump-single-json",
        "--skip-download",
        "--no-playlist",
        "--",
        target,
    ]
    proc = run_hidden(cmd, env=build_ytdlp_base_env(bin_dir), timeout=90.0)
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or f"yt-dlp failed ({proc.returncode})").strip()
        raise RuntimeError(f"Failed to fetch video info: {err[:400]}")

    info = json.loads(proc.stdout)
    manual = _extract_tracks(info.get("subtitles"), auto=False)
    auto = _extract_tracks(info.get("automatic_captions"), auto=True)

    # Prefer manual subtitle matching video language or priority list, then auto caption
    video_lang = str(info.get("language") or "").strip()
    recommended: Optional[str] = None
    if manual:
        if video_lang and any(t["code"].lower().startswith(video_lang.lower()) for t in manual):
            recommended = next(t["code"] for t in manual if t["code"].lower().startswith(video_lang.lower()))
        else:
            recommended = manual[0]["code"]
    elif auto:
        if video_lang and any(t["code"].lower().startswith(video_lang.lower()) for t in auto):
            recommended = next(t["code"] for t in auto if t["code"].lower().startswith(video_lang.lower()))
        else:
            recommended = auto[0]["code"]

    heatmap_raw = info.get("heatmap") or []
    heatmap = [
        {
            "start_time": float(p.get("start_time", 0.0)),
            "end_time": float(p.get("end_time", 0.0)),
            "value": float(p.get("value", 0.0)),
        }
        for p in heatmap_raw
        if isinstance(p, dict)
    ]

    if on_log:
        on_log(
            f"Loaded '{info.get('title', 'Untitled')}' "
            f"({len(manual)} manual, {len(auto)} auto subtitle tracks)."
        )

    return {
        "source_type": "url",
        "video_id": str(info.get("id") or "video"),
        "url": str(info.get("webpage_url") or target),
        "title": str(info.get("title") or "Untitled Video"),
        "channel": str(info.get("channel") or info.get("uploader") or ""),
        "duration": float(info.get("duration") or 0.0),
        "thumbnail": str(info.get("thumbnail") or ""),
        "description": str(info.get("description") or "")[:1500],
        "language": video_lang,
        "heatmap": heatmap,
        "subtitles": manual,
        "automatic_captions": auto,
        "recommended_subtitle": recommended,
    }
