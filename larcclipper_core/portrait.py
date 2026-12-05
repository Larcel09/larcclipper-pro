"""MediaPipe FaceLandmarker + OpenCV active-speaker portrait reframer.

Tracks up to 5 faces per frame using MediaPipe 1.1+ Tasks API (`FaceLandmarker`
with `face_landmarker.task`), detects who is actively speaking via inner-lip
opening & motion variance, smooths horizontal framing with scene-cut snapping,
and pipes crisp cropped BGR frames directly to FFmpeg with GPU + CPU fallback.
Falls back gracefully to OpenCV Haar face detection or centered crop if
`face_landmarker.task` is not yet downloaded.
"""

from __future__ import annotations

import subprocess
import threading
from collections import deque
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import cv2
import numpy as np

from .constants import ASPECT_DIMENSIONS, SUBPROCESS_FLAGS
from .gpu import get_video_encode_args
from .helpers import resolve_face_landmarker_model, resolve_managed_binary

LogFn = Callable[[str], None]
ProgressFn = Callable[[float, str], None]


def smooth_camera_positions(
    raw_centers: List[float],
    scene_cuts: Optional[List[bool]] = None,
    *,
    alpha: float = 0.14,
    deadzone: float = 0.025,
) -> List[float]:
    """Smooth normalized horizontal camera centers [0..1] with deadzone and cut snapping."""
    if not raw_centers:
        return []
    cuts = scene_cuts or [False] * len(raw_centers)
    smoothed: List[float] = [float(raw_centers[0])]
    current = float(raw_centers[0])

    for i in range(1, len(raw_centers)):
        target = float(raw_centers[i])
        if i < len(cuts) and cuts[i]:
            current = target
        elif abs(target - current) > deadzone:
            current = current + (target - current) * alpha
        smoothed.append(max(0.0, min(1.0, current)))
    return smoothed


def compute_crop_box(
    src_w: int,
    src_h: int,
    target_w: int,
    target_h: int,
    center_x_norm: float,
) -> Tuple[int, int, int, int]:
    """Compute pixel crop box (x, y, crop_w, crop_h) preserving target aspect ratio."""
    target_aspect = target_w / max(1, target_h)
    src_aspect = src_w / max(1, src_h)

    if src_aspect >= target_aspect:
        crop_h = src_h
        crop_w = int(round(src_h * target_aspect))
    else:
        crop_w = src_w
        crop_h = int(round(src_w / target_aspect))

    crop_w = max(2, min(src_w, crop_w - (crop_w % 2)))
    crop_h = max(2, min(src_h, crop_h - (crop_h % 2)))

    cx = int(round(max(0.0, min(1.0, center_x_norm)) * src_w))
    x = max(0, min(src_w - crop_w, cx - crop_w // 2))
    y = max(0, (src_h - crop_h) // 2)
    return x, y, crop_w, crop_h


def _detect_faces_mediapipe(
    frame_rgb: np.ndarray,
    landmarker: Any,
    timestamp_ms: int,
) -> List[Dict[str, float]]:
    """Run MediaPipe FaceLandmarker on an RGB frame and return face centers + lip openness."""
    import mediapipe as mp

    mp_img = mp.Image(image_format=mp.ImageFormat.SRGB, data=frame_rgb)
    result = landmarker.detect_for_video(mp_img, timestamp_ms)
    faces: List[Dict[str, float]] = []
    if not result or not result.face_landmarks:
        return faces

    for lm_list in result.face_landmarks:
        if len(lm_list) < 200:
            continue
        xs = [p.x for p in lm_list]
        ys = [p.y for p in lm_list]
        min_x, max_x = min(xs), max(xs)
        min_y, max_y = min(ys), max(ys)
        face_h = max(0.01, max_y - min_y)
        face_area = max(0.0001, (max_x - min_x) * face_h)
        # Inner upper lip (13) and inner lower lip (14)
        lip_open = abs(lm_list[14].y - lm_list[13].y) / face_h
        cx = (min_x + max_x) * 0.5
        faces.append(
            {
                "cx": float(max(0.0, min(1.0, cx))),
                "area": float(face_area),
                "lip_open": float(lip_open),
            }
        )
    return faces


def _detect_faces_haar(frame_bgr: np.ndarray, cascade: Any) -> List[Dict[str, float]]:
    """Lightweight OpenCV Haar fallback when face_landmarker.task is not yet installed."""
    h, w = frame_bgr.shape[:2]
    gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
    rects = cascade.detectMultiScale(gray, scaleFactor=1.15, minNeighbors=5, minSize=(40, 40))
    faces: List[Dict[str, float]] = []
    for (x, y, fw, fh) in rects:
        faces.append(
            {
                "cx": float((x + fw * 0.5) / max(1, w)),
                "area": float((fw * fh) / max(1, w * h)),
                "lip_open": 0.0,
            }
        )
    return faces


def _analyze_speaker_track(
    input_path: Path,
    *,
    bin_dir: Optional[str | Path] = None,
    sample_every: int = 3,
    on_log: Optional[LogFn] = None,
) -> Tuple[List[float], List[bool], Dict[str, Any]]:
    """Pass 1: Detect active speaker horizontal track & scene cuts across the clip."""
    cap = cv2.VideoCapture(str(input_path))
    if not cap.isOpened():
        raise RuntimeError(f"OpenCV could not open video: {input_path}")

    fps = float(cap.get(cv2.CAP_PROP_FPS) or 30.0)
    if fps <= 1.0 or fps > 120.0:
        fps = 30.0
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 1280)
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 720)
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)

    model_path = resolve_face_landmarker_model(bin_dir)
    landmarker = None
    haar = None
    tracker_engine = "center_fallback"

    if model_path is not None:
        try:
            from mediapipe.tasks import python as mp_python
            from mediapipe.tasks.python import vision

            options = vision.FaceLandmarkerOptions(
                base_options=mp_python.BaseOptions(model_asset_buffer=model_path.read_bytes()),
                running_mode=vision.RunningMode.VIDEO,
                num_faces=5,
                min_face_detection_confidence=0.45,
                min_face_presence_confidence=0.45,
                min_tracking_confidence=0.45,
                output_face_blendshapes=False,
            )
            landmarker = vision.FaceLandmarker.create_from_options(options)
            tracker_engine = "mediapipe_face_landmarker"
            if on_log:
                on_log("Portrait tracking: MediaPipe FaceLandmarker active-speaker mode enabled.")
        except Exception as exc:
            if on_log:
                on_log(f"MediaPipe FaceLandmarker init warning ({exc}); falling back to OpenCV Haar.")

    if landmarker is None:
        haar_path = Path(cv2.data.haarcascades) / "haarcascade_frontalface_default.xml"
        if haar_path.is_file():
            haar = cv2.CascadeClassifier(str(haar_path))
            tracker_engine = "opencv_haar"
            if on_log:
                on_log(
                    "Portrait tracking: face_landmarker.task not installed — using OpenCV face tracking fallback."
                )

    raw_centers: List[float] = []
    scene_cuts: List[bool] = []
    prev_small: Optional[np.ndarray] = None
    last_cx = 0.5
    # Track recent lip openness per spatial bucket (left/center/right) for active speaker
    bucket_lips: Dict[int, deque[float]] = {i: deque(maxlen=8) for i in range(5)}
    frame_idx = 0
    last_ts_ms = -1

    try:
        while True:
            ok, frame = cap.read()
            if not ok:
                break

            # Cheap scene-cut check on 64x36 grayscale thumbnail
            small = cv2.resize(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), (64, 36))
            is_cut = False
            if prev_small is not None:
                diff = float(np.mean(cv2.absdiff(small, prev_small)))
                if diff > 34.0:
                    is_cut = True
            prev_small = small

            if frame_idx % max(1, sample_every) == 0 or is_cut:
                faces: List[Dict[str, float]] = []
                if landmarker is not None:
                    ts_ms = max(last_ts_ms + 1, int(round((frame_idx / fps) * 1000.0)))
                    last_ts_ms = ts_ms
                    rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                    faces = _detect_faces_mediapipe(rgb, landmarker, ts_ms)
                elif haar is not None:
                    faces = _detect_faces_haar(frame, haar)

                if faces:
                    best_cx = last_cx
                    best_score = -1.0
                    for f in faces:
                        bucket = min(4, max(0, int(f["cx"] * 5)))
                        bucket_lips[bucket].append(f["lip_open"])
                        hist = bucket_lips[bucket]
                        lip_activity = (
                            float(np.std(hist)) * 4.0 + f["lip_open"] * 2.5
                            if len(hist) >= 2
                            else f["lip_open"] * 2.5
                        )
                        # Weight active mouth movement + face prominence + slight stickiness
                        stickiness = 0.08 if abs(f["cx"] - last_cx) < 0.15 else 0.0
                        score = lip_activity * 2.0 + min(0.3, f["area"] * 4.0) + stickiness
                        if score > best_score:
                            best_score = score
                            best_cx = f["cx"]
                    last_cx = best_cx

            raw_centers.append(last_cx)
            scene_cuts.append(is_cut)
            frame_idx += 1
    finally:
        cap.release()
        if landmarker is not None:
            try:
                landmarker.close()
            except Exception:
                pass

    smoothed = smooth_camera_positions(raw_centers, scene_cuts)
    meta = {
        "fps": fps,
        "width": width,
        "height": height,
        "frame_count": len(smoothed) or total_frames,
        "tracker_engine": tracker_engine,
    }
    return smoothed, scene_cuts, meta


def _pipe_cropped_frames(
    input_path: Path,
    output_path: Path,
    ffmpeg_path: Path,
    centers: List[float],
    *,
    fps: float,
    target_w: int,
    target_h: int,
    has_audio: bool,
    encoder: str,
    quality: str,
    use_gpu: bool,
) -> Tuple[bool, str]:
    """Stream cropped & resized BGR frames to FFmpeg stdin and mux original audio."""
    encode_args = get_video_encode_args(encoder=encoder, quality=quality, use_gpu=use_gpu)
    cmd = [
        str(ffmpeg_path),
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-f",
        "rawvideo",
        "-vcodec",
        "rawvideo",
        "-pix_fmt",
        "bgr24",
        "-s",
        f"{target_w}x{target_h}",
        "-r",
        f"{fps:.4f}",
        "-i",
        "-",
    ]
    if has_audio:
        cmd.extend(["-i", str(input_path), "-map", "0:v:0", "-map", "1:a:0?"])
    else:
        cmd.extend(["-map", "0:v:0"])

    cmd.extend(encode_args)
    if has_audio:
        cmd.extend(["-c:a", "aac", "-b:a", "192k", "-shortest"])
    cmd.extend(["-movflags", "+faststart", str(output_path)])

    proc = subprocess.Popen(
        cmd,
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        creationflags=SUBPROCESS_FLAGS,
    )

    stderr_chunks: List[bytes] = []

    def _drain_stderr() -> None:
        if proc.stderr is None:
            return
        try:
            while True:
                chunk = proc.stderr.read(4096)
                if not chunk:
                    break
                if sum(len(c) for c in stderr_chunks) < 65536:
                    stderr_chunks.append(chunk)
        except Exception:
            pass
        finally:
            try:
                proc.stderr.close()
            except OSError:
                pass

    stderr_thread = threading.Thread(target=_drain_stderr, daemon=True)
    stderr_thread.start()

    cap = cv2.VideoCapture(str(input_path))
    idx = 0
    write_failed = False
    try:
        assert proc.stdin is not None
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            src_h, src_w = frame.shape[:2]
            cx = centers[idx] if idx < len(centers) else (centers[-1] if centers else 0.5)
            x, y, cw, ch = compute_crop_box(src_w, src_h, target_w, target_h, cx)
            cropped = frame[y : y + ch, x : x + cw]
            resized = cv2.resize(cropped, (target_w, target_h), interpolation=cv2.INTER_AREA)
            try:
                proc.stdin.write(resized.tobytes())
            except BrokenPipeError:
                break
            idx += 1
    except Exception:
        write_failed = True
        try:
            proc.kill()
        except OSError:
            pass
        raise
    finally:
        cap.release()
        if proc.stdin:
            try:
                proc.stdin.close()
            except OSError:
                pass
        if write_failed:
            try:
                proc.wait(timeout=5)
            except Exception:
                pass
            stderr_thread.join(timeout=2)

    try:
        proc.wait(timeout=600)
    except subprocess.TimeoutExpired:
        try:
            proc.kill()
        except OSError:
            pass
        proc.wait(timeout=10)
        stderr_thread.join(timeout=2)
        return False, "FFmpeg timed out while encoding reframed video."

    stderr_thread.join(timeout=5)
    stderr_txt = b"".join(stderr_chunks).decode("utf-8", errors="replace").strip()
    ok = proc.returncode == 0 and output_path.is_file() and output_path.stat().st_size > 1000
    return ok, stderr_txt


def reframe_active_speaker(
    input_path: str | Path,
    output_path: str | Path,
    *,
    aspect_ratio: str = "9:16",
    bin_dir: Optional[str | Path] = None,
    has_audio: bool = True,
    encoder: str = "libx264",
    quality: str = "balanced",
    use_gpu: bool = True,
    on_log: Optional[LogFn] = None,
    on_progress: Optional[ProgressFn] = None,
) -> Dict[str, Any]:
    """Reframe a clip using MediaPipe active-speaker tracking with automatic CPU fallback."""
    src = Path(input_path)
    dst = Path(output_path)
    dst.parent.mkdir(parents=True, exist_ok=True)

    ffmpeg = resolve_managed_binary("ffmpeg", bin_dir)
    if ffmpeg is None:
        raise RuntimeError("FFmpeg is not installed. Download it in Settings -> Dependencies.")

    target_w, target_h = ASPECT_DIMENSIONS.get(aspect_ratio, (1080, 1920))

    if on_progress:
        on_progress(15.0, "Tracking active speaker faces...")
    centers, _, meta = _analyze_speaker_track(src, bin_dir=bin_dir, on_log=on_log)

    if on_progress:
        on_progress(50.0, f"Encoding reframed video ({encoder if use_gpu else 'libx264'})...")

    actual_encoder = encoder if (use_gpu and encoder != "libx264") else "libx264"
    ok, err = _pipe_cropped_frames(
        src,
        dst,
        ffmpeg,
        centers,
        fps=meta["fps"],
        target_w=target_w,
        target_h=target_h,
        has_audio=has_audio,
        encoder=actual_encoder,
        quality=quality,
        use_gpu=(actual_encoder != "libx264"),
    )

    if not ok and actual_encoder != "libx264":
        if on_log:
            on_log(
                f"GPU encoder '{actual_encoder}' failed during reframing ({err[:160]}); "
                "retrying automatically on CPU (libx264)..."
            )
        actual_encoder = "libx264"
        ok, err = _pipe_cropped_frames(
            src,
            dst,
            ffmpeg,
            centers,
            fps=meta["fps"],
            target_w=target_w,
            target_h=target_h,
            has_audio=has_audio,
            encoder="libx264",
            quality=quality,
            use_gpu=False,
        )

    if not ok:
        raise RuntimeError(f"Active-speaker portrait render failed: {err[:300]}")

    return {
        "output_path": str(dst),
        "encoder_used": actual_encoder,
        "tracker_engine": meta["tracker_engine"],
        "width": target_w,
        "height": target_h,
    }
