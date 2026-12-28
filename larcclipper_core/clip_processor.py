"""End-to-end per-clip rendering pipeline (download/cut -> reframe -> hooks/captions -> master.mp4)."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from .caption_generator import generate_ass_captions
from .constants import (
    ASPECT_DIMENSIONS,
    DEFAULT_CLIP_PADDING_AFTER,
    DEFAULT_CLIP_PADDING_BEFORE,
    SUBPROCESS_FLAGS,
)
from .gpu import detect_gpu
from .helpers import (
    build_ytdlp_base_env,
    build_ytdlp_common_args,
    parse_timestamp_to_seconds,
    resolve_managed_binary,
    run_hidden,
    sanitize_filename,
    validate_remote_media_url,
)
from .hook_generator import generate_hook_overlay
from .json3_parser import slice_words
from .sfx import resolve_sfx_path
from .srt_parser import slice_segments
from .tts_generator import synthesize_hook_tts
from .video_processor import (
    composite_overlays_and_captions,
    generate_clip_thumbnail,
    merge_clips,
    probe_media_info,
    reframe_video,
)
from .watermark import generate_credit_watermark, prepare_logo_watermark, resolve_credit_text

LogFn = Callable[[str], None]
ClipProgressFn = Callable[[str, int, int, float, str, str], None]


def compute_render_fingerprint(
    start_sec: float,
    end_sec: float,
    opts: Dict[str, Any],
    hook_text: str = "",
) -> str:
    """Return deterministic SHA-256 hex digest covering clip bounds, hook text, and all Style Studio options."""
    raw_size = opts.get("caption_font_size")
    if raw_size is None:
        raw_size = opts.get("caption_size")
    raw_pos_y = opts.get("caption_pos_y")
    raw_hook_dur = opts.get("hook_duration")
    raw_logo_scale = opts.get("logo_scale")
    raw_logo_op = opts.get("logo_opacity")
    raw_credit_op = opts.get("credit_opacity")
    raw_smoothing = opts.get("smoothing")
    raw_voice_boost = opts.get("voice_boost")
    raw_hook_scale = opts.get("hook_scale")
    raw_hook_pos_x = opts.get("hook_pos_x")
    raw_hook_pos_y = opts.get("hook_pos_y")
    raw_hook_tts_rate = opts.get("hook_tts_rate")
    raw_hook_tts_vol = opts.get("hook_tts_volume")

    payload = {
        "win_start": round(float(start_sec), 3),
        "win_end": round(float(end_sec), 3),
        "hook_text": str(hook_text if hook_text else opts.get("hook_text") or "").strip(),
        "aspect_ratio": str(opts.get("aspect_ratio") or "9:16").strip(),
        "reframe_mode": str(opts.get("reframe_mode") or "face_tracking").strip().lower(),
        "smoothing": round(float(75.0 if raw_smoothing is None else raw_smoothing), 3),
        "auto_split_2": bool(opts.get("auto_split_2", False)),
        "facecam_corner": str(opts.get("facecam_corner") or "bottom-right").strip().lower(),
        "quality": str(opts.get("quality") or "balanced").strip().lower(),
        "captions_enabled": bool(opts.get("captions_enabled", True)),
        "caption_style": str(opts.get("caption_style") or "viral_pop").strip().lower(),
        "caption_font": str(opts.get("caption_font") or "").strip(),
        "caption_size": int(raw_size) if raw_size is not None else None,
        "caption_pos_y": round(float(raw_pos_y), 3) if raw_pos_y is not None else None,
        "caption_position": str(opts.get("caption_position") or "bottom").strip().lower(),
        "caption_primary_color": str(opts.get("caption_primary_color") or "").strip().upper(),
        "caption_highlight_color": str(opts.get("caption_highlight_color") or "").strip().upper(),
        "caption_outline_color": str(opts.get("caption_outline_color") or "").strip().upper(),
        "caption_case": str(opts.get("caption_case") or "").strip().lower(),
        "caption_uppercase": opts.get("caption_uppercase"),
        "caption_words_per_line": opts.get("caption_words_per_line"),
        "one_line_strict": bool(opts.get("one_line_strict", False)),
        "sync_offset": round(float(opts.get("sync_offset", 0.0) or 0.0), 3),
        "auto_emoji": bool(opts.get("auto_emoji", False)),
        "highlight_keywords": bool(opts.get("highlight_keywords", False)),
        "translate_lang": str(opts.get("translate_lang") or "none").strip().lower(),
        "hook_enabled": bool(opts.get("hook_enabled", True)),
        "hook_style": str(opts.get("hook_style") or "bold_headline").strip().lower(),
        "hook_duration": round(float(3.5 if raw_hook_dur is None else raw_hook_dur), 3),
        "hook_accent_color": str(opts.get("hook_accent_color") or "#FACC15").strip().upper(),
        "hook_scale": round(float(100.0 if raw_hook_scale is None else raw_hook_scale), 3),
        "hook_pos_x": round(float(50.0 if raw_hook_pos_x is None else raw_hook_pos_x), 3),
        "hook_pos_y": round(float(8.0 if raw_hook_pos_y is None else raw_hook_pos_y), 3),
        "hook_sfx_preset": str(opts.get("hook_sfx_preset") or "").strip().lower(),
        "hook_tts_enabled": bool(opts.get("hook_tts_enabled", False)),
        "hook_tts_provider": str(opts.get("hook_tts_provider") or "edge").strip().lower(),
        "hook_tts_voice": str(opts.get("hook_tts_voice") or "").strip(),
        "hook_tts_rate": int(round(float(105 if raw_hook_tts_rate is None else raw_hook_tts_rate))),
        "hook_tts_volume": round(float(1.1 if raw_hook_tts_vol is None else raw_hook_tts_vol), 3),
        "logo_path": str(opts.get("logo_path") or "").strip(),
        "logo_position": str(opts.get("logo_position") or "top-right").strip().lower(),
        "logo_scale": round(float(14.0 if raw_logo_scale is None else raw_logo_scale), 3),
        "logo_opacity": round(float(0.85 if raw_logo_op is None else raw_logo_op), 3),
        "watermark_text": str(opts.get("watermark_text") or "").strip(),
        "watermark_position": str(opts.get("watermark_position") or opts.get("logo_position") or "top-right").strip().lower(),
        "credit_enabled": bool(opts.get("credit_enabled", False)),
        "credit_text": str(opts.get("credit_text") or "").strip(),
        "credit_prefix": str(opts.get("credit_prefix") or "Source: "),
        "credit_position": str(opts.get("credit_position") or "bottom-right").strip().lower(),
        "credit_opacity": round(float(0.72 if raw_credit_op is None else raw_credit_op), 3),
        "bgm_path": str(opts.get("bgm_path") or "").strip(),
        "bgm_volume": round(float(opts.get("bgm_volume", 0.0) or 0.0), 4),
        "bgm_start": round(float(opts.get("bgm_start", 0.0) or 0.0), 3),
        "bgm_fade": bool(opts.get("bgm_fade", True)),
        "sfx_path": str(opts.get("sfx_path") or "").strip(),
        "sfx_volume": round(float(opts.get("sfx_volume", 0.0) or 0.0), 4),
        "voice_boost": round(float(1.0 if raw_voice_boost is None else raw_voice_boost), 3),
    }
    canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def compute_padded_window(
    start_sec: float,
    end_sec: float,
    *,
    padding_before: float = DEFAULT_CLIP_PADDING_BEFORE,
    padding_after: float = DEFAULT_CLIP_PADDING_AFTER,
    video_duration: float = 0.0,
) -> Tuple[float, float]:
    """Apply lead-in and tail-out padding clamped to [0, video_duration]."""
    dur = max(0.0, float(video_duration or 0.0))
    s = max(0.0, float(start_sec) - max(0.0, float(padding_before)))
    e = float(end_sec) + max(0.0, float(padding_after))
    if dur > 0:
        e = min(dur, e)
        if s >= dur:
            s = max(0.0, dur - 5.0)
        if e <= s:
            e = min(dur, s + 5.0)
            if e <= s:
                s = max(0.0, dur - 1.0)
                e = dur
    elif e <= s:
        e = s + 5.0
    return round(s, 3), round(e, 3)


_DOWNLOAD_HEARTBEAT_INTERVAL_SEC = 15.0
_CACHED_FULL_VIDEO_MIN_BYTES = 10_000
_PCT_RE = re.compile(r"\[download\]\s+(\d+(?:\.\d+)?)%")
_HTTP_403_RE = re.compile(
    r"(?:http(?:\s+error)?\s+403|403\s*:?\s*forbidden|status\s+code\s+403)",
    re.IGNORECASE,
)
_ONLINE_SEGMENT_FORMAT = (
    "bestvideo[height<=1080][vcodec^=avc1]+bestaudio[acodec^=mp4a]/"
    "bestvideo[height<=1080][vcodec^=avc1]+bestaudio/"
    "bestvideo[height<=1080]+bestaudio/"
    "best[height<=1080]/best"
)


def _cut_local_segment(
    ffmpeg: Path,
    source_path: Path,
    start_sec: float,
    end_sec: float,
    dest_path: Path,
    *,
    on_log: Optional[LogFn] = None,
    source_label: str = "local source",
) -> Path:
    """Cut a time window from a local or cached MP4 file using FFmpeg."""
    duration = max(1.0, end_sec - start_sec)
    if on_log:
        on_log(f"Cutting {source_label} [{start_sec:.1f}s -> {end_sec:.1f}s]...")
    resolved_source = source_path.resolve()
    proc = run_hidden(
        [
            str(ffmpeg),
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-ss",
            f"{start_sec:.3f}",
            "-i",
            str(resolved_source),
            "-t",
            f"{duration:.3f}",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "18",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            str(dest_path),
        ],
        timeout=300.0,
    )
    if proc.returncode != 0 or not dest_path.is_file():
        raise RuntimeError(
            f"Failed cutting {source_label}: {(proc.stderr or proc.stdout or '')[:240]}"
        )
    return dest_path


def _run_ytdlp_streaming(
    cmd: List[str],
    *,
    bin_dir: Optional[str | Path] = None,
    timeout: float = 600.0,
    heartbeat_noun: str = "segment",
    stage_label: str = "Downloading segment",
    on_log: Optional[LogFn] = None,
    on_progress: Optional[Callable[[float, str], None]] = None,
) -> Tuple[int, List[str]]:
    """Run yt-dlp via Popen, streaming [download] progress and emitting 15s heartbeats."""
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

    lines: List[str] = []
    last_pct = [0.0]
    start_time = time.monotonic()
    stop_event = threading.Event()

    def _kill_proc() -> None:
        try:
            proc.kill()
        except OSError:
            pass

    def _heartbeat() -> None:
        while not stop_event.wait(_DOWNLOAD_HEARTBEAT_INTERVAL_SEC):
            elapsed = int(round(time.monotonic() - start_time))
            msg = f"Still downloading {heartbeat_noun}... {elapsed}s elapsed"
            if on_log:
                on_log(msg)
            if on_progress:
                on_progress(last_pct[0], msg)

    hb_thread = threading.Thread(target=_heartbeat, daemon=True)
    hb_thread.start()
    watchdog = threading.Timer(timeout, _kill_proc)
    watchdog.daemon = True
    watchdog.start()

    try:
        if proc.stdout is not None:
            for line in proc.stdout:
                stripped = line.strip()
                if not stripped:
                    continue
                lines.append(stripped)
                if len(lines) > 100:
                    lines.pop(0)
                match = _PCT_RE.search(stripped)
                if match:
                    pct = max(0.0, min(100.0, float(match.group(1))))
                    last_pct[0] = pct
                    if on_progress:
                        on_progress(round(pct, 1), f"{stage_label} ({pct:.1f}%)...")
        ret = proc.wait(timeout=timeout)
    except Exception:
        _kill_proc()
        try:
            proc.wait(timeout=5)
        except Exception:
            pass
        raise
    finally:
        watchdog.cancel()
        stop_event.set()
        hb_thread.join(timeout=1.0)
        if proc.stdout is not None:
            try:
                proc.stdout.close()
            except OSError:
                pass

    return ret, lines


def _acquire_clip_segment(
    source_url: str,
    start_sec: float,
    end_sec: float,
    dest_path: Path,
    *,
    session_dir: Optional[Path] = None,
    bin_dir: Optional[str | Path] = None,
    cookies_path: Optional[str | Path] = None,
    on_log: Optional[LogFn] = None,
    on_progress: Optional[Callable[[float, str], None]] = None,
) -> Path:
    """Download a precise high-quality segment via yt-dlp (with cached fallback) or cut locally."""
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg = resolve_managed_binary("ffmpeg", bin_dir)
    if ffmpeg is None:
        raise RuntimeError("FFmpeg is not installed. Download it in Settings -> Dependencies.")

    # Local video source -> direct fast FFmpeg cut
    if not source_url.startswith(("http://", "https://")) and Path(source_url).is_file():
        if on_progress:
            on_progress(15.0, "Cutting local source segment...")
        out = _cut_local_segment(
            ffmpeg,
            Path(source_url),
            start_sec,
            end_sec,
            dest_path,
            on_log=on_log,
            source_label="local source",
        )
        if on_progress:
            on_progress(100.0, "Local segment ready")
        return out

    # Reuse cached full video if a prior fallback downloaded it in this session
    sdir = Path(session_dir) if session_dir is not None else dest_path.parent
    cached_full = sdir / "source_full.mp4"
    if cached_full.is_file() and cached_full.stat().st_size > _CACHED_FULL_VIDEO_MIN_BYTES:
        if on_progress:
            on_progress(30.0, "Cutting segment from cached session video...")
        out = _cut_local_segment(
            ffmpeg,
            cached_full,
            start_sec,
            end_sec,
            dest_path,
            on_log=on_log,
            source_label="cached session video",
        )
        if on_progress:
            on_progress(100.0, "Segment ready")
        return out

    # Online source -> yt-dlp --download-sections (preferring avc1 H.264)
    source_url = validate_remote_media_url(source_url)
    ytdlp = resolve_managed_binary("yt-dlp", bin_dir)
    if ytdlp is None:
        raise RuntimeError("yt-dlp is not installed. Download it in Settings -> Dependencies.")

    if on_log:
        on_log(f"Downloading HD segment [{start_sec:.1f}s -> {end_sec:.1f}s] via yt-dlp...")
    if on_progress:
        on_progress(5.0, "Starting segment download...")

    common_args = build_ytdlp_common_args(bin_dir=bin_dir, cookies_path=cookies_path)
    section = f"*{start_sec:.2f}-{end_sec:.2f}"
    primary_cmd = [
        str(ytdlp),
        *common_args,
        "--no-playlist",
        "--newline",
        "--download-sections",
        section,
        "--force-keyframes-at-cuts",
        "-f",
        _ONLINE_SEGMENT_FORMAT,
        "--merge-output-format",
        "mp4",
        "-o",
        str(dest_path),
        "--",
        source_url,
    ]
    ret, lines = _run_ytdlp_streaming(
        primary_cmd,
        bin_dir=bin_dir,
        timeout=600.0,
        heartbeat_noun="segment",
        stage_label="Downloading segment",
        on_log=on_log,
        on_progress=on_progress,
    )
    if ret == 0 and dest_path.is_file() and dest_path.stat().st_size > 0:
        if on_progress:
            on_progress(100.0, "Segment downloaded")
        return dest_path

    combined_err = "\n".join(lines)
    if _HTTP_403_RE.search(combined_err):
        raise RuntimeError(
            "Segment download failed with HTTP 403 (Forbidden). "
            "Your YouTube cookies may be expired or blocked — refresh cookies.txt in Settings and try again."
        )

    # Non-403 failure on --download-sections -> retry once downloading full video to session cache
    dest_path.unlink(missing_ok=True)
    if cached_full.is_file() and cached_full.stat().st_size <= _CACHED_FULL_VIDEO_MIN_BYTES:
        cached_full.unlink(missing_ok=True)

    tail = " | ".join(lines[-4:]) if lines else f"exit {ret}"
    if on_log:
        on_log(
            f"Segment download failed ({tail[:180]}); downloading full video to session cache for local cut..."
        )
    if on_progress:
        on_progress(5.0, "Retrying with full-video session cache...")

    cached_full.parent.mkdir(parents=True, exist_ok=True)
    fallback_cmd = [
        str(ytdlp),
        *common_args,
        "--no-playlist",
        "--newline",
        "-f",
        _ONLINE_SEGMENT_FORMAT,
        "--merge-output-format",
        "mp4",
        "-o",
        str(cached_full),
        "--",
        source_url,
    ]
    fb_ret, fb_lines = _run_ytdlp_streaming(
        fallback_cmd,
        bin_dir=bin_dir,
        timeout=900.0,
        heartbeat_noun="full video",
        stage_label="Downloading full video",
        on_log=on_log,
        on_progress=on_progress,
    )
    if fb_ret != 0 or not cached_full.is_file() or cached_full.stat().st_size == 0:
        cached_full.unlink(missing_ok=True)
        fb_combined = "\n".join(fb_lines)
        if _HTTP_403_RE.search(fb_combined):
            raise RuntimeError(
                "Full video download failed with HTTP 403 (Forbidden). "
                "Your YouTube cookies may be expired or blocked — refresh cookies.txt in Settings and try again."
            )
        fb_tail = " | ".join(fb_lines[-4:]) if fb_lines else f"exit {fb_ret}"
        raise RuntimeError(f"Segment download failed: {fb_tail[:300]}")

    out = _cut_local_segment(
        ffmpeg,
        cached_full,
        start_sec,
        end_sec,
        dest_path,
        on_log=on_log,
        source_label="cached full video",
    )
    if on_progress:
        on_progress(100.0, "Segment ready")
    return out


def process_selected_highlights(
    *,
    session_dir: str | Path,
    source_url: str,
    video_title: str,
    channel_name: str,
    video_duration: float,
    highlights: List[Dict[str, Any]],
    words: Optional[List[Dict[str, Any]]] = None,
    segments: Optional[List[Dict[str, Any]]] = None,
    options: Optional[Dict[str, Any]] = None,
    bin_dir: Optional[str | Path] = None,
    cookies_path: Optional[str | Path] = None,
    ai_base_url: Optional[str] = None,
    ai_api_key: Optional[str] = None,
    ai_model: Optional[str] = None,
    elevenlabs_api_key: Optional[str] = None,
    on_log: Optional[LogFn] = None,
    on_progress: Optional[ClipProgressFn] = None,
) -> Dict[str, Any]:
    """Process all selected highlights into finished vertical clips inside ``session_dir/clips``."""
    opts = options or {}
    sdir = Path(session_dir)
    clips_root = sdir / "clips"
    clips_root.mkdir(parents=True, exist_ok=True)

    quality = str(opts.get("quality") or "balanced")
    use_gpu = bool(opts.get("use_gpu", True))
    requested_encoder = str(opts.get("encoder") or "").strip().lower()
    padding_before = float(opts.get("padding_before", DEFAULT_CLIP_PADDING_BEFORE))
    padding_after = float(opts.get("padding_after", DEFAULT_CLIP_PADDING_AFTER))
    file_prefix = str(opts.get("file_prefix") or "")
    file_suffix = str(opts.get("file_suffix") or "")
    output_dir_raw = str(opts.get("output_dir") or "").strip()
    output_dir = Path(output_dir_raw) if output_dir_raw else None

    # Resolve GPU encoder once for the whole batch (honor explicit encoder choice when provided)
    encoder = "libx264"
    _EXPLICIT_ENCODERS = {
        "nvenc": "h264_nvenc",
        "h264_nvenc": "h264_nvenc",
        "amf": "h264_amf",
        "h264_amf": "h264_amf",
        "qsv": "h264_qsv",
        "h264_qsv": "h264_qsv",
        "videotoolbox": "h264_videotoolbox",
        "h264_videotoolbox": "h264_videotoolbox",
        "cpu": "libx264",
        "libx264": "libx264",
    }
    if not use_gpu or requested_encoder in ("cpu", "libx264"):
        encoder = "libx264"
        use_gpu = False
        if on_log:
            on_log("GPU Acceleration disabled by user; encoding on CPU (libx264).")
    elif requested_encoder in _EXPLICIT_ENCODERS:
        encoder = _EXPLICIT_ENCODERS[requested_encoder]
        if on_log:
            on_log(f"GPU Acceleration active (selected encoder): {encoder}.")
    else:
        gpu_info = detect_gpu(bin_dir)
        if gpu_info.get("available"):
            encoder = str(gpu_info["encoder"])
            if on_log:
                on_log(f"GPU Acceleration active: {gpu_info['gpu_name']} ({encoder}).")
        else:
            if on_log:
                on_log("GPU encoder unavailable; encoding batch on CPU (libx264).")

    all_words = words or []
    all_segments = segments or []
    total = len(highlights)
    rendered_clips: List[Dict[str, Any]] = []
    failed_clips: List[Dict[str, Any]] = []

    for idx, hl in enumerate(highlights, start=1):
        hl_opts = dict(opts)
        if isinstance(hl.get("options"), dict):
            hl_opts.update(hl["options"])

        aspect_ratio = str(hl_opts.get("aspect_ratio") or "9:16")
        reframe_mode = str(hl_opts.get("reframe_mode") or "face_tracking")
        smoothing = float(hl_opts.get("smoothing", 75.0))
        auto_split_2 = bool(hl_opts.get("auto_split_2", False))
        facecam_corner = str(hl_opts.get("facecam_corner") or "bottom-right")
        target_w, target_h = ASPECT_DIMENSIONS.get(aspect_ratio, (1080, 1920))

        captions_enabled = bool(hl_opts.get("captions_enabled", True))
        caption_style = str(hl_opts.get("caption_style") or "viral_pop")
        if caption_style.strip().lower() == "none":
            captions_enabled = False
        caption_font = str(hl_opts.get("caption_font") or "").strip() or None
        caption_position = str(hl_opts.get("caption_position") or "bottom")
        raw_pos_y = hl_opts.get("caption_pos_y")
        caption_pos_y = float(raw_pos_y) if raw_pos_y is not None else None
        raw_font_size = hl_opts.get("caption_font_size")
        if raw_font_size is None:
            raw_font_size = hl_opts.get("caption_size")
        caption_font_size = int(raw_font_size) if raw_font_size is not None else None
        caption_primary = hl_opts.get("caption_primary_color")
        caption_highlight = hl_opts.get("caption_highlight_color")
        caption_outline = hl_opts.get("caption_outline_color")
        caption_words_per_line = hl_opts.get("caption_words_per_line")
        caption_case = str(hl_opts.get("caption_case") or "").strip().lower()
        caption_uppercase = True if caption_case == "caps" else (False if caption_case in ("lower", "title") else hl_opts.get("caption_uppercase"))
        one_line_strict = bool(hl_opts.get("one_line_strict", False))
        sync_offset = float(hl_opts.get("sync_offset", 0.0) or 0.0)
        auto_emoji = bool(hl_opts.get("auto_emoji", False))
        highlight_keywords = bool(hl_opts.get("highlight_keywords", False))
        translate_lang = str(hl_opts.get("translate_lang") or "none").strip().lower()

        hook_enabled = bool(hl_opts.get("hook_enabled", True))
        hook_style = str(hl_opts.get("hook_style") or "bold_headline")
        raw_hook_dur = hl_opts.get("hook_duration")
        hook_duration = 3.5 if raw_hook_dur is None else float(raw_hook_dur)
        hook_accent = str(hl_opts.get("hook_accent_color") or "#FACC15")
        raw_hook_scale = hl_opts.get("hook_scale")
        hook_scale = 100.0 if raw_hook_scale is None else float(raw_hook_scale)
        raw_hook_pos_x = hl_opts.get("hook_pos_x")
        hook_pos_x = 50.0 if raw_hook_pos_x is None else float(raw_hook_pos_x)
        raw_hook_pos_y = hl_opts.get("hook_pos_y")
        hook_pos_y = 8.0 if raw_hook_pos_y is None else float(raw_hook_pos_y)

        logo_path = hl_opts.get("logo_path") or ""
        logo_position = str(hl_opts.get("logo_position") or "top-right")
        logo_scale = float(hl_opts.get("logo_scale", 14.0))
        logo_opacity = float(hl_opts.get("logo_opacity", 0.85))
        watermark_text = str(hl_opts.get("watermark_text") or "").strip()
        watermark_position = str(hl_opts.get("watermark_position") or logo_position or "top-right")

        credit_enabled = bool(hl_opts.get("credit_enabled", False))
        credit_prefix = str(hl_opts.get("credit_prefix") or "Source: ")
        credit_text_override = str(hl_opts.get("credit_text") or "").strip()
        credit_position = str(hl_opts.get("credit_position") or "bottom-right")
        credit_opacity = float(hl_opts.get("credit_opacity", 0.72))

        bgm_path = str(hl_opts.get("bgm_path") or "").strip() or None
        bgm_volume = float(hl_opts.get("bgm_volume", 0.0))
        bgm_start = float(hl_opts.get("bgm_start", 0.0))
        bgm_fade = bool(hl_opts.get("bgm_fade", True))
        sfx_path = str(hl_opts.get("sfx_path") or "").strip() or None
        hook_sfx_preset = str(hl_opts.get("hook_sfx_preset") or "").strip().lower() or None
        effective_sfx_path_obj = resolve_sfx_path(hook_sfx_preset, sfx_path)
        effective_sfx_path = str(effective_sfx_path_obj) if effective_sfx_path_obj else None
        if "sfx_volume" in hl_opts and hl_opts.get("sfx_volume") is not None:
            sfx_volume = float(hl_opts.get("sfx_volume"))
        elif (
            hook_sfx_preset
            and hook_sfx_preset not in ("none", "off", "custom")
            and effective_sfx_path is not None
        ):
            sfx_volume = 0.55
        else:
            sfx_volume = 0.0

        hook_tts_enabled = bool(hl_opts.get("hook_tts_enabled", False))
        hook_tts_provider = str(hl_opts.get("hook_tts_provider") or "edge").strip().lower()
        hook_tts_voice = str(hl_opts.get("hook_tts_voice") or "").strip()
        raw_tts_rate = hl_opts.get("hook_tts_rate")
        hook_tts_rate = 105 if raw_tts_rate is None else int(round(float(raw_tts_rate)))
        raw_tts_vol = hl_opts.get("hook_tts_volume")
        hook_tts_volume = 1.1 if raw_tts_vol is None else float(raw_tts_vol)
        if hook_tts_volume > 3.0:
            hook_tts_volume = hook_tts_volume / 100.0
        voice_boost = float(hl_opts.get("voice_boost", 1.0))

        clip_id = str(hl.get("id") or f"clip_{idx}")
        title = str(hl.get("title") or f"Clip {idx}")
        hook_txt = str(hl.get("hook_text") or title).strip()
        slug = sanitize_filename(title, max_len=48)
        clip_dir = clips_root / f"clip_{idx:02d}_{slug}"
        clip_dir.mkdir(parents=True, exist_ok=True)

        start_raw = hl.get("start_seconds")
        end_raw = hl.get("end_seconds")
        start_base = float(start_raw) if start_raw is not None else parse_timestamp_to_seconds(hl.get("start_time", "0"))
        end_base = float(end_raw) if end_raw is not None else parse_timestamp_to_seconds(hl.get("end_time", "60"))
        win_start, win_end = compute_padded_window(
            start_base,
            end_base,
            padding_before=padding_before,
            padding_after=padding_after,
            video_duration=video_duration,
        )

        fingerprint = compute_render_fingerprint(win_start, win_end, hl_opts, hook_text=hook_txt)
        master_path = clip_dir / "master.mp4"
        data_path = clip_dir / "data.json"
        force_rerender = bool(hl_opts.get("force_rerender", False))

        if (
            not force_rerender
            and master_path.is_file()
            and master_path.stat().st_size > 0
            and data_path.is_file()
        ):
            try:
                existing_meta = json.loads(data_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                existing_meta = None
            if isinstance(existing_meta, dict) and existing_meta.get("render_fingerprint") == fingerprint:
                cached_meta = dict(existing_meta)
                cached_meta["skipped"] = True
                if output_dir is not None:
                    try:
                        resolved_out = output_dir.resolve()
                        if resolved_out != sdir.resolve() and resolved_out != clips_root.resolve():
                            resolved_out.mkdir(parents=True, exist_ok=True)
                            export_stem = sanitize_filename(f"{file_prefix}{title}{file_suffix}", max_len=80)
                            exported_path = resolved_out / f"{export_stem}.mp4"
                            if (
                                not exported_path.is_file()
                                or exported_path.stat().st_size != master_path.stat().st_size
                            ):
                                shutil.copy2(str(master_path), str(exported_path))
                            cached_meta["exported_path"] = str(exported_path)
                    except OSError:
                        pass
                rendered_clips.append(cached_meta)
                if on_progress:
                    on_progress(clip_id, idx, total, 100.0, "completed", f"[{idx}/{total}] Cached {title}")
                if on_log:
                    on_log(f"Clip {idx}/{total} unchanged (fingerprint match) — skipping re-render: {title}")
                continue

        if on_progress:
            on_progress(clip_id, idx, total, 5.0, "downloading", f"[{idx}/{total}] Downloading {title}...")
        if on_log:
            on_log(f"--- Clip {idx}/{total}: {title} ({win_start:.1f}s - {win_end:.1f}s) ---")

        try:
            raw_seg = clip_dir / "source_segment.mp4"

            def _on_acquire_progress(dl_pct: float, dl_msg: str) -> None:
                if on_progress:
                    mapped = round(5.0 + max(0.0, min(100.0, float(dl_pct))) * 0.28, 1)
                    on_progress(clip_id, idx, total, mapped, "downloading", f"[{idx}/{total}] {dl_msg}")

            _acquire_clip_segment(
                source_url,
                win_start,
                win_end,
                raw_seg,
                session_dir=sdir,
                bin_dir=bin_dir,
                cookies_path=cookies_path,
                on_log=on_log,
                on_progress=_on_acquire_progress if on_progress else None,
            )

            if on_progress:
                on_progress(clip_id, idx, total, 35.0, "reframing", f"[{idx}/{total}] Reframing ({reframe_mode})...")

            def _on_reframe_progress(rf_pct: float, rf_msg: str) -> None:
                if on_progress:
                    mapped = round(35.0 + max(0.0, min(100.0, float(rf_pct))) * 0.35, 1)
                    on_progress(clip_id, idx, total, mapped, "reframing", f"[{idx}/{total}] {rf_msg}")

            reframed_path = clip_dir / "reframed.mp4"
            reframe_res = reframe_video(
                raw_seg,
                reframed_path,
                reframe_mode=reframe_mode,
                aspect_ratio=aspect_ratio,
                bin_dir=bin_dir,
                encoder=encoder,
                quality=quality,
                use_gpu=use_gpu,
                smoothing=smoothing,
                auto_split_2=auto_split_2,
                facecam_corner=facecam_corner,
                on_log=on_log,
                on_progress=_on_reframe_progress if on_progress else None,
            )
            comp_input_path = Path(reframe_res["output_path"])
            target_w = int(reframe_res.get("width") or target_w)
            target_h = int(reframe_res.get("height") or target_h)

            if on_progress:
                on_progress(clip_id, idx, total, 72.0, "compositing", f"[{idx}/{total}] Burning captions & overlays...")

            # Synthesize optional Hook TTS & compute intro video freeze hold duration
            tts_audio_path: Optional[Path] = None
            intro_hold = 0.0
            if hook_tts_enabled and hook_txt:
                if on_log:
                    on_log(f"Synthesizing Hook TTS ({hook_tts_provider})...")
                tts_audio_path = synthesize_hook_tts(
                    hook_txt,
                    clip_dir / "hook_tts.mp3",
                    provider=hook_tts_provider,
                    voice=hook_tts_voice,
                    rate_pct=hook_tts_rate,
                    elevenlabs_api_key=elevenlabs_api_key,
                )
                tts_info = probe_media_info(tts_audio_path, bin_dir=bin_dir)
                tts_dur = float(tts_info.get("duration") or 0.0)
                if tts_dur <= 0.05:
                    raise RuntimeError("Hook TTS audio duration could not be probed or is empty.")
                intro_hold = round(tts_dur + 0.25, 3)
            else:
                (clip_dir / "hook_tts.mp3").unlink(missing_ok=True)

            # Build clip-local word-level captions
            ass_file: Optional[Path] = None
            clip_words = slice_words(all_words, win_start, win_end, shift_to_zero=True)
            clip_segs = slice_segments(all_segments, win_start, win_end, shift_to_zero=True)
            if captions_enabled and clip_words:
                if translate_lang and translate_lang not in ("none", "off", "original", "same", "auto"):
                    effective_ai_model = (ai_model or "").strip()
                    if effective_ai_model:
                        from . import highlight_finder

                        if on_log:
                            on_log(
                                f"Translating captions to '{translate_lang}' using '{effective_ai_model}'..."
                            )
                        try:
                            clip_words = highlight_finder.translate_caption_words(
                                clip_words,
                                target_language=translate_lang,
                                base_url=ai_base_url,
                                api_key=ai_api_key,
                                model=effective_ai_model,
                                on_log=on_log,
                            )
                        except Exception as trans_exc:
                            if on_log:
                                err_txt = str(trans_exc)
                                secret = (ai_api_key or "").strip()
                                if secret and len(secret) >= 4 and secret in err_txt:
                                    err_txt = err_txt.replace(secret, "***")
                                on_log(
                                    f"Caption translation to '{translate_lang}' failed ({err_txt}); keeping original captions."
                                )
                    elif on_log:
                        on_log(
                            f"Caption translation ('{translate_lang}') skipped: no AI model configured."
                        )

                ass_file = generate_ass_captions(
                    clip_words,
                    clip_dir / "captions.ass",
                    play_res_x=target_w,
                    play_res_y=target_h,
                    style_name=caption_style,
                    font_name=caption_font,
                    font_size=caption_font_size,
                    primary_color=caption_primary,
                    highlight_color=caption_highlight,
                    outline_color=caption_outline,
                    position=caption_position,
                    caption_pos_y=caption_pos_y,
                    words_per_line=caption_words_per_line,
                    uppercase=caption_uppercase,
                    caption_case=caption_case or None,
                    sync_offset=sync_offset + intro_hold,
                    auto_emoji=auto_emoji,
                    highlight_keywords=highlight_keywords,
                    one_line_strict=one_line_strict,
                )
            else:
                (clip_dir / "captions.ass").unlink(missing_ok=True)

            hook_png: Optional[Path] = None
            if hook_enabled and hook_style.strip().lower() != "none":
                hook_png = generate_hook_overlay(
                    hook_txt,
                    clip_dir / "hook.png",
                    canvas_width=target_w,
                    canvas_height=target_h,
                    style=hook_style,
                    accent_color=hook_accent,
                    font_scale=hook_scale / 100.0,
                    tight_crop=True,
                )
            else:
                (clip_dir / "hook.png").unlink(missing_ok=True)

            ctext = ""
            credit_png: Optional[Path] = None
            if credit_enabled:
                raw_credit = credit_text_override or (f"{credit_prefix}{{channel}}" if credit_prefix else "")
                ctext = resolve_credit_text(raw_credit, channel_name=channel_name, video_title=video_title)
                if ctext:
                    credit_png = generate_credit_watermark(
                        ctext,
                        clip_dir / "credit.png",
                        canvas_width=target_w,
                        opacity=credit_opacity,
                    )
            if credit_png is None:
                (clip_dir / "credit.png").unlink(missing_ok=True)

            logo_png: Optional[Path] = None
            effective_logo_pos = logo_position
            if logo_path:
                logo_png = prepare_logo_watermark(
                    logo_path,
                    clip_dir / "logo.png",
                    canvas_width=target_w,
                    scale_percent=logo_scale,
                    opacity=logo_opacity,
                )
            elif watermark_text:
                resolved_wm = resolve_credit_text(
                    watermark_text, channel_name=channel_name, video_title=video_title
                )
                if resolved_wm and (not credit_png or resolved_wm != ctext):
                    logo_png = generate_credit_watermark(
                        resolved_wm,
                        clip_dir / "watermark.png",
                        canvas_width=target_w,
                        opacity=logo_opacity,
                    )
                    effective_logo_pos = watermark_position

            comp_encoder = composite_overlays_and_captions(
                comp_input_path,
                master_path,
                bin_dir=bin_dir,
                ass_path=ass_file,
                hook_png=hook_png,
                hook_duration=hook_duration,
                hook_pos_x=hook_pos_x,
                hook_pos_y=hook_pos_y,
                logo_png=logo_png,
                logo_position=effective_logo_pos,
                credit_png=credit_png,
                credit_position=credit_position,
                bgm_path=bgm_path,
                bgm_volume=bgm_volume,
                bgm_start=bgm_start,
                bgm_fade=bgm_fade,
                sfx_path=effective_sfx_path,
                sfx_volume=sfx_volume,
                tts_audio_path=tts_audio_path,
                tts_volume=hook_tts_volume,
                intro_hold_seconds=intro_hold,
                voice_boost=voice_boost,
                encoder=encoder,
                quality=quality,
                use_gpu=use_gpu,
                on_log=on_log,
            )

            thumb_path = generate_clip_thumbnail(master_path, clip_dir / "thumb.jpg", bin_dir=bin_dir)

            # Clean up large temporary intermediates to save disk space
            for tmp_file in (raw_seg, reframed_path):
                try:
                    tmp_file.unlink(missing_ok=True)
                except OSError:
                    pass

            exported_path = master_path
            if output_dir is not None:
                try:
                    resolved_out = output_dir.resolve()
                    if resolved_out != sdir.resolve() and resolved_out != clips_root.resolve():
                        resolved_out.mkdir(parents=True, exist_ok=True)
                        export_stem = sanitize_filename(f"{file_prefix}{title}{file_suffix}", max_len=80)
                        exported_path = resolved_out / f"{export_stem}.mp4"
                        shutil.copy2(str(master_path), str(exported_path))
                except OSError:
                    exported_path = master_path

            clip_meta = {
                "id": f"{sdir.name}__{clip_dir.name}",
                "highlight_id": clip_id,
                "clip_folder": clip_dir.name,
                "session_id": sdir.name,
                "session_dir": str(sdir),
                "clip_dir": str(clip_dir),
                "video_path": str(master_path),
                "exported_path": str(exported_path),
                "thumbnail_path": str(thumb_path) if thumb_path else None,
                "ass_path": str(ass_file) if ass_file else None,
                "title": title,
                "description": str(hl.get("description") or ""),
                "hook_text": str(hl.get("hook_text") or ""),
                "virality_score": int(hl.get("virality_score") or 7),
                "start_seconds": win_start,
                "end_seconds": win_end,
                "duration_seconds": round((win_end - win_start) + intro_hold, 2),
                "aspect_ratio": aspect_ratio,
                "reframe_mode": reframe_mode,
                "encoder_used": comp_encoder if comp_encoder != "copy" else reframe_res["encoder_used"],
                "tracker_engine": reframe_res["tracker_engine"],
                "source_title": video_title,
                "channel_name": channel_name,
                "source_url": source_url,
                "transcript_excerpt": " ".join(s["text"] for s in clip_segs)[:2000],
                "file_size_bytes": master_path.stat().st_size,
                "render_fingerprint": fingerprint,
                "created_at": int(time.time()),
                "status": "completed",
            }
            (clip_dir / "data.json").write_text(
                json.dumps(clip_meta, indent=2, ensure_ascii=False), encoding="utf-8"
            )
            rendered_clips.append(clip_meta)

            if on_progress:
                on_progress(clip_id, idx, total, 100.0, "completed", f"[{idx}/{total}] Finished {title}")
            if on_log:
                size_mb = clip_meta["file_size_bytes"] / (1024 * 1024)
                on_log(
                    f"Clip {idx}/{total} complete: {master_path.name} ({size_mb:.1f} MB, {clip_meta['encoder_used']})."
                )

        except Exception as exc:
            err_msg = str(exc)
            for raw_secret in (elevenlabs_api_key, ai_api_key):
                sec = (raw_secret or "").strip()
                if sec and len(sec) >= 4 and sec in err_msg:
                    err_msg = err_msg.replace(sec, "[REDACTED]")
            failed_clips.append({"id": clip_id, "title": title, "error": err_msg, "status": "failed"})
            if on_progress:
                on_progress(clip_id, idx, total, 100.0, "failed", f"[{idx}/{total}] Failed: {err_msg[:120]}")
            if on_log:
                on_log(f"Clip {idx}/{total} FAILED: {err_msg}")

    merged_clip: Optional[Dict[str, Any]] = None
    render_mode = str(opts.get("mode") or "separate").strip().lower()
    if render_mode == "merge" and len(rendered_clips) >= 2:
        try:
            merge_dir = clips_root / "compilation_merged"
            merge_dir.mkdir(parents=True, exist_ok=True)
            merged_master = merge_dir / "master.mp4"
            base_aspect = str(opts.get("aspect_ratio") or "9:16")
            mw, mh = ASPECT_DIMENSIONS.get(base_aspect, (1080, 1920))
            merge_enc = merge_clips(
                [Path(c["video_path"]) for c in rendered_clips],
                merged_master,
                target_w=mw,
                target_h=mh,
                bin_dir=bin_dir,
                encoder=encoder,
                quality=quality,
                use_gpu=use_gpu,
                on_log=on_log,
            )
            merge_thumb = generate_clip_thumbnail(merged_master, merge_dir / "thumb.jpg", bin_dir=bin_dir)
            exported_merge = merged_master
            if output_dir is not None:
                try:
                    resolved_out = output_dir.resolve()
                    if resolved_out != sdir.resolve() and resolved_out != clips_root.resolve():
                        resolved_out.mkdir(parents=True, exist_ok=True)
                        m_stem = sanitize_filename(
                            f"{file_prefix}{video_title}_compilation{file_suffix}", max_len=80
                        )
                        exported_merge = resolved_out / f"{m_stem}.mp4"
                        shutil.copy2(str(merged_master), str(exported_merge))
                except OSError:
                    exported_merge = merged_master

            total_dur = round(sum(float(c.get("duration_seconds") or 0.0) for c in rendered_clips), 2)
            merged_clip = {
                "id": f"{sdir.name}__compilation_merged",
                "highlight_id": "merged_compilation",
                "is_merged": True,
                "clip_folder": merge_dir.name,
                "session_id": sdir.name,
                "session_dir": str(sdir),
                "clip_dir": str(merge_dir),
                "video_path": str(merged_master),
                "exported_path": str(exported_merge),
                "thumbnail_path": str(merge_thumb) if merge_thumb else None,
                "ass_path": None,
                "title": f"{video_title} (Compilation · {len(rendered_clips)} clips)",
                "description": "\n".join(f"- {c['title']}" for c in rendered_clips),
                "hook_text": rendered_clips[0].get("hook_text", ""),
                "virality_score": max(int(c.get("virality_score") or 8) for c in rendered_clips),
                "start_seconds": 0.0,
                "end_seconds": total_dur,
                "duration_seconds": total_dur,
                "aspect_ratio": base_aspect,
                "reframe_mode": str(opts.get("reframe_mode") or "face_tracking"),
                "encoder_used": merge_enc,
                "tracker_engine": "concat",
                "source_title": video_title,
                "channel_name": channel_name,
                "source_url": source_url,
                "transcript_excerpt": " ".join(c.get("transcript_excerpt", "") for c in rendered_clips)[:2000],
                "file_size_bytes": merged_master.stat().st_size,
                "created_at": int(time.time()),
                "status": "completed",
            }
            (merge_dir / "data.json").write_text(
                json.dumps(merged_clip, indent=2, ensure_ascii=False), encoding="utf-8"
            )
            rendered_clips.insert(0, merged_clip)
            if on_log:
                on_log(
                    f"Merged compilation ready: {merged_master.name} "
                    f"({merged_clip['file_size_bytes'] / (1024 * 1024):.1f} MB)."
                )
        except Exception as exc:
            if on_log:
                on_log(f"Compilation merge failed: {exc}")
            failed_clips.append(
                {"id": "merged_compilation", "title": f"{video_title} (Compilation)", "error": str(exc), "status": "failed"}
            )

    return {
        "session_dir": str(sdir),
        "rendered": rendered_clips,
        "merged": merged_clip,
        "failed": failed_clips,
        "total_requested": total,
        "total_completed": len(rendered_clips),
    }
