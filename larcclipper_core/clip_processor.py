"""End-to-end per-clip rendering pipeline (download/cut -> reframe -> hooks/captions -> master.mp4)."""

from __future__ import annotations

import json
import shutil
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from .caption_generator import generate_ass_captions
from .constants import (
    ASPECT_DIMENSIONS,
    DEFAULT_CLIP_PADDING_AFTER,
    DEFAULT_CLIP_PADDING_BEFORE,
)
from .gpu import detect_gpu
from .helpers import (
    build_ytdlp_base_env,
    build_ytdlp_common_args,
    parse_timestamp_to_seconds,
    resolve_managed_binary,
    run_hidden,
    sanitize_filename,
)
from .hook_generator import generate_hook_overlay
from .json3_parser import slice_words
from .srt_parser import slice_segments
from .video_processor import (
    composite_overlays_and_captions,
    generate_clip_thumbnail,
    merge_clips,
    reframe_video,
)
from .watermark import generate_credit_watermark, prepare_logo_watermark

LogFn = Callable[[str], None]
ClipProgressFn = Callable[[str, int, int, float, str, str], None]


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


def _acquire_clip_segment(
    source_url: str,
    start_sec: float,
    end_sec: float,
    dest_path: Path,
    *,
    bin_dir: Optional[str | Path] = None,
    cookies_path: Optional[str | Path] = None,
    on_log: Optional[LogFn] = None,
) -> Path:
    """Download a precise high-quality segment via yt-dlp or cut from a local source video."""
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg = resolve_managed_binary("ffmpeg", bin_dir)
    if ffmpeg is None:
        raise RuntimeError("FFmpeg is not installed. Download it in Settings -> Dependencies.")

    # Local video source -> direct fast FFmpeg cut
    if not source_url.startswith(("http://", "https://")) and Path(source_url).is_file():
        duration = max(1.0, end_sec - start_sec)
        if on_log:
            on_log(f"Cutting local source [{start_sec:.1f}s -> {end_sec:.1f}s]...")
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
                str(source_url),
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
            raise RuntimeError(f"Failed cutting local segment: {(proc.stderr or '')[:240]}")
        return dest_path

    # Online source -> yt-dlp --download-sections
    ytdlp = resolve_managed_binary("yt-dlp", bin_dir)
    if ytdlp is None:
        raise RuntimeError("yt-dlp is not installed. Download it in Settings -> Dependencies.")

    if on_log:
        on_log(f"Downloading HD segment [{start_sec:.1f}s -> {end_sec:.1f}s] via yt-dlp...")

    section = f"*{start_sec:.2f}-{end_sec:.2f}"
    fmt = (
        "bestvideo[height<=1080][ext=mp4]+bestaudio[ext=m4a]/"
        "bestvideo[height<=1080]+bestaudio/"
        "best[height<=1080]/best"
    )
    cmd = [
        str(ytdlp),
        *build_ytdlp_common_args(bin_dir=bin_dir, cookies_path=cookies_path),
        "--no-playlist",
        "--download-sections",
        section,
        "--force-keyframes-at-cuts",
        "-f",
        fmt,
        "--merge-output-format",
        "mp4",
        "-o",
        str(dest_path),
        "--",
        source_url,
    ]
    proc = run_hidden(cmd, env=build_ytdlp_base_env(bin_dir), timeout=600.0)
    if proc.returncode != 0 or not dest_path.is_file():
        err = (proc.stderr or proc.stdout or f"exit {proc.returncode}").strip()
        raise RuntimeError(f"Segment download failed: {err[:300]}")
    return dest_path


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
        target_w, target_h = ASPECT_DIMENSIONS.get(aspect_ratio, (1080, 1920))

        captions_enabled = bool(hl_opts.get("captions_enabled", True))
        caption_style = str(hl_opts.get("caption_style") or "hormozi")
        caption_position = str(hl_opts.get("caption_position") or "bottom")
        caption_font_size = hl_opts.get("caption_font_size")
        caption_primary = hl_opts.get("caption_primary_color")
        caption_highlight = hl_opts.get("caption_highlight_color")
        caption_words_per_line = hl_opts.get("caption_words_per_line")
        caption_case = str(hl_opts.get("caption_case") or "").strip().lower()
        caption_uppercase = True if caption_case == "caps" else (False if caption_case in ("lower", "title") else hl_opts.get("caption_uppercase"))

        hook_enabled = bool(hl_opts.get("hook_enabled", True))
        hook_style = str(hl_opts.get("hook_style") or "viral_box")
        hook_duration = float(hl_opts.get("hook_duration", 3.5))
        hook_accent = str(hl_opts.get("hook_accent_color") or "#FACC15")

        logo_path = hl_opts.get("logo_path") or ""
        logo_position = str(hl_opts.get("logo_position") or "top-right")
        logo_scale = float(hl_opts.get("logo_scale", 14.0))
        logo_opacity = float(hl_opts.get("logo_opacity", 0.85))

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
        sfx_volume = float(hl_opts.get("sfx_volume", 0.0))
        voice_boost = float(hl_opts.get("voice_boost", 1.0))

        clip_id = str(hl.get("id") or f"clip_{idx}")
        title = str(hl.get("title") or f"Clip {idx}")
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

        if on_progress:
            on_progress(clip_id, idx, total, 5.0, "downloading", f"[{idx}/{total}] Downloading {title}...")
        if on_log:
            on_log(f"--- Clip {idx}/{total}: {title} ({win_start:.1f}s - {win_end:.1f}s) ---")

        try:
            raw_seg = clip_dir / "source_segment.mp4"
            _acquire_clip_segment(
                source_url,
                win_start,
                win_end,
                raw_seg,
                bin_dir=bin_dir,
                cookies_path=cookies_path,
                on_log=on_log,
            )

            if on_progress:
                on_progress(clip_id, idx, total, 35.0, "reframing", f"[{idx}/{total}] Reframing ({reframe_mode})...")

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
                on_log=on_log,
            )

            if on_progress:
                on_progress(clip_id, idx, total, 72.0, "compositing", f"[{idx}/{total}] Burning captions & overlays...")

            # Build clip-local word-level captions
            ass_file: Optional[Path] = None
            clip_words = slice_words(all_words, win_start, win_end, shift_to_zero=True)
            clip_segs = slice_segments(all_segments, win_start, win_end, shift_to_zero=True)
            if captions_enabled and clip_words:
                ass_file = generate_ass_captions(
                    clip_words,
                    clip_dir / "captions.ass",
                    play_res_x=target_w,
                    play_res_y=target_h,
                    style_name=caption_style,
                    font_size=caption_font_size,
                    primary_color=caption_primary,
                    highlight_color=caption_highlight,
                    position=caption_position,
                    words_per_line=caption_words_per_line,
                    uppercase=caption_uppercase,
                )

            hook_png: Optional[Path] = None
            if hook_enabled and hook_style != "none":
                hook_txt = str(hl.get("hook_text") or title).strip()
                hook_png = generate_hook_overlay(
                    hook_txt,
                    clip_dir / "hook.png",
                    canvas_width=target_w,
                    style=hook_style,
                    accent_color=hook_accent,
                )

            logo_png: Optional[Path] = None
            if logo_path:
                logo_png = prepare_logo_watermark(
                    logo_path,
                    clip_dir / "logo.png",
                    canvas_width=target_w,
                    scale_percent=logo_scale,
                    opacity=logo_opacity,
                )

            credit_png: Optional[Path] = None
            if credit_enabled:
                ctext = credit_text_override or (f"{credit_prefix}{channel_name}".strip() if channel_name else "")
                if ctext:
                    credit_png = generate_credit_watermark(
                        ctext,
                        clip_dir / "credit.png",
                        canvas_width=target_w,
                        opacity=credit_opacity,
                    )

            master_path = clip_dir / "master.mp4"
            comp_encoder = composite_overlays_and_captions(
                reframed_path,
                master_path,
                bin_dir=bin_dir,
                ass_path=ass_file,
                hook_png=hook_png,
                hook_duration=hook_duration,
                logo_png=logo_png,
                logo_position=logo_position,
                credit_png=credit_png,
                credit_position=credit_position,
                bgm_path=bgm_path,
                bgm_volume=bgm_volume,
                bgm_start=bgm_start,
                bgm_fade=bgm_fade,
                sfx_path=sfx_path,
                sfx_volume=sfx_volume,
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
                "duration_seconds": round(win_end - win_start, 2),
                "aspect_ratio": aspect_ratio,
                "reframe_mode": reframe_mode,
                "encoder_used": comp_encoder if comp_encoder != "copy" else reframe_res["encoder_used"],
                "tracker_engine": reframe_res["tracker_engine"],
                "source_title": video_title,
                "channel_name": channel_name,
                "source_url": source_url,
                "transcript_excerpt": " ".join(s["text"] for s in clip_segs)[:2000],
                "file_size_bytes": master_path.stat().st_size,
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
