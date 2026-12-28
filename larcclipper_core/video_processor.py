"""FFmpeg video processing: all 6 reframe modes, compositing overlays/captions & GPU->CPU fallback."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from .caption_generator import escape_ffmpeg_filter_path
from .constants import ASPECT_DIMENSIONS
from .fonts import get_bundled_fonts_dir
from .gpu import get_video_encode_args
from .helpers import resolve_managed_binary, run_hidden
from .portrait import detect_streamer_facecam, reframe_active_speaker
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

    resolved_path = Path(path).resolve()
    proc = run_hidden(
        [
            str(ffprobe),
            "-v",
            "quiet",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            str(resolved_path),
        ],
        timeout=20.0,
    )
    if proc.returncode != 0 or not proc.stdout.strip():
        return info

    data = json.loads(proc.stdout)
    info["duration"] = float((data.get("format") or {}).get("duration") or 0.0)
    found_video = False
    for stream in data.get("streams") or []:
        ctype = stream.get("codec_type")
        disp = stream.get("disposition") or {}
        if ctype == "video" and not found_video and not disp.get("attached_pic") and stream.get("width"):
            found_video = True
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


_CORNER_FACE_FALLBACK: Dict[str, Dict[str, float]] = {
    "top-left": {"cx": 0.18, "cy": 0.24, "w": 0.14, "h": 0.22},
    "top-right": {"cx": 0.82, "cy": 0.24, "w": 0.14, "h": 0.22},
    "bottom-left": {"cx": 0.18, "cy": 0.76, "w": 0.14, "h": 0.22},
    "bottom-right": {"cx": 0.82, "cy": 0.76, "w": 0.14, "h": 0.22},
}


def _fallback_facecam_box(facecam_corner: Optional[str]) -> Dict[str, float]:
    key = (facecam_corner or "").strip().lower()
    return _CORNER_FACE_FALLBACK.get(key, {"cx": 0.50, "cy": 0.36, "w": 0.18, "h": 0.28})


def compute_facecam_crop_rect(
    src_w: int,
    src_h: int,
    face: Dict[str, float],
    target_aspect: float,
) -> Tuple[int, int, int, int]:
    """Compute symmetric, edge-aware even ``(x, y, cw, ch)`` crop centering ``face`` with headroom."""
    sw = max(2, int(src_w))
    sh = max(2, int(src_h))
    aspect = max(0.1, float(target_aspect))

    cx = max(0.0, min(1.0, float(face.get("cx", face.get("face_cx", 0.5)))))
    cy = max(0.0, min(1.0, float(face.get("cy", face.get("face_cy", 0.45)))))
    fw = max(0.03, min(0.95, float(face.get("w", face.get("face_w", 0.14)))))
    fh = max(0.04, min(0.95, float(face.get("h", face.get("face_h", 0.20)))))

    face_w_px = fw * sw
    face_h_px = fh * sh
    # Keep eyes/face slightly above vertical midpoint so headroom & shoulders both frame cleanly
    crop_cx = cx * sw
    crop_cy = cy * sh + 0.07 * face_h_px

    min_w = min(float(sw), max(96.0, sw * 0.12))
    face_min_w = max(64.0, face_w_px * 1.85, face_h_px * 1.45 * aspect)
    ideal_w = max(face_w_px * 2.6, face_h_px * 1.85 * aspect, min_w)

    # Cap crop symmetrically around available distance to frame edges so corner facecams stay centered
    edge_x = max(1.0, min(crop_cx, sw - crop_cx))
    edge_y = max(1.0, min(crop_cy, sh - crop_cy))
    sym_max_w = max(face_min_w, edge_x * 2.0 * 1.08)
    sym_max_h = max(face_min_w / aspect, edge_y * 2.0 * 1.12)
    raw_w = max(face_min_w, min(ideal_w, sym_max_w, sym_max_h * aspect))
    raw_h = raw_w / aspect

    if raw_w > sw:
        raw_w = float(sw)
        raw_h = raw_w / aspect
    if raw_h > sh:
        raw_h = float(sh)
        raw_w = raw_h * aspect

    max_even_w = max(2, sw & ~1)
    max_even_h = max(2, sh & ~1)
    cw = max(2, min(max_even_w, int(round(raw_w / 2.0)) * 2))
    ch = max(2, min(max_even_h, int(round((cw / aspect) / 2.0)) * 2))
    if ch == max_even_h and cw > int(round((ch * aspect) / 2.0)) * 2:
        cw = max(2, min(max_even_w, int(round((ch * aspect) / 2.0)) * 2))

    x = max(0, min(sw - cw, int(round(crop_cx - cw / 2.0))))
    y = max(0, min(sh - ch, int(round(crop_cy - ch / 2.0))))
    # Ensure forehead stays inside top boundary even when face is near top edge
    face_top_margin = max(0, int(round(cy * sh - face_h_px * 0.65)))
    if y > face_top_margin:
        y = max(0, min(sh - ch, face_top_margin))
    if sw - cw >= 2:
        x = min(sw - cw, x & ~1)
    if sh - ch >= 2:
        y = min(sh - ch, y & ~1)
    return x, y, cw, ch


def compute_gameplay_crop_rect(
    src_w: int,
    src_h: int,
    target_aspect: float,
    *,
    facecam_corner: Optional[str] = None,
) -> Tuple[int, int, int, int]:
    """Compute exact dead-centered ``(x, y, cw, ch)`` gameplay crop."""
    del facecam_corner  # Kept for API compatibility; gameplay always stays dead-centered.
    sw = max(2, int(src_w))
    sh = max(2, int(src_h))
    aspect = max(0.1, float(target_aspect))
    src_aspect = sw / sh
    max_even_w = max(2, sw & ~1)
    max_even_h = max(2, sh & ~1)

    if src_aspect >= aspect:
        ch = max_even_h
        cw = max(2, min(max_even_w, int(round((ch * aspect) / 2.0)) * 2))
    else:
        cw = max_even_w
        ch = max(2, min(max_even_h, int(round((cw / aspect) / 2.0)) * 2))

    x = max(0, min(sw - cw, (sw - cw) // 2))
    y = max(0, min(sh - ch, (sh - ch) // 2))
    if sw - cw >= 2:
        x = min(sw - cw, x & ~1)
    if sh - ch >= 2:
        y = min(sh - ch, y & ~1)
    return x, y, cw, ch


def _build_reframe_filter(
    reframe_mode: str,
    target_w: int,
    target_h: int,
    *,
    src_w: int = 1920,
    src_h: int = 1080,
    facecam_corner: str = "bottom-right",
    detected_layout: Optional[Dict[str, Any]] = None,
) -> str:
    """Build FFmpeg filter_complex string for static/layout-aware reframe modes."""
    tw = max(2, int(target_w) & ~1)
    th = max(2, int(target_h) & ~1)
    sw = max(2, int(src_w or 1920))
    sh = max(2, int(src_h or 1080))
    mode = (reframe_mode or "center_blur").strip().lower()
    if mode == "split_screen":
        mode = "streamer_split"

    if mode == "original":
        ow = max(2, sw & ~1)
        oh = max(2, sh & ~1)
        return f"[0:v]scale={ow}:{oh},setsar=1[vout]"

    if mode == "face_tracking":
        return (
            f"[0:v]scale={tw}:{th}:force_original_aspect_ratio=increase,"
            f"crop={tw}:{th},setsar=1[vout]"
        )

    if mode == "center_black":
        return (
            f"[0:v]scale={tw}:{th}:force_original_aspect_ratio=decrease,"
            f"pad={tw}:{th}:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1[vout]"
        )

    layout_info = detected_layout or {}
    layout_kind = str(layout_info.get("layout") or "none").strip().lower()
    corner = (facecam_corner or "bottom-right").strip().lower()

    if mode == "streamer_split":
        if layout_kind == "dual_host":
            top_h = max(2, (th // 2) & ~1)
            bot_h = max(2, (th - top_h) & ~1)
            left_face = layout_info.get("left") or {"cx": 0.25, "cy": 0.42, "w": 0.16, "h": 0.25}
            right_face = layout_info.get("right") or {"cx": 0.75, "cy": 0.42, "w": 0.16, "h": 0.25}
            tx, ty, tcw, tch = compute_facecam_crop_rect(sw, sh, left_face, tw / top_h)
            bx, by, bcw, bch = compute_facecam_crop_rect(sw, sh, right_face, tw / bot_h)
        else:
            top_h = max(2, int(th * 0.42) & ~1)
            bot_h = max(2, (th - top_h) & ~1)
            if layout_kind == "facecam":
                detected_corner = str(layout_info.get("corner") or corner).strip().lower()
                tx, ty, tcw, tch = compute_facecam_crop_rect(sw, sh, layout_info, tw / top_h)
                bx, by, bcw, bch = compute_gameplay_crop_rect(
                    sw, sh, tw / bot_h, facecam_corner=detected_corner
                )
            elif layout_kind == "center_single":
                tx, ty, tcw, tch = compute_facecam_crop_rect(sw, sh, layout_info, tw / top_h)
                bx, by, bcw, bch = compute_gameplay_crop_rect(sw, sh, tw / bot_h, facecam_corner=None)
            else:
                fallback_face = _fallback_facecam_box(corner)
                tx, ty, tcw, tch = compute_facecam_crop_rect(sw, sh, fallback_face, tw / top_h)
                bx, by, bcw, bch = compute_gameplay_crop_rect(sw, sh, tw / bot_h, facecam_corner=corner)

        return (
            f"[0:v]split=2[top_in][bot_in];"
            f"[top_in]crop={tcw}:{tch}:{tx}:{ty},scale={tw}:{top_h}:flags=lanczos,"
            f"drawbox=x=0:y=ih-2:w=iw:h=2:color=0x111318@0.92:t=fill,setsar=1[top];"
            f"[bot_in]crop={bcw}:{bch}:{bx}:{by},scale={tw}:{bot_h}:flags=lanczos,setsar=1[bot];"
            f"[top][bot]vstack=inputs=2[vout]"
        )

    if mode == "corner_pip":
        pip_w = max(2, min(int(tw * 0.32), int(th * 0.30)) & ~1)
        pip_h = max(2, int(round(pip_w * 0.75)) & ~1)
        if layout_kind in ("facecam", "center_single"):
            pip_face = layout_info
            gp_corner = str(layout_info.get("corner") or "").strip().lower() if layout_kind == "facecam" else None
        elif layout_kind == "dual_host":
            pip_face = layout_info.get("left") or _fallback_facecam_box(corner)
            gp_corner = None
        else:
            pip_face = _fallback_facecam_box(corner)
            gp_corner = None

        gx, gy, gcw, gch = compute_gameplay_crop_rect(sw, sh, tw / th, facecam_corner=gp_corner)
        px, py, pcw, pch = compute_facecam_crop_rect(sw, sh, pip_face, pip_w / pip_h)

        top_y = "180" if th >= 1500 else str(max(16, int(th * 0.08)))
        bot_m = "340" if th >= 1500 else str(max(16, int(th * 0.12)))
        xy_map = {
            "top-left": f"32:{top_y}",
            "top-right": f"W-w-32:{top_y}",
            "bottom-left": f"32:H-h-{bot_m}",
            "bottom-right": f"W-w-32:H-h-{bot_m}",
        }
        overlay_xy = xy_map.get(corner, f"W-w-32:H-h-{bot_m}")

        return (
            f"[0:v]split=2[main_in][pip_in];"
            f"[main_in]crop={gcw}:{gch}:{gx}:{gy},scale={tw}:{th}:flags=lanczos,setsar=1[bg];"
            f"[pip_in]crop={pcw}:{pch}:{px}:{py},scale={pip_w}:{pip_h}:flags=lanczos,"
            f"drawbox=x=0:y=0:w=iw:h=ih:color=0x111318@0.95:t=3,setsar=1[pip];"
            f"[bg][pip]overlay={overlay_xy}[vout]"
        )

    # Default: center_blur (quarter-res blur + bilinear upscale — visually identical at ~15x lower CPU cost)
    bw = max(64, (tw // 4) & ~1)
    bh = max(64, (th // 4) & ~1)
    blur_r = 6 if min(bw, bh) >= 64 else max(2, min(bw, bh) // 8)
    return (
        f"[0:v]split=2[bg_in][fg_in];"
        f"[bg_in]scale={bw}:{bh}:force_original_aspect_ratio=increase:flags=fast_bilinear,"
        f"crop={bw}:{bh},boxblur={blur_r}:2,eq=brightness=-0.10:saturation=0.90,"
        f"scale={tw}:{th}:flags=bilinear,setsar=1[bg];"
        f"[fg_in]scale={tw}:{th}:force_original_aspect_ratio=decrease,setsar=1[fg];"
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
    smoothing: float = 75.0,
    auto_split_2: bool = False,
    facecam_corner: str = "bottom-right",
    on_log: Optional[LogFn] = None,
    on_progress: Optional[ProgressFn] = None,
) -> Dict[str, Any]:
    """Reframe a source clip into the requested aspect ratio and framing mode."""
    src = Path(input_path)
    dst = Path(output_path)
    info = probe_media_info(src, bin_dir=bin_dir)
    mode = (reframe_mode or "face_tracking").strip().lower()
    if mode == "split_screen":
        mode = "streamer_split"

    if mode == "original":
        if on_progress:
            on_progress(100.0, "Preserving original 16:9 framing...")
        return {
            "output_path": str(src),
            "encoder_used": "copy",
            "tracker_engine": "original",
            "width": int(info.get("width") or 1920),
            "height": int(info.get("height") or 1080),
        }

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
            smoothing=smoothing,
            auto_split_2=auto_split_2,
            on_log=on_log,
            on_progress=on_progress,
        )

    ffmpeg = resolve_managed_binary("ffmpeg", bin_dir)
    if ffmpeg is None:
        raise RuntimeError("FFmpeg is not installed. Download it in Settings -> Dependencies.")

    detected_layout: Optional[Dict[str, Any]] = None
    if mode in ("streamer_split", "corner_pip"):
        if on_progress:
            on_progress(15.0, "Detecting facecam and framing layout...")
        detected_layout = detect_streamer_facecam(src, bin_dir=bin_dir)
        if on_log and detected_layout:
            corner_msg = f" ({detected_layout.get('corner')})" if detected_layout.get("corner") else ""
            coords_msg = (
                f" @ ({detected_layout.get('face_cx')}, {detected_layout.get('face_cy')}) conf={detected_layout.get('confidence', 0)}"
                if "face_cx" in detected_layout
                else ""
            )
            on_log(
                f"Auto layout detected ({mode}): {detected_layout.get('layout', 'none')}{corner_msg}{coords_msg}"
            )

    target_w, target_h = ASPECT_DIMENSIONS.get(aspect_ratio, (1080, 1920))
    fgraph = _build_reframe_filter(
        mode,
        target_w,
        target_h,
        src_w=int(info.get("width") or 1920),
        src_h=int(info.get("height") or 1080),
        facecam_corner=facecam_corner,
        detected_layout=detected_layout,
    )
    args = ["-i", str(src), "-filter_complex", fgraph, "-map", "[vout]"]
    if info["has_audio"]:
        args.extend(["-map", "0:a:0?"])

    if on_progress:
        on_progress(45.0, f"Encoding reframed video ({mode})...")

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
    if on_progress:
        on_progress(100.0, "Reframing complete.")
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
    hook_pos_x: float = 50.0,
    hook_pos_y: float = 8.0,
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
    tts_audio_path: Optional[str | Path] = None,
    tts_volume: float = 1.1,
    intro_hold_seconds: float = 0.0,
    voice_boost: float = 1.0,
    encoder: str = "libx264",
    quality: str = "balanced",
    use_gpu: bool = True,
    on_log: Optional[LogFn] = None,
) -> str:
    """Composite hook banner, logo, credit badge, ASS captions, and optional BGM/SFX/voice audio mix."""
    src = Path(input_path).resolve()
    dst = Path(output_path)
    ffmpeg = resolve_managed_binary("ffmpeg", bin_dir)
    if ffmpeg is None:
        raise RuntimeError("FFmpeg is not installed. Download it in Settings -> Dependencies.")

    info = probe_media_info(src, bin_dir=bin_dir)
    inputs: List[str] = ["-i", str(src)]
    filters: List[str] = []
    cur_label = "[0:v]"
    next_input_idx = 1

    # 0. Intro freeze-frame hold for Hook TTS narration (before overlays & captions)
    intro_hold = max(0.0, float(intro_hold_seconds or 0.0))
    if intro_hold > 0.0:
        filters.append(f"[0:v]tpad=start_duration={intro_hold:.3f}:start_mode=clone[vtpad]")
        cur_label = "[vtpad]"

    # 1. Hook banner (timed overlay with clamped X/Y anchor; hook_duration <= 0 means entire clip)
    if hook_png and Path(str(hook_png)).is_file():
        out_label = f"[v{next_input_idx}]"
        hx = max(0.10, min(0.90, float(50.0 if hook_pos_x is None else hook_pos_x) / 100.0))
        hy = max(0.04, min(0.85, float(8.0 if hook_pos_y is None else hook_pos_y) / 100.0))
        overlay_xy = (
            f"'max(W*0.04,min(W-w-W*0.04,W*{hx:.4f}-w/2))':"
            f"'max(H*0.02,min(H-h-H*0.02,H*{hy:.4f}))'"
        )
        raw_dur = 3.5 if hook_duration is None else float(hook_duration)
        if raw_dur > 0:
            dur = max(1.0, raw_dur, intro_hold + 0.4) if intro_hold > 0.0 else max(1.0, raw_dur)
            fade_out_st = max(0.30, dur - 0.30)
            inputs.extend(["-loop", "1", "-t", f"{dur + 0.1:.2f}", "-i", str(hook_png)])
            hk_label = f"[hk{next_input_idx}]"
            filters.append(
                f"[{next_input_idx}:v]format=rgba,"
                f"fade=t=in:st=0:d=0.22:alpha=1,"
                f"fade=t=out:st={fade_out_st:.2f}:d=0.30:alpha=1{hk_label}"
            )
            filters.append(
                f"{cur_label}{hk_label}overlay={overlay_xy}:shortest=0:eof_action=pass{out_label}"
            )
        else:
            inputs.extend(["-i", str(hook_png)])
            filters.append(f"{cur_label}[{next_input_idx}:v]overlay={overlay_xy}{out_label}")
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
        fonts_dir = get_bundled_fonts_dir()
        out_label = "[vsub]"
        if fonts_dir is not None:
            escaped_fonts = escape_ffmpeg_filter_path(fonts_dir)
            filters.append(f"{cur_label}ass='{escaped}':fontsdir='{escaped_fonts}'{out_label}")
        else:
            filters.append(f"{cur_label}ass='{escaped}'{out_label}")
        cur_label = out_label

    # 5. Optional Audio Mixing (Voice Boost + Hook TTS + BGM loop/fade + Intro SFX)
    has_bgm = bool(bgm_path and Path(str(bgm_path)).is_file() and float(bgm_volume or 0.0) > 0.001)
    has_sfx = bool(sfx_path and Path(str(sfx_path)).is_file() and float(sfx_volume or 0.0) > 0.001)
    tvol_raw = 1.1 if tts_volume is None else float(tts_volume)
    has_tts = bool(tts_audio_path and Path(str(tts_audio_path)).is_file() and tvol_raw > 0.001)
    vb = max(0.1, min(3.0, float(voice_boost if voice_boost is not None else 1.0)))
    needs_audio_filter = (
        has_bgm
        or has_sfx
        or has_tts
        or (info["has_audio"] and (intro_hold > 0.0 or abs(vb - 1.0) > 0.01))
    )
    audio_map: Optional[str] = None

    if needs_audio_filter:
        clip_dur = float(info.get("duration") or 0.0)
        total_dur = clip_dur + intro_hold
        audio_labels: List[str] = []

        if info["has_audio"]:
            va_chain = f"[0:a]volume={vb:.3f}"
            if intro_hold > 0.0:
                delay_ms = int(round(intro_hold * 1000))
                va_chain += f",adelay={delay_ms}:all=1"
            va_chain += ",aresample=48000,aformat=channel_layouts=stereo[va]"
            filters.append(va_chain)
            audio_labels.append("[va]")
        elif has_bgm or has_sfx or has_tts:
            filters.append(f"anullsrc=r=48000:cl=stereo,atrim=duration={max(0.5, total_dur):.3f}[va]")
            audio_labels.append("[va]")

        if has_tts:
            inputs.extend(["-i", str(Path(str(tts_audio_path)).resolve())])
            tvol = max(0.1, min(2.0, tvol_raw))
            filters.append(
                f"[{next_input_idx}:a]aresample=48000,aformat=channel_layouts=stereo,volume={tvol:.3f}[tts]"
            )
            audio_labels.append("[tts]")
            next_input_idx += 1

        if has_bgm:
            inputs.extend(["-stream_loop", "-1"])
            bstart = max(0.0, float(bgm_start or 0.0))
            if bstart > 0.0:
                inputs.extend(["-ss", f"{bstart:.2f}"])
            inputs.extend(["-i", str(Path(str(bgm_path)).resolve())])
            bvol = max(0.01, min(1.0, float(bgm_volume)))
            bgm_chain = f"[{next_input_idx}:a]aresample=48000,aformat=channel_layouts=stereo,volume={bvol:.3f}"
            if bgm_fade:
                bgm_chain += ",afade=t=in:st=0:d=1.5"
                if total_dur > 3.0:
                    bgm_chain += f",afade=t=out:st={max(0.0, total_dur - 2.0):.2f}:d=2.0"
            bgm_chain += "[bgm]"
            filters.append(bgm_chain)
            audio_labels.append("[bgm]")
            next_input_idx += 1

        if has_sfx:
            inputs.extend(["-i", str(Path(str(sfx_path)).resolve())])
            svol = max(0.01, min(1.5, float(sfx_volume)))
            filters.append(
                f"[{next_input_idx}:a]aresample=48000,aformat=channel_layouts=stereo,volume={svol:.3f}[sfx]"
            )
            audio_labels.append("[sfx]")
            next_input_idx += 1

        if len(audio_labels) >= 2:
            filters.append(
                f"{''.join(audio_labels)}amix=inputs={len(audio_labels)}:duration=first:dropout_transition=0:normalize=0[aout]"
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
    all_same_audio = all(i["has_audio"] == any_audio for i in infos)
    all_match_target = all(
        int(i.get("width") or 0) == target_w and int(i.get("height") or 0) == target_h
        for i in infos
    )
    ref_fps = float(infos[0].get("fps") or 30.0)
    all_same_fps = all(abs(float(i.get("fps") or 30.0) - ref_fps) < 0.2 for i in infos)

    if all_same_audio and all_match_target and all_same_fps:
        concat_list = dst.parent / f".concat_{dst.stem}.txt"
        try:
            lines = []
            for p in valid_paths:
                escaped_p = p.resolve().as_posix().replace("'", "'\\''")
                lines.append(f"file '{escaped_p}'")
            concat_list.write_text("\n".join(lines) + "\n", encoding="utf-8")
            copy_proc = run_hidden(
                [
                    str(ffmpeg),
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-y",
                    "-f",
                    "concat",
                    "-safe",
                    "0",
                    "-i",
                    str(concat_list),
                    "-c",
                    "copy",
                    "-movflags",
                    "+faststart",
                    str(dst),
                ],
                timeout=300.0,
            )
            if copy_proc.returncode == 0 and dst.is_file() and dst.stat().st_size > 1000:
                if on_log:
                    on_log(f"Merged {len(valid_paths)} clips losslessly via stream copy.")
                return "copy"
        except OSError:
            pass
        finally:
            try:
                concat_list.unlink(missing_ok=True)
            except OSError:
                pass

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
