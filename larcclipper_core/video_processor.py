"""FFmpeg video processing: all 5 reframe modes, compositing overlays/captions & GPU->CPU fallback."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from .caption_generator import escape_ffmpeg_filter_path
from .constants import ASPECT_DIMENSIONS
from .gpu import get_video_encode_args
from .helpers import resolve_managed_binary, run_hidden
from .portrait import reframe_active_speaker
from .watermark import overlay_xy_expr

LogFn = Callable[[str], None]
ProgressFn = Callable[[float, str], None]


def probe_media_info(path: str | Path, bin_dir: Optional[str | Path] = None) -> Dict[str, Any]:
    """Probe width, height, duration, fps, and audio stream existence using managed ffprobe."""
    ffprobe = resolve_managed_binary("ffprobe", bin_dir)
    info: Dict[str, Any] = {
        "width": 1920,
        "height": 1080,
        "duration": 0.0,
        "fps": 30.0,
        "has_audio": False,
    }
    if ffprobe is None or not Path(path).is_file():
        return info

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
    if proc.returncode != 0 or not proc.stdout.strip():
        return info

    data = json.loads(proc.stdout)
    info["duration"] = float((data.get("format") or {}).get("duration") or 0.0)
    for stream in data.get("streams") or []:
        ctype = stream.get("codec_type")
        if ctype == "video" and info["width"] == 1920 and stream.get("width"):
            info["width"] = int(stream["width"])
            info["height"] = int(stream["height"])
            for raw_rate in (stream.get("avg_frame_rate"), stream.get("r_frame_rate")):
                rate = str(raw_rate or "").strip()
                if "/" in rate:
                    n, d = rate.split("/", 1)
                    try:
                        num, den = float(n), float(d)
                        if den > 0 and num > 0:
                            info["fps"] = num / den
                            break
                    except ValueError:
                        continue
        elif ctype == "audio":
            info["has_audio"] = True
    return info


def run_ffmpeg_with_fallback(
    ffmpeg_path: Path,
    base_inputs_and_filters: List[str],
    output_path: Path,
    *,
    has_audio: bool,
    encoder: str = "libx264",
    quality: str = "balanced",
    use_gpu: bool = True,
    on_log: Optional[LogFn] = None,
    timeout: float = 600.0,
) -> str:
    """Run FFmpeg with GPU encoder first; automatically retry with libx264 on failure."""
    chosen = encoder if (use_gpu and encoder and encoder != "libx264") else "libx264"
    attempts = [chosen] if chosen == "libx264" else [chosen, "libx264"]

    last_err = ""
    for enc in attempts:
        encode_args = get_video_encode_args(encoder=enc, quality=quality, use_gpu=(enc != "libx264"))
        cmd = [
            str(ffmpeg_path),
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            *base_inputs_and_filters,
            *encode_args,
        ]
        if has_audio:
            cmd.extend(["-c:a", "aac", "-b:a", "192k"])
        else:
            cmd.append("-an")
        cmd.extend(["-movflags", "+faststart", str(output_path)])

        proc = run_hidden(cmd, timeout=timeout)
        if proc.returncode == 0 and output_path.is_file() and output_path.stat().st_size > 1000:
            return enc

        last_err = (proc.stderr or proc.stdout or f"exit {proc.returncode}").strip()
        if enc != "libx264" and on_log:
            on_log(
                f"Hardware encoder '{enc}' failed ({last_err[:140]}); falling back to CPU (libx264)..."
            )

    raise RuntimeError(f"FFmpeg render failed: {last_err[:350]}")


def _build_reframe_filter(reframe_mode: str, target_w: int, target_h: int) -> str:
    """Build FFmpeg filter_complex string for non-MediaPipe reframe modes."""
    mode = (reframe_mode or "center_blur").strip().lower()

    if mode == "center_black":
        return (
            f"[0:v]scale={target_w}:{target_h}:force_original_aspect_ratio=decrease,"
            f"pad={target_w}:{target_h}:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1[vout]"
        )

    if mode == "split_screen":
        top_h = max(2, (target_h // 2) & ~1)
        bot_h = max(2, (target_h - top_h) & ~1)
        return (
            f"[0:v]split=2[top_in][bot_in];"
            f"[top_in]crop=iw/2:ih:0:0,scale={target_w}:{top_h}:force_original_aspect_ratio=increase,"
            f"crop={target_w}:{top_h},setsar=1[top];"
            f"[bot_in]crop=iw/2:ih:iw/2:0,scale={target_w}:{bot_h}:force_original_aspect_ratio=increase,"
            f"crop={target_w}:{bot_h},setsar=1[bot];"
            f"[top][bot]vstack=inputs=2[vout]"
        )

    if mode == "corner_pip":
        pip_w = max(2, int(target_w * 0.34) & ~1)
        pip_h = max(2, int(pip_w * 0.75) & ~1)
        return (
            f"[0:v]split=2[main_in][pip_in];"
            f"[main_in]scale={target_w}:{target_h}:force_original_aspect_ratio=increase,"
            f"crop={target_w}:{target_h},setsar=1[bg];"
            f"[pip_in]crop=iw*0.42:ih*0.55:iw*0.56:ih*0.42,scale={pip_w}:{pip_h}[pip];"
            f"[bg][pip]overlay=W-w-32:H-h-220[vout]"
        )

    # Default: center_blur (blurred full-bleed background + crisp centered foreground)
    return (
        f"[0:v]split=2[bg_in][fg_in];"
        f"[bg_in]scale={target_w}:{target_h}:force_original_aspect_ratio=increase,"
        f"crop={target_w}:{target_h},boxblur=24:6,setsar=1[bg];"
        f"[fg_in]scale={target_w}:{target_h}:force_original_aspect_ratio=decrease,setsar=1[fg];"
        f"[bg][fg]overlay=(W-w)/2:(H-h)/2[vout]"
    )


def reframe_video(
    input_path: str | Path,
    output_path: str | Path,
    *,
    reframe_mode: str = "face_tracking",
    aspect_ratio: str = "9:16",
    bin_dir: Optional[str | Path] = None,
    encoder: str = "libx264",
    quality: str = "balanced",
    use_gpu: bool = True,
    on_log: Optional[LogFn] = None,
    on_progress: Optional[ProgressFn] = None,
) -> Dict[str, Any]:
    """Reframe a source clip into the requested aspect ratio and framing mode."""
    src = Path(input_path)
    dst = Path(output_path)
    info = probe_media_info(src, bin_dir=bin_dir)
    mode = (reframe_mode or "face_tracking").strip().lower()

    if mode == "face_tracking":
        return reframe_active_speaker(
            src,
            dst,
            aspect_ratio=aspect_ratio,
            bin_dir=bin_dir,
            has_audio=info["has_audio"],
            encoder=encoder,
            quality=quality,
            use_gpu=use_gpu,
            on_log=on_log,
            on_progress=on_progress,
        )

    ffmpeg = resolve_managed_binary("ffmpeg", bin_dir)
    if ffmpeg is None:
        raise RuntimeError("FFmpeg is not installed. Download it in Settings -> Dependencies.")

    target_w, target_h = ASPECT_DIMENSIONS.get(aspect_ratio, (1080, 1920))
    fgraph = _build_reframe_filter(mode, target_w, target_h)
    args = ["-i", str(src), "-filter_complex", fgraph, "-map", "[vout]"]
    if info["has_audio"]:
        args.extend(["-map", "0:a:0?"])

    enc_used = run_ffmpeg_with_fallback(
        ffmpeg,
        args,
        dst,
        has_audio=info["has_audio"],
        encoder=encoder,
        quality=quality,
        use_gpu=use_gpu,
        on_log=on_log,
    )
    return {
        "output_path": str(dst),
        "encoder_used": enc_used,
        "tracker_engine": mode,
        "width": target_w,
        "height": target_h,
    }


def composite_overlays_and_captions(
    input_path: str | Path,
    output_path: str | Path,
    *,
    bin_dir: Optional[str | Path] = None,
    ass_path: Optional[str | Path] = None,
    hook_png: Optional[str | Path] = None,
    hook_duration: float = 3.5,
    logo_png: Optional[str | Path] = None,
    logo_position: str = "top-right",
    credit_png: Optional[str | Path] = None,
    credit_position: str = "bottom-right",
    bgm_path: Optional[str | Path] = None,
    bgm_volume: float = 0.0,
    bgm_start: float = 0.0,
    bgm_fade: bool = True,
    sfx_path: Optional[str | Path] = None,
    sfx_volume: float = 0.0,
    voice_boost: float = 1.0,
    encoder: str = "libx264",
    quality: str = "balanced",
    use_gpu: bool = True,
    on_log: Optional[LogFn] = None,
) -> str:
    """Composite hook banner, logo, credit badge, ASS captions, and optional BGM/SFX/voice audio mix."""
    src = Path(input_path)
    dst = Path(output_path)
    ffmpeg = resolve_managed_binary("ffmpeg", bin_dir)
    if ffmpeg is None:
        raise RuntimeError("FFmpeg is not installed. Download it in Settings -> Dependencies.")

    info = probe_media_info(src, bin_dir=bin_dir)
    inputs: List[str] = ["-i", str(src)]
    filters: List[str] = []
    cur_label = "[0:v]"
    next_input_idx = 1

    # 1. Hook banner (timed overlay near top of frame; hook_duration <= 0 means entire clip)
    if hook_png and Path(str(hook_png)).is_file():
        inputs.extend(["-i", str(hook_png)])
        out_label = f"[v{next_input_idx}]"
        raw_dur = 3.5 if hook_duration is None else float(hook_duration)
        if raw_dur > 0:
            dur = max(1.0, raw_dur)
            filters.append(
                f"{cur_label}[{next_input_idx}:v]overlay=(W-w)/2:H*0.10:enable='between(t,0,{dur:.2f})'{out_label}"
            )
        else:
            filters.append(f"{cur_label}[{next_input_idx}:v]overlay=(W-w)/2:H*0.10{out_label}")
        cur_label = out_label
        next_input_idx += 1

    # 2. Brand logo watermark
    if logo_png and Path(str(logo_png)).is_file():
        inputs.extend(["-i", str(logo_png)])
        lx, ly = overlay_xy_expr(logo_position, margin=36)
        out_label = f"[v{next_input_idx}]"
        filters.append(f"{cur_label}[{next_input_idx}:v]overlay={lx}:{ly}{out_label}")
        cur_label = out_label
        next_input_idx += 1

    # 3. Credit text watermark badge
    if credit_png and Path(str(credit_png)).is_file():
        inputs.extend(["-i", str(credit_png)])
        cx, cy = overlay_xy_expr(credit_position, margin=28)
        out_label = f"[v{next_input_idx}]"
        filters.append(f"{cur_label}[{next_input_idx}:v]overlay={cx}:{cy}{out_label}")
        cur_label = out_label
        next_input_idx += 1

    # 4. ASS word-level captions burn-in
    if ass_path and Path(str(ass_path)).is_file():
        escaped = escape_ffmpeg_filter_path(ass_path)
        out_label = "[vsub]"
        filters.append(f"{cur_label}ass='{escaped}'{out_label}")
        cur_label = out_label

    # 5. Optional Audio Mixing (Voice Boost + BGM loop/fade + Intro SFX)
    has_bgm = bool(bgm_path and Path(str(bgm_path)).is_file() and float(bgm_volume or 0.0) > 0.001)
    has_sfx = bool(sfx_path and Path(str(sfx_path)).is_file() and float(sfx_volume or 0.0) > 0.001)
    vb = max(0.1, min(3.0, float(voice_boost if voice_boost is not None else 1.0)))
    needs_audio_filter = has_bgm or has_sfx or (info["has_audio"] and abs(vb - 1.0) > 0.01)
    audio_map: Optional[str] = None

    if needs_audio_filter:
        audio_labels: List[str] = []
        if info["has_audio"]:
            filters.append(f"[0:a]volume={vb:.3f}[va]")
            audio_labels.append("[va]")

        if has_bgm:
            inputs.extend(["-stream_loop", "-1"])
            bstart = max(0.0, float(bgm_start or 0.0))
            if bstart > 0.0:
                inputs.extend(["-ss", f"{bstart:.2f}"])
            inputs.extend(["-i", str(bgm_path)])
            bvol = max(0.01, min(1.0, float(bgm_volume)))
            bgm_chain = f"[{next_input_idx}:a]volume={bvol:.3f}"
            if bgm_fade:
                bgm_chain += ",afade=t=in:st=0:d=1.5"
                clip_dur = float(info.get("duration") or 0.0)
                if clip_dur > 3.0:
                    bgm_chain += f",afade=t=out:st={max(0.0, clip_dur - 2.0):.2f}:d=2.0"
            bgm_chain += "[bgm]"
            filters.append(bgm_chain)
            audio_labels.append("[bgm]")
            next_input_idx += 1

        if has_sfx:
            inputs.extend(["-i", str(sfx_path)])
            svol = max(0.01, min(1.5, float(sfx_volume)))
            filters.append(f"[{next_input_idx}:a]volume={svol:.3f}[sfx]")
            audio_labels.append("[sfx]")
            next_input_idx += 1

        if len(audio_labels) >= 2:
            filters.append(
                f"{''.join(audio_labels)}amix=inputs={len(audio_labels)}:duration=first:dropout_transition=2:normalize=0[aout]"
            )
            audio_map = "[aout]"
        elif len(audio_labels) == 1:
            audio_map = audio_labels[0]

    if not filters:
        # Nothing to composite — stream copy into destination cleanly, or re-encode without filter_complex
        proc = run_hidden(
            [str(ffmpeg), "-hide_banner", "-loglevel", "error", "-y", "-i", str(src), "-c", "copy", str(dst)],
            timeout=120.0,
        )
        if proc.returncode == 0 and dst.is_file():
            return "copy"
        args = [*inputs, "-map", "0:v:0"]
        if info["has_audio"]:
            args.extend(["-map", "0:a:0?"])
        return run_ffmpeg_with_fallback(
            ffmpeg,
            args,
            dst,
            has_audio=info["has_audio"],
            encoder=encoder,
            quality=quality,
            use_gpu=use_gpu,
            on_log=on_log,
        )

    filter_complex = ";".join(filters)
    video_map = "0:v:0" if cur_label == "[0:v]" else cur_label
    args = [*inputs, "-filter_complex", filter_complex, "-map", video_map]
    output_has_audio = bool(audio_map or info["has_audio"])
    if audio_map:
        args.extend(["-map", audio_map])
    elif info["has_audio"]:
        args.extend(["-map", "0:a:0?"])

    return run_ffmpeg_with_fallback(
        ffmpeg,
        args,
        dst,
        has_audio=output_has_audio,
        encoder=encoder,
        quality=quality,
        use_gpu=use_gpu,
        on_log=on_log,
    )


def merge_clips(
    clip_paths: List[str | Path],
    output_path: str | Path,
    *,
    target_w: int = 1080,
    target_h: int = 1920,
    bin_dir: Optional[str | Path] = None,
    encoder: str = "libx264",
    quality: str = "balanced",
    use_gpu: bool = True,
    on_log: Optional[LogFn] = None,
) -> str:
    """Concatenate multiple finished clips cleanly into a single compilation MP4."""
    valid_paths = [Path(p) for p in clip_paths if Path(p).is_file()]
    if len(valid_paths) < 2:
        raise ValueError("At least 2 rendered clips are required for compilation merge.")

    ffmpeg = resolve_managed_binary("ffmpeg", bin_dir)
    if ffmpeg is None:
        raise RuntimeError("FFmpeg is not installed. Download it in Settings -> Dependencies.")

    dst = Path(output_path)
    dst.parent.mkdir(parents=True, exist_ok=True)

    infos = [probe_media_info(p, bin_dir=bin_dir) for p in valid_paths]
    any_audio = any(i["has_audio"] for i in infos)

    inputs: List[str] = []
    filters: List[str] = []
    concat_inputs: List[str] = []

    for idx, (p, info) in enumerate(zip(valid_paths, infos)):
        inputs.extend(["-i", str(p)])
        filters.append(
            f"[{idx}:v]scale={target_w}:{target_h}:force_original_aspect_ratio=decrease,"
            f"pad={target_w}:{target_h}:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1[v{idx}]"
        )
        if any_audio:
            if info["has_audio"]:
                filters.append(f"[{idx}:a]aresample=48000,aformat=channel_layouts=stereo[a{idx}]")
            else:
                dur = max(0.5, float(info.get("duration") or 1.0))
                filters.append(f"anullsrc=r=48000:cl=stereo,atrim=0:{dur:.3f}[a{idx}]")
            concat_inputs.append(f"[v{idx}][a{idx}]")
        else:
            concat_inputs.append(f"[v{idx}]")

    n = len(valid_paths)
    if any_audio:
        filters.append(f"{''.join(concat_inputs)}concat=n={n}:v=1:a=1[vout][aout]")
        args = [*inputs, "-filter_complex", ";".join(filters), "-map", "[vout]", "-map", "[aout]"]
    else:
        filters.append(f"{''.join(concat_inputs)}concat=n={n}:v=1:a=0[vout]")
        args = [*inputs, "-filter_complex", ";".join(filters), "-map", "[vout]"]

    if on_log:
        on_log(f"Merging {n} rendered clips into compilation video...")

    return run_ffmpeg_with_fallback(
        ffmpeg,
        args,
        dst,
        has_audio=any_audio,
        encoder=encoder,
        quality=quality,
        use_gpu=use_gpu,
        on_log=on_log,
        timeout=900.0,
    )


def generate_clip_thumbnail(
    video_path: str | Path,
    thumb_path: str | Path,
    *,
    bin_dir: Optional[str | Path] = None,
    seek_sec: float = 1.5,
) -> Optional[Path]:
    """Extract a crisp JPEG poster thumbnail from the finished clip."""
    ffmpeg = resolve_managed_binary("ffmpeg", bin_dir)
    if ffmpeg is None or not Path(video_path).is_file():
        return None
    out = Path(thumb_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    proc = run_hidden(
        [
            str(ffmpeg),
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-ss",
            f"{max(0.0, seek_sec):.2f}",
            "-i",
            str(video_path),
            "-frames:v",
            "1",
            "-q:v",
            "3",
            str(out),
        ],
        timeout=30.0,
    )
    return out if (proc.returncode == 0 and out.is_file()) else None
