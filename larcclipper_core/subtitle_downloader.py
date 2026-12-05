"""Download YouTube/web subtitles (.srt and word-level .json3) via managed yt-dlp."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from .helpers import (
    build_ytdlp_base_env,
    build_ytdlp_common_args,
    format_srt_timestamp,
    resolve_managed_binary,
    run_hidden,
)
from .json3_parser import parse_json3_file, words_from_srt_segments
from .srt_parser import parse_srt_file

LogFn = Callable[[str], None]


def _pick_best_subtitle_file(
    folder: Path,
    patterns: tuple[str, ...],
    preferred_lang: Optional[str] = None,
) -> Optional[Path]:
    candidates: list[Path] = []
    for pat in patterns:
        candidates.extend(folder.glob(pat))
    if not candidates:
        return None

    pref = (preferred_lang or "").strip().lower()
    pref_base = pref.split("-")[0].split("_")[0] if pref else ""

    def rank(p: Path) -> tuple[int, float]:
        # yt-dlp names files like `sub.<lang>.srt` or `sub.<lang>-orig.json3`
        parts = p.name.lower().split(".")
        file_lang = parts[1] if len(parts) >= 3 else ""
        file_base = file_lang.split("-")[0].split("_")[0] if file_lang else ""
        tier = 4
        if pref and pref not in ("all", "auto"):
            if file_lang == pref:
                tier = 0
            elif file_base == pref_base or file_lang.startswith(f"{pref}-") or file_lang.startswith(f"{pref}_"):
                tier = 1
            elif file_base == "en":
                tier = 2
            else:
                tier = 3
        elif file_base == "id":
            tier = 0
        elif file_base == "en":
            tier = 1
        return (tier, -p.stat().st_mtime)

    candidates.sort(key=rank)
    return candidates[0]


def download_subtitles(
    url: str,
    session_dir: str | Path,
    *,
    subtitle_lang: str = "id",
    bin_dir: Optional[str | Path] = None,
    cookies_path: Optional[str | Path] = None,
    local_srt_path: Optional[str | Path] = None,
    on_log: Optional[LogFn] = None,
) -> Dict[str, Any]:
    """Download SRT + word-level JSON3 subtitles into ``session_dir`` and parse them."""
    sdir = Path(session_dir)
    sdir.mkdir(parents=True, exist_ok=True)
    subs_dir = sdir / "subtitles"
    subs_dir.mkdir(parents=True, exist_ok=True)

    # Local SRT file supplied directly (or sibling <video_stem>.srt/.vtt auto-discovered for local videos)
    resolved_local_srt: Optional[Path] = (
        Path(str(local_srt_path)) if (local_srt_path and Path(str(local_srt_path)).is_file()) else None
    )
    is_local_video = not (url or "").strip().startswith(("http://", "https://")) and Path(str(url or "")).is_file()
    if resolved_local_srt is None and is_local_video:
        vid_path = Path(str(url))
        lang_clean = (subtitle_lang or "id").strip()
        sibling_candidates = [
            vid_path.with_suffix(".srt"),
            vid_path.with_suffix(".vtt"),
            vid_path.parent / f"{vid_path.stem}.{lang_clean}.srt",
            vid_path.parent / f"{vid_path.stem}.{lang_clean}.vtt",
            vid_path.parent / f"{vid_path.stem}.id.srt",
            vid_path.parent / f"{vid_path.stem}.en.srt",
            vid_path.parent / f"{vid_path.stem}.id.vtt",
            vid_path.parent / f"{vid_path.stem}.en.vtt",
        ]
        for cand in sibling_candidates:
            if cand.is_file():
                resolved_local_srt = cand
                if on_log:
                    on_log(f"Auto-loaded local subtitle file: {cand.name}")
                break
        if resolved_local_srt is None:
            raise RuntimeError(
                f"Local video '{vid_path.name}' requires a subtitle file (.srt or .vtt). "
                f"Place '{vid_path.stem}.srt' next to the video or upload an .srt/.vtt file in Subtitle Source."
            )

    if resolved_local_srt is not None:
        dst = subs_dir / ("transcript.vtt" if resolved_local_srt.suffix.lower() == ".vtt" else "transcript.srt")
        shutil.copy2(str(resolved_local_srt), str(dst))
        segments = parse_srt_file(dst)
        words = words_from_srt_segments(segments)
        return {
            "srt_path": str(dst),
            "json3_path": None,
            "segments": segments,
            "words": words,
            "language": subtitle_lang,
        }

    ytdlp = resolve_managed_binary("yt-dlp", bin_dir)
    if ytdlp is None:
        raise RuntimeError("yt-dlp is not installed. Download it in Settings -> Dependencies.")

    lang = (subtitle_lang or "id").strip()
    lang_selector = f"{lang},{lang}.*,en,en.*" if lang not in ("all", "auto") else "id,id.*,en,en.*"
    env = build_ytdlp_base_env(bin_dir)
    common = build_ytdlp_common_args(bin_dir=bin_dir, cookies_path=cookies_path)

    # 1. Download raw JSON3 first for exact word-level caption timing
    if on_log:
        on_log(f"Downloading word-level subtitles ({lang})...")

    out_tmpl = str(subs_dir / "sub.%(ext)s")
    json3_cmd = [
        str(ytdlp),
        *common,
        "--skip-download",
        "--no-playlist",
        "--write-subs",
        "--write-auto-subs",
        "--sub-langs",
        lang_selector,
        "--sub-format",
        "json3",
        "-o",
        out_tmpl,
        "--",
        url,
    ]
    run_hidden(json3_cmd, env=env, timeout=90.0)
    json3_file = _pick_best_subtitle_file(subs_dir, ("*.json3",), preferred_lang=lang)

    # 2. Download SRT (or VTT converted to SRT) for clean AI transcript segmentation
    srt_cmd = [
        str(ytdlp),
        *common,
        "--skip-download",
        "--no-playlist",
        "--write-subs",
        "--write-auto-subs",
        "--sub-langs",
        lang_selector,
        "--sub-format",
        "srt/vtt/best",
        "--convert-subs",
        "srt",
        "-o",
        out_tmpl,
        "--",
        url,
    ]
    proc_srt = run_hidden(srt_cmd, env=env, timeout=90.0)
    srt_file = _pick_best_subtitle_file(subs_dir, ("*.srt", "*.vtt"), preferred_lang=lang)

    segments = parse_srt_file(srt_file) if srt_file else []
    words = parse_json3_file(json3_file) if json3_file else []

    # Synthesize segments from json3 if SRT conversion failed (e.g. ffmpeg not installed yet)
    if not segments and words:
        chunk: list[Dict[str, Any]] = []
        chunk_start = words[0]["start"]
        for w in words:
            chunk.append(w)
            if len(chunk) >= 12 or (w["end"] - chunk_start) >= 4.0:
                segments.append(
                    {
                        "index": len(segments) + 1,
                        "start": chunk_start,
                        "end": w["end"],
                        "start_time": format_srt_timestamp(chunk_start),
                        "end_time": format_srt_timestamp(w["end"]),
                        "text": " ".join(c["word"] for c in chunk),
                    }
                )
                chunk = []
                chunk_start = w["end"]
        if chunk:
            segments.append(
                {
                    "index": len(segments) + 1,
                    "start": chunk_start,
                    "end": chunk[-1]["end"],
                    "start_time": format_srt_timestamp(chunk_start),
                    "end_time": format_srt_timestamp(chunk[-1]["end"]),
                    "text": " ".join(c["word"] for c in chunk),
                }
            )

    if not words and segments:
        words = words_from_srt_segments(segments)

    if not segments:
        err = (proc_srt.stderr or proc_srt.stdout or "").strip()
        raise RuntimeError(
            f"No subtitles could be downloaded for language '{lang}'. "
            f"Try another subtitle language or configure YouTube cookies. {err[:240]}"
        )

    if on_log:
        on_log(
            f"Subtitles ready: {len(segments)} transcript lines, {len(words)} word-level timestamps."
        )

    return {
        "srt_path": str(srt_file) if srt_file else None,
        "json3_path": str(json3_file) if json3_file else None,
        "segments": segments,
        "words": words,
        "language": lang,
    }
