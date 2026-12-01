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
            rate = str(stream.get("avg_frame_rate") or stream.get("r_frame_rate") or "30/1")
            if "/" in rate:
                n, d = rate.split("/", 1)
                if float(d) > 0:
                    info["fps"] = float(n) / float(d)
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
        half_h = target_h // 2
        return (
            f"[0:v]split=2[top_in][bot_in];"
            f"[top_in]crop=iw/2:ih:0:0,scale={target_w}:{half_h}:force_original_aspect_ratio=increase,"
            f"crop={target_w}:{half_h},setsar=1[top];"
            f"[bot_in]crop=iw/2:ih:iw/2:0,scale={target_w}:{half_h}:force_original_aspect_ratio=increase,"
            f"crop={target_w}:{half_h},setsar=1[bot];"
            f"[top][bot]vstack=inputs=2[vout]"
        )

    if mode == "corner_pip":
        pip_w = int(target_w * 0.34)
        pip_h = int(pip_w * 0.75)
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
    encoder: str = "libx264",
    quality: str = "balanced",
    use_gpu: bool = True,
    on_log: Optional[LogFn] = None,
) -> str:
    """Composite hook banner, logo, credit badge, and ASS captions onto the reframed clip."""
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

    # 1. Hook banner (timed overlay near top of frame)
    if hook_png and Path(str(hook_png)).is_file():
        inputs.extend(["-i", str(hook_png)])
        dur = max(1.0, float(hook_duration or 3.5))
        out_label = f"[v{next_input_idx}]"
        filters.append(
            f"{cur_label}[{next_input_idx}:v]overlay=(W-w)/2:H*0.10:enable='between(t,0,{dur:.2f})'{out_label}"
        )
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

    if not filters:
        # Nothing to composite — stream copy into destination cleanly
        proc = run_hidden(
            [str(ffmpeg), "-hide_banner", "-loglevel", "error", "-y", "-i", str(src), "-c", "copy", str(dst)],
            timeout=120.0,
        )
        if proc.returncode == 0 and dst.is_file():
            return "copy"

    filter_complex = ";".join(filters)
    args = [*inputs, "-filter_complex", filter_complex, "-map", cur_label]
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
