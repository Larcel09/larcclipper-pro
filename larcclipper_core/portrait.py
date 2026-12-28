"""MediaPipe FaceLandmarker + OpenCV active-speaker portrait reframer (v2).

100% automatic portrait reframing with:
- MediaPipe 1.1+ FaceLandmarker `FaceBlendshapes` active-speaker scoring
  (`jawOpen`, `mouthFunnel`, `mouthPucker`) with 24-landmark `LIP_INDICES` fallback
- Speaker-hold hysteresis (`min_hold_frames`) + scene-cut instant snapping
- Smooth linear sample interpolation across non-sampled frames + 1.5s no-face center drift
- Dynamic `auto_split_2` top/bottom dual-speaker composition (filtering phantom faces)
- Automatic spatial-cluster `detect_streamer_facecam` (corner facecam vs dual-host vs center)
- Bounded-queue FFmpeg pipe writer with stall watchdog + OpenCV Haar / CPU libx264 fallbacks
"""

from __future__ import annotations

import math
import queue
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import cv2
import numpy as np

from .constants import ASPECT_DIMENSIONS, SUBPROCESS_FLAGS
from .gpu import get_video_encode_args
from .helpers import resolve_face_landmarker_model, resolve_managed_binary

LogFn = Callable[[str], None]
ProgressFn = Callable[[float, str], None]

# 24 inner + key outer MediaPipe FaceMesh lip landmarks for span-ratio fallback
LIP_INDICES: Tuple[int, ...] = (
    78, 191, 80, 81, 82, 13, 312, 311, 310, 415,
    308, 324, 318, 402, 317, 14, 87, 178, 88, 95,
    61, 291, 0, 17,
)


def smoothing_to_alpha(smoothing: float) -> float:
    """Map UI smoothing slider (0..100, 100 = smoothest) to EMA alpha in [0.04, 0.45]."""
    val = max(0.0, min(100.0, float(75.0 if smoothing is None else smoothing)))
    return 0.45 - (val / 100.0) * (0.45 - 0.04)


def interpolate_sampled_centers(
    sampled: List[Optional[float]],
    scene_cuts: List[bool],
) -> List[float]:
    """Linearly interpolate ``None`` gaps between sampled centers, breaking at scene cuts."""
    n = len(sampled)
    if n == 0:
        return []

    cuts = [bool(scene_cuts[i]) if i < len(scene_cuts) else False for i in range(n)]
    cut_indices = [i for i in range(1, n) if cuts[i]]
    boundaries = [0, *cut_indices, n]

    out = [0.5] * n
    for seg_idx in range(len(boundaries) - 1):
        start, end = boundaries[seg_idx], boundaries[seg_idx + 1]
        known = [
            (i, max(0.0, min(1.0, float(sampled[i]))))
            for i in range(start, end)
            if sampled[i] is not None
        ]
        if not known:
            continue

        first_idx, first_val = known[0]
        for i in range(start, first_idx):
            out[i] = first_val

        for k in range(len(known) - 1):
            idx_a, val_a = known[k]
            idx_b, val_b = known[k + 1]
            span = max(1, idx_b - idx_a)
            for i in range(idx_a, idx_b + 1):
                t = (i - idx_a) / span
                out[i] = val_a + (val_b - val_a) * t

        last_idx, last_val = known[-1]
        for i in range(last_idx, end):
            out[i] = last_val

    return [max(0.0, min(1.0, v)) for v in out]


def select_active_speaker(
    faces: List[Dict[str, float]],
    *,
    current_cx: float,
    hold_frames: int,
    min_hold_frames: int,
    is_cut: bool = False,
) -> Tuple[float, int]:
    """Automatically select active speaker center with hold hysteresis (zero manual override)."""
    cur = max(0.0, min(1.0, float(current_cx)))
    if not faces:
        return cur, hold_frames + 1

    same_face: Optional[Dict[str, float]] = None
    best_dist = 0.15
    for f in faces:
        dist = abs(float(f["cx"]) - cur)
        if dist < best_dist:
            best_dist = dist
            same_face = f

    best_face = faces[0]
    best_score = -1.0
    for f in faces:
        cx = float(f["cx"])
        area = float(f.get("area", 0.04))
        speak = float(f.get("speak_score", f.get("lip_open", 0.0)))
        stickiness = 0.04 if abs(cx - cur) < 0.12 else 0.0
        score = speak * 2.5 + min(0.30, area * 3.0) + stickiness
        if score > best_score:
            best_score = score
            best_face = f

    best_cx = max(0.0, min(1.0, float(best_face["cx"])))
    if is_cut:
        return best_cx, 0

    is_same_speaker = abs(best_cx - cur) < 0.12
    if is_same_speaker:
        return best_cx, hold_frames + 1

    if hold_frames < min_hold_frames:
        stay_cx = max(0.0, min(1.0, float(same_face["cx"]))) if same_face is not None else cur
        return stay_cx, hold_frames + 1

    return best_cx, 0


def detect_dual_speaker_frames(
    per_frame_faces: List[List[Dict[str, float]]],
    *,
    min_consecutive: int = 8,
) -> List[Optional[Tuple[float, float]]]:
    """Identify sustained dual-speaker 2-shot frames, filtering brief phantom faces."""
    n = len(per_frame_faces)
    candidates: List[Optional[Tuple[float, float]]] = [None] * n

    for idx, faces in enumerate(per_frame_faces):
        prominent = [f for f in faces if float(f.get("area", 0.0)) >= 0.015]
        if len(prominent) < 2:
            continue
        prominent.sort(key=lambda f: float(f.get("area", 0.0)), reverse=True)
        for a_i in range(len(prominent)):
            matched = False
            for b_i in range(a_i + 1, len(prominent)):
                c1 = max(0.0, min(1.0, float(prominent[a_i]["cx"])))
                c2 = max(0.0, min(1.0, float(prominent[b_i]["cx"])))
                if abs(c1 - c2) >= 0.28:
                    candidates[idx] = (min(c1, c2), max(c1, c2))
                    matched = True
                    break
            if matched:
                break

    req = max(1, int(min_consecutive))
    result: List[Optional[Tuple[float, float]]] = [None] * n
    run_start: Optional[int] = None
    for idx in range(n + 1):
        active = idx < n and candidates[idx] is not None
        if active and run_start is None:
            run_start = idx
        elif not active and run_start is not None:
            if (idx - run_start) >= req:
                for k in range(run_start, idx):
                    result[k] = candidates[k]
            run_start = None
    return result


def smooth_camera_positions(
    raw_centers: List[float],
    scene_cuts: Optional[List[bool]] = None,
    *,
    alpha: float = 0.14,
    deadzone: float = 0.025,
    snap_threshold: float = 0.35,
) -> List[float]:
    """Smooth normalized horizontal camera centers [0..1] with deadzone and cut/jump snapping."""
    if not raw_centers:
        return []
    cuts = scene_cuts or [False] * len(raw_centers)
    current = max(0.0, min(1.0, float(raw_centers[0])))
    smoothed: List[float] = [current]

    for i in range(1, len(raw_centers)):
        target = max(0.0, min(1.0, float(raw_centers[i])))
        is_cut = i < len(cuts) and bool(cuts[i])
        diff = abs(target - current)
        if is_cut or diff >= snap_threshold:
            current = target
        elif diff > deadzone:
            current = current + (target - current) * alpha
        smoothed.append(max(0.0, min(1.0, current)))
    return smoothed


def _smooth_dual_tracks(
    dual_centers: List[Optional[Tuple[float, float]]],
    *,
    alpha: float,
) -> List[Optional[Tuple[float, float]]]:
    """Apply EMA smoothing across contiguous dual-speaker runs without leaking across gaps."""
    out: List[Optional[Tuple[float, float]]] = list(dual_centers)
    n = len(out)
    run_start: Optional[int] = None
    for i in range(n + 1):
        active = i < n and out[i] is not None
        if active and run_start is None:
            run_start = i
        elif not active and run_start is not None:
            if i - run_start > 1:
                lefts = smooth_camera_positions([out[k][0] for k in range(run_start, i)], alpha=alpha)  # type: ignore[index]
                rights = smooth_camera_positions([out[k][1] for k in range(run_start, i)], alpha=alpha)  # type: ignore[index]
                for offset, k in enumerate(range(run_start, i)):
                    out[k] = (lefts[offset], rights[offset])
            run_start = None
    return out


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
    timestamp_ms: int = 0,
    *,
    is_video: bool = True,
) -> List[Dict[str, float]]:
    """Run MediaPipe FaceLandmarker and extract geometry + FaceBlendshapes speak_score."""
    import mediapipe as mp

    mp_img = mp.Image(image_format=mp.ImageFormat.SRGB, data=frame_rgb)
    result = landmarker.detect_for_video(mp_img, timestamp_ms) if is_video else landmarker.detect(mp_img)
    faces: List[Dict[str, float]] = []
    if not result or not result.face_landmarks:
        return faces

    blendshape_lists = getattr(result, "face_blendshapes", None) or []
    for idx, lm_list in enumerate(result.face_landmarks):
        if len(lm_list) < 200:
            continue
        xs = [p.x for p in lm_list]
        ys = [p.y for p in lm_list]
        min_x, max_x = min(xs), max(xs)
        min_y, max_y = min(ys), max(ys)
        face_w = max(0.01, max_x - min_x)
        face_h = max(0.01, max_y - min_y)
        face_area = max(0.0001, face_w * face_h)
        lip_open = abs(lm_list[14].y - lm_list[13].y) / face_h

        lip_ys = [lm_list[i].y for i in LIP_INDICES if i < len(lm_list)]
        lip_span_ratio = ((max(lip_ys) - min(lip_ys)) / face_h) if lip_ys else lip_open

        speak_score = lip_span_ratio
        if idx < len(blendshape_lists) and blendshape_lists[idx]:
            bs = {
                cat.category_name: float(cat.score or 0.0)
                for cat in blendshape_lists[idx]
                if getattr(cat, "category_name", None)
            }
            if bs:
                speak_score = (
                    bs.get("jawOpen", 0.0) * 1.4
                    + bs.get("mouthFunnel", 0.0) * 0.6
                    + bs.get("mouthPucker", 0.0) * 0.4
                )

        faces.append(
            {
                "cx": float(max(0.0, min(1.0, (min_x + max_x) * 0.5))),
                "cy": float(max(0.0, min(1.0, (min_y + max_y) * 0.5))),
                "w": float(max(0.0, min(1.0, face_w))),
                "h": float(max(0.0, min(1.0, face_h))),
                "area": float(face_area),
                "lip_open": float(lip_open),
                "speak_score": float(speak_score),
            }
        )
    return faces


def _detect_faces_haar(frame_bgr: np.ndarray, cascade: Any) -> List[Dict[str, float]]:
    """Lightweight OpenCV Haar fallback when face_landmarker.task is not yet installed."""
    if cascade is None:
        return []
    empty_fn = getattr(cascade, "empty", None)
    if callable(empty_fn):
        try:
            if empty_fn() is True:
                return []
        except Exception:
            pass
    h, w = frame_bgr.shape[:2]
    gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
    rects = cascade.detectMultiScale(gray, scaleFactor=1.15, minNeighbors=5, minSize=(40, 40))
    faces: List[Dict[str, float]] = []
    for (x, y, fw, fh) in rects:
        faces.append(
            {
                "cx": float(max(0.0, min(1.0, (x + fw * 0.5) / max(1, w)))),
                "cy": float(max(0.0, min(1.0, (y + fh * 0.5) / max(1, h)))),
                "w": float(max(0.0, min(1.0, fw / max(1, w)))),
                "h": float(max(0.0, min(1.0, fh / max(1, h)))),
                "area": float((fw * fh) / max(1, w * h)),
                "lip_open": 0.0,
                "speak_score": 0.0,
            }
        )
    return faces


def _init_face_detector(
    bin_dir: Optional[str | Path],
    *,
    running_mode_name: str,
    output_blendshapes: bool,
    min_detection_confidence: Optional[float] = None,
    on_log: Optional[LogFn] = None,
) -> Tuple[Any, Any, str]:
    """Initialize MediaPipe FaceLandmarker (via Unicode-safe buffer) or OpenCV Haar fallback."""
    model_path = resolve_face_landmarker_model(bin_dir)
    landmarker = None
    haar = None
    tracker_engine = "center_fallback"
    det_conf = (
        float(min_detection_confidence)
        if min_detection_confidence is not None
        else (0.35 if running_mode_name == "VIDEO" else 0.22)
    )

    if model_path is not None:
        try:
            from mediapipe.tasks import python as mp_python
            from mediapipe.tasks.python import vision

            mode = vision.RunningMode.VIDEO if running_mode_name == "VIDEO" else vision.RunningMode.IMAGE
            options = vision.FaceLandmarkerOptions(
                base_options=mp_python.BaseOptions(model_asset_buffer=model_path.read_bytes()),
                running_mode=mode,
                num_faces=5,
                min_face_detection_confidence=det_conf,
                min_face_presence_confidence=det_conf,
                min_tracking_confidence=det_conf,
                output_face_blendshapes=output_blendshapes,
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
            cand = cv2.CascadeClassifier(str(haar_path))
            empty_fn = getattr(cand, "empty", None)
            is_empty = callable(empty_fn) and (empty_fn() is True)
            if not is_empty:
                haar = cand
                tracker_engine = "opencv_haar"
                if on_log:
                    on_log(
                        "Portrait tracking: face_landmarker.task not installed — using OpenCV face tracking fallback."
                    )

    return landmarker, haar, tracker_engine


_PERIPHERAL_FACECAM_TILES: Tuple[Tuple[float, float, float, float], ...] = (
    # 4 tight near-square corner tiles (32% x 44% -> optimal MediaPipe small-face recall)
    (0.00, 0.00, 0.32, 0.44),
    (0.68, 0.00, 1.00, 0.44),
    (0.00, 0.56, 0.32, 1.00),
    (0.68, 0.56, 1.00, 1.00),
    # 2 overlapping mid-side tiles (32% x 44% -> catches mid-left / mid-right streamer cams)
    (0.00, 0.28, 0.32, 0.72),
    (0.68, 0.28, 1.00, 0.72),
    # 2 top/bottom center edge tiles (32% x 44%)
    (0.34, 0.00, 0.66, 0.44),
    (0.34, 0.56, 0.66, 1.00),
)


def _deduplicate_frame_faces(faces: List[Dict[str, float]]) -> List[Dict[str, float]]:
    """Collapse overlapping full-frame & multi-scale tile detections of the same physical face."""
    if len(faces) <= 1:
        return list(faces)
    deduped: List[Dict[str, float]] = []
    # Prefer tile-refined detections first (higher spatial resolution on small facecams)
    ordered = sorted(faces, key=lambda f: (1 if f.get("_from_tile") else 0, float(f.get("area", 0.0))), reverse=True)
    for cand in ordered:
        cx = float(cand.get("cx", 0.5))
        cy = float(cand.get("cy", 0.5))
        cw = float(cand.get("w", 0.1))
        ch = float(cand.get("h", 0.1))
        merged = False
        for existing in deduped:
            dist = math.hypot(cx - float(existing["cx"]), cy - float(existing["cy"]))
            thresh = max(0.055, 0.50 * max(min(cw, float(existing["w"])), min(ch, float(existing["h"]))))
            if dist <= thresh:
                merged = True
                break
        if not merged:
            clean = {k: v for k, v in cand.items() if k != "_from_tile"}
            deduped.append(clean)
    return deduped


def _cluster_face_observations(per_frame_faces: List[List[Dict[str, float]]]) -> List[Dict[str, Any]]:
    """Group per-frame face detections into spatially consistent clusters."""
    clusters: List[Dict[str, Any]] = []
    total_frames = len(per_frame_faces)
    if total_frames == 0:
        return clusters

    for frame_idx, faces in enumerate(per_frame_faces):
        for f in faces:
            cx = float(f.get("cx", 0.5))
            cy = float(f.get("cy", 0.5))
            best_cluster = None
            best_dist = 0.11
            for cl in clusters:
                if frame_idx in cl["frames"]:
                    continue
                dist = math.hypot(cx - cl["mean_cx"], cy - cl["mean_cy"])
                if dist <= best_dist:
                    best_dist = dist
                    best_cluster = cl

            if best_cluster is None:
                clusters.append(
                    {
                        "frames": {frame_idx},
                        "samples": [f],
                        "mean_cx": cx,
                        "mean_cy": cy,
                    }
                )
            else:
                best_cluster["frames"].add(frame_idx)
                best_cluster["samples"].append(f)
                n_s = len(best_cluster["samples"])
                best_cluster["mean_cx"] = sum(float(s["cx"]) for s in best_cluster["samples"]) / n_s
                best_cluster["mean_cy"] = sum(float(s["cy"]) for s in best_cluster["samples"]) / n_s

    min_corner_frames = 1 if total_frames <= 1 else max(2, math.ceil(total_frames * 0.20))
    min_center_frames = 1 if total_frames <= 1 else max(2, math.ceil(total_frames * 0.40))
    valid: List[Dict[str, Any]] = []
    for cl in clusters:
        count = len(cl["frames"])
        samples = cl["samples"]
        cxs = [float(s["cx"]) for s in samples]
        cys = [float(s["cy"]) for s in samples]
        ws = [float(s.get("w", 0.14)) for s in samples]
        hs = [float(s.get("h", 0.20)) for s in samples]
        med_cx = float(np.median(cxs))
        med_cy = float(np.median(cys))
        med_w = float(np.median(ws))
        med_h = float(np.median(hs))
        std_cx = float(np.std(cxs))
        std_cy = float(np.std(cys))

        probe = {"cx": med_cx, "cy": med_cy, "w": med_w, "h": med_h}
        is_corner = _is_corner_or_edge_facecam(probe)
        min_req = min_corner_frames if is_corner else min_center_frames
        max_std = 0.07 if is_corner else 0.08
        if count < min_req or std_cx >= max_std or std_cy >= max_std:
            continue

        persistence = count / total_frames
        stability = 1.0 - min(1.0, (std_cx + std_cy) / 0.16)
        confidence = min(1.0, persistence * (0.7 + 0.3 * stability))
        valid.append(
            {
                "cx": med_cx,
                "cy": med_cy,
                "w": med_w,
                "h": med_h,
                "count": count,
                "persistence": persistence,
                "stability": stability,
                "confidence": confidence,
            }
        )

    valid.sort(key=lambda c: (c["confidence"], c["w"] * c["h"]), reverse=True)
    return valid


def _is_corner_or_edge_facecam(cluster: Dict[str, Any]) -> bool:
    """Return True if a stationary face cluster sits in a streamer webcam corner/edge."""
    cx = float(cluster["cx"])
    cy = float(cluster["cy"])
    w = float(cluster["w"])
    if w > 0.28:
        return False
    is_corner_x = cx <= 0.36 or cx >= 0.64
    is_corner_y = cy <= 0.36 or cy >= 0.60
    return (
        (is_corner_x and is_corner_y)
        or cx <= 0.28
        or cx >= 0.72
        or ((cy <= 0.26 or cy >= 0.68) and w <= 0.24)
    )


def _classify_facecam_samples(per_frame_faces: List[List[Dict[str, float]]]) -> Dict[str, Any]:
    """Classify sampled per-frame detections into facecam, dual_host, center_single, or none."""
    valid = _cluster_face_observations(per_frame_faces)
    if not valid:
        return {"layout": "none", "confidence": 0.0}

    # Check genuine side-by-side dual_host podcast layout first (comparable-size hosts in main vertical band)
    if len(valid) >= 2:
        for i in range(len(valid)):
            for j in range(i + 1, len(valid)):
                a, b = valid[i], valid[j]
                left, right = (a, b) if a["cx"] <= b["cx"] else (b, a)
                min_w = min(left["w"], right["w"])
                max_w = max(0.001, max(left["w"], right["w"]))
                size_ratio = min_w / max_w
                if (
                    abs(right["cx"] - left["cx"]) >= 0.28
                    and left["cx"] < 0.48
                    and right["cx"] > 0.52
                    and abs(left["cy"] - right["cy"]) < 0.20
                    and 0.18 <= left["cy"] <= 0.68
                    and 0.18 <= right["cy"] <= 0.68
                    and min_w >= 0.08
                    and size_ratio >= 0.55
                    and left["persistence"] >= 0.40
                    and right["persistence"] >= 0.40
                ):
                    return {
                        "layout": "dual_host",
                        "left": {
                            "cx": round(left["cx"], 4),
                            "cy": round(left["cy"], 4),
                            "w": round(left["w"], 4),
                            "h": round(left["h"], 4),
                        },
                        "right": {
                            "cx": round(right["cx"], 4),
                            "cy": round(right["cy"], 4),
                            "w": round(right["w"], 4),
                            "h": round(right["h"], 4),
                        },
                        "confidence": round((left["confidence"] + right["confidence"]) * 0.5, 4),
                    }

    corner_candidates = [c for c in valid if _is_corner_or_edge_facecam(c)]
    if corner_candidates:
        def _corner_rank(c: Dict[str, Any]) -> Tuple[float, float]:
            deep_edge = 1.0 if (c["cx"] <= 0.24 or c["cx"] >= 0.76 or c["cy"] <= 0.22 or c["cy"] >= 0.72) else 0.45
            size_ok = 1.0 if c["w"] <= 0.20 else 0.65
            score = (c["persistence"] * 0.50 + c["stability"] * 0.30 + deep_edge * 0.20) * size_ok
            return (score, c["confidence"])

        corner_candidates.sort(key=_corner_rank, reverse=True)
        cam = corner_candidates[0]
        vert = "bottom" if cam["cy"] >= 0.5 else "top"
        horiz = "right" if cam["cx"] >= 0.5 else "left"
        return {
            "layout": "facecam",
            "corner": f"{vert}-{horiz}",
            "face_cx": round(cam["cx"], 4),
            "face_cy": round(cam["cy"], 4),
            "face_w": round(cam["w"], 4),
            "face_h": round(cam["h"], 4),
            "confidence": round(cam["confidence"], 4),
        }

    primary = valid[0]
    return {
        "layout": "center_single",
        "face_cx": round(primary["cx"], 4),
        "face_cy": round(primary["cy"], 4),
        "face_w": round(primary["w"], 4),
        "face_h": round(primary["h"], 4),
        "confidence": round(primary["confidence"], 4),
    }


def _detect_frame_faces(
    frame_bgr: np.ndarray,
    *,
    landmarker: Any,
    haar: Any,
    timestamp_ms: int = 0,
    is_video: bool = True,
) -> List[Dict[str, float]]:
    """Run the active face detector (MediaPipe or Haar) on a single BGR frame."""
    if landmarker is not None:
        rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
        return _detect_faces_mediapipe(rgb, landmarker, timestamp_ms, is_video=is_video)
    if haar is not None:
        return _detect_faces_haar(frame_bgr, haar)
    return []


def _detect_frame_faces_multiscale(
    frame_bgr: np.ndarray,
    *,
    landmarker: Any,
    haar: Any,
) -> List[Dict[str, float]]:
    """Detect faces on full frame plus overlapping perimeter tiles so small corner facecams are never missed."""
    faces: List[Dict[str, float]] = list(
        _detect_frame_faces(frame_bgr, landmarker=landmarker, haar=haar, is_video=False)
    )
    if landmarker is None:
        return faces

    sh, sw = frame_bgr.shape[:2]
    if sw < 480 or sh < 270:
        return faces

    for x0_f, y0_f, x1_f, y1_f in _PERIPHERAL_FACECAM_TILES:
        px0 = max(0, int(round(x0_f * sw)))
        py0 = max(0, int(round(y0_f * sh)))
        px1 = min(sw, int(round(x1_f * sw)))
        py1 = min(sh, int(round(y1_f * sh)))
        tw = px1 - px0
        th = py1 - py0
        if tw < 96 or th < 96:
            continue
        tile = frame_bgr[py0:py1, px0:px1]
        tile_faces = _detect_frame_faces(tile, landmarker=landmarker, haar=None, is_video=False)
        if not tile_faces:
            continue
        rx0 = px0 / sw
        ry0 = py0 / sh
        rw = tw / sw
        rh = th / sh
        for tf in tile_faces:
            mapped_w = max(0.005, min(1.0, float(tf.get("w", 0.1)) * rw))
            mapped_h = max(0.005, min(1.0, float(tf.get("h", 0.1)) * rh))
            faces.append(
                {
                    "cx": float(max(0.0, min(1.0, rx0 + float(tf.get("cx", 0.5)) * rw))),
                    "cy": float(max(0.0, min(1.0, ry0 + float(tf.get("cy", 0.5)) * rh))),
                    "w": mapped_w,
                    "h": mapped_h,
                    "area": float(mapped_w * mapped_h),
                    "lip_open": float(tf.get("lip_open", 0.0)),
                    "speak_score": float(tf.get("speak_score", 0.0)),
                    "_from_tile": True,
                }
            )
    return _deduplicate_frame_faces(faces)


def detect_streamer_facecam(
    input_path: str | Path,
    *,
    bin_dir: Optional[str | Path] = None,
    sample_count: int = 18,
) -> Dict[str, Any]:
    """Sample frames across ``input_path`` with multi-scale perimeter scanning to locate facecam / dual-host."""
    cap = cv2.VideoCapture(str(input_path))
    if not cap.isOpened():
        return {"layout": "none", "confidence": 0.0}

    landmarker, haar, _ = _init_face_detector(
        bin_dir,
        running_mode_name="IMAGE",
        output_blendshapes=False,
        min_detection_confidence=0.16,
    )
    if landmarker is None and haar is None:
        cap.release()
        return {"layout": "none", "confidence": 0.0}

    per_frame_faces: List[List[Dict[str, float]]] = []
    target_samples = max(1, int(sample_count))
    try:
        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        if total_frames > 0:
            n_pick = min(target_samples, total_frames)
            if total_frames >= 20 and n_pick >= 3:
                start_f = int(round(total_frames * 0.05))
                end_f = max(start_f + 1, int(round(total_frames * 0.95)) - 1)
            else:
                start_f = 0
                end_f = max(0, total_frames - 1)
            span = max(0, end_f - start_f)
            indices = sorted(
                {start_f + int(round(i * span / max(1, n_pick - 1))) for i in range(n_pick)}
            )
            for idx in indices:
                cap.set(cv2.CAP_PROP_POS_FRAMES, float(idx))
                ok, frame = cap.read()
                if ok and frame is not None:
                    per_frame_faces.append(
                        _detect_frame_faces_multiscale(frame, landmarker=landmarker, haar=haar)
                    )
        else:
            while len(per_frame_faces) < target_samples:
                ok, frame = cap.read()
                if not ok or frame is None:
                    break
                per_frame_faces.append(
                    _detect_frame_faces_multiscale(frame, landmarker=landmarker, haar=haar)
                )
    finally:
        cap.release()
        if landmarker is not None:
            try:
                landmarker.close()
            except Exception:
                pass

    return _classify_facecam_samples(per_frame_faces)


def _analyze_speaker_track(
    input_path: Path,
    *,
    bin_dir: Optional[str | Path] = None,
    sample_every: int = 3,
    smoothing: float = 75.0,
    auto_split_2: bool = False,
    on_log: Optional[LogFn] = None,
    on_progress: Optional[ProgressFn] = None,
) -> Tuple[List[float], List[bool], Dict[str, Any]]:
    """Pass 1: Detect active speaker track, scene cuts, and optional sustained 2-shot spans."""
    cap = cv2.VideoCapture(str(input_path))
    if not cap.isOpened():
        raise RuntimeError(f"OpenCV could not open video: {input_path}")

    fps = float(cap.get(cv2.CAP_PROP_FPS) or 30.0)
    if fps <= 1.0 or fps > 120.0:
        fps = 30.0
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 1280)
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 720)
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)

    landmarker, haar, tracker_engine = _init_face_detector(
        bin_dir, running_mode_name="VIDEO", output_blendshapes=True, on_log=on_log
    )

    min_hold_frames = max(1, int(round(fps * 0.9)))
    no_face_drift_frames = max(1, int(round(fps * 1.5)))
    step = max(1, int(sample_every))

    sampled: List[Optional[float]] = []
    scene_cuts: List[bool] = []
    per_frame_faces: List[List[Dict[str, float]]] = []
    prev_small: Optional[np.ndarray] = None
    last_cx = 0.5
    has_locked_speaker = False
    hold_frames = 0
    no_face_frames = 0
    drift_started = False
    last_faces: List[Dict[str, float]] = []
    last_eval_frame = -1
    frame_idx = 0
    last_ts_ms = -1
    progress_step = max(1, total_frames // 20) if total_frames > 0 else 30

    try:
        while True:
            ok, frame = cap.read()
            if not ok:
                break

            small = cv2.cvtColor(cv2.resize(frame, (64, 36), interpolation=cv2.INTER_NEAREST), cv2.COLOR_BGR2GRAY)
            is_cut = False
            if prev_small is not None:
                diff = float(np.mean(cv2.absdiff(small, prev_small)))
                if diff > 34.0:
                    is_cut = True
            prev_small = small

            if is_cut:
                no_face_frames = 0
                hold_frames = 0
                drift_started = False
                has_locked_speaker = False
                last_faces = []

            if frame_idx % step == 0 or is_cut:
                faces: List[Dict[str, float]] = []
                if landmarker is not None:
                    ts_ms = max(last_ts_ms + 1, int(round((frame_idx / fps) * 1000.0)))
                    last_ts_ms = ts_ms
                    # Downscale >640px frames before BGR->RGB (~9x faster; normalized [0..1] coords unchanged)
                    fh, fw = frame.shape[:2]
                    if fw > 640:
                        det_h = max(2, int(round(fh * (640.0 / fw))))
                        det_frame = cv2.resize(frame, (640, det_h), interpolation=cv2.INTER_LINEAR)
                    else:
                        det_frame = frame
                    rgb = cv2.cvtColor(det_frame, cv2.COLOR_BGR2RGB)
                    faces = _detect_faces_mediapipe(rgb, landmarker, ts_ms, is_video=True)
                elif haar is not None:
                    faces = _detect_faces_haar(frame, haar)

                if faces:
                    elapsed = max(1, frame_idx - last_eval_frame) if last_eval_frame >= 0 else 1
                    chosen_cx, hold_frames = select_active_speaker(
                        faces,
                        current_cx=last_cx,
                        hold_frames=hold_frames + elapsed - 1,
                        min_hold_frames=min_hold_frames,
                        is_cut=(is_cut or not has_locked_speaker),
                    )
                    has_locked_speaker = True
                    last_eval_frame = frame_idx
                    last_cx = chosen_cx
                    no_face_frames = 0
                    drift_started = False
                    last_faces = faces
                    sampled.append(chosen_cx)
                else:
                    last_faces = []
                    no_face_frames += 1
                    if no_face_frames >= no_face_drift_frames:
                        has_locked_speaker = False
                        if not drift_started:
                            drift_started = True
                            sampled.append(last_cx)
                        else:
                            last_cx = last_cx + (0.5 - last_cx) * 0.2
                            if abs(0.5 - last_cx) < 0.01:
                                last_cx = 0.5
                            sampled.append(last_cx)
                    else:
                        sampled.append(None)
            else:
                sampled.append(None)
                if not last_faces:
                    no_face_frames += 1

            scene_cuts.append(is_cut)
            per_frame_faces.append(last_faces)

            if on_progress and total_frames > 0 and (frame_idx % progress_step == 0 or frame_idx + 1 == total_frames):
                pct = 15.0 + min(1.0, (frame_idx + 1) / total_frames) * 33.0
                on_progress(pct, "Tracking active speaker faces...")

            frame_idx += 1
    finally:
        cap.release()
        if landmarker is not None:
            try:
                landmarker.close()
            except Exception:
                pass

    if on_progress and frame_idx > 0:
        on_progress(48.0, "Smoothing speaker camera path...")

    alpha = smoothing_to_alpha(smoothing)
    interpolated = interpolate_sampled_centers(sampled, scene_cuts)
    smoothed = smooth_camera_positions(interpolated, scene_cuts, alpha=alpha, snap_threshold=0.35)

    dual_centers: List[Optional[Tuple[float, float]]] = [None] * len(smoothed)
    if auto_split_2 and per_frame_faces:
        raw_dual = detect_dual_speaker_frames(per_frame_faces, min_consecutive=8)
        dual_centers = _smooth_dual_tracks(raw_dual, alpha=alpha)

    meta: Dict[str, Any] = {
        "fps": fps,
        "width": width,
        "height": height,
        "frame_count": len(smoothed) or total_frames,
        "tracker_engine": tracker_engine,
        "dual_centers": dual_centers,
    }
    return smoothed, scene_cuts, meta


def _compose_reframed_frame(
    frame: np.ndarray,
    *,
    cx: float,
    dual_pair: Optional[Tuple[float, float]],
    target_w: int,
    target_h: int,
) -> np.ndarray:
    """Compose either a single full-height crop or a 2-speaker top/bottom split crop."""
    src_h, src_w = frame.shape[:2]
    if dual_pair is not None:
        left_cx, right_cx = dual_pair
        top_h = max(2, (target_h // 2) & ~1)
        bot_h = max(2, target_h - top_h)
        lx, ly, lcw, lch = compute_crop_box(src_w, src_h, target_w, top_h, left_cx)
        rx, ry, rcw, rch = compute_crop_box(src_w, src_h, target_w, bot_h, right_cx)
        interp_l = cv2.INTER_LINEAR if target_w > lcw or top_h > lch else cv2.INTER_AREA
        interp_r = cv2.INTER_LINEAR if target_w > rcw or bot_h > rch else cv2.INTER_AREA
        top_img = cv2.resize(frame[ly : ly + lch, lx : lx + lcw], (target_w, top_h), interpolation=interp_l)
        bot_img = cv2.resize(frame[ry : ry + rch, rx : rx + rcw], (target_w, bot_h), interpolation=interp_r)
        return np.vstack((top_img, bot_img))

    x, y, cw, ch = compute_crop_box(src_w, src_h, target_w, target_h, cx)
    cropped = frame[y : y + ch, x : x + cw]
    interp = cv2.INTER_LINEAR if target_w > cw or target_h > ch else cv2.INTER_AREA
    return cv2.resize(cropped, (target_w, target_h), interpolation=interp)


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
    dual_centers: Optional[List[Optional[Tuple[float, float]]]] = None,
    stall_timeout_sec: float = 300.0,
    on_progress: Optional[ProgressFn] = None,
) -> Tuple[bool, str]:
    """Stream cropped & resized BGR frames to FFmpeg stdin with stall watchdog and audio mux."""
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

    frame_bufsize = max(65_536, target_w * target_h * 3)
    proc = subprocess.Popen(
        cmd,
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        bufsize=frame_bufsize,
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

    timeout_sec = max(0.05, float(300.0 if stall_timeout_sec is None else stall_timeout_sec))
    poll_sec = min(1.0, max(0.02, timeout_sec / 4.0))
    frame_queue: queue.Queue[Optional[Any]] = queue.Queue(maxsize=8)
    activity_lock = threading.Lock()
    write_started_at: List[Optional[float]] = [None]
    last_progress_at: List[float] = [time.monotonic()]
    stalled = threading.Event()
    pipe_broken = threading.Event()
    stop_watchdog = threading.Event()
    writer_done = threading.Event()
    writer_error: List[BaseException] = []

    def _write_frames() -> None:
        try:
            assert proc.stdin is not None
            while not stalled.is_set() and not pipe_broken.is_set():
                try:
                    payload = frame_queue.get(timeout=0.05)
                except queue.Empty:
                    continue
                if payload is None:
                    break
                with activity_lock:
                    write_started_at[0] = time.monotonic()
                try:
                    proc.stdin.write(payload)
                except BrokenPipeError:
                    pipe_broken.set()
                    break
                except OSError:
                    if not stalled.is_set():
                        pipe_broken.set()
                    break
                finally:
                    with activity_lock:
                        write_started_at[0] = None
                        last_progress_at[0] = time.monotonic()
        except BaseException as exc:
            writer_error.append(exc)
        finally:
            writer_done.set()

    def _watchdog() -> None:
        while not stop_watchdog.wait(timeout=poll_sec):
            now = time.monotonic()
            with activity_lock:
                started = write_started_at[0]
                last_prog = last_progress_at[0]
            ref = started if started is not None else last_prog
            if (now - ref) >= timeout_sec:
                try:
                    proc.kill()
                except OSError:
                    pass
                stalled.set()
                break

    writer_thread = threading.Thread(target=_write_frames, daemon=True)
    watchdog_thread = threading.Thread(target=_watchdog, daemon=True)
    writer_thread.start()
    watchdog_thread.start()

    cap = cv2.VideoCapture(str(input_path))
    total_est = len(centers) or max(1, int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0))
    progress_step = max(1, total_est // 20)
    idx = 0
    write_failed = False

    try:
        while not stalled.is_set() and not pipe_broken.is_set():
            ok, frame = cap.read()
            if not ok:
                break
            with activity_lock:
                last_progress_at[0] = time.monotonic()

            cx = centers[idx] if idx < len(centers) else (centers[-1] if centers else 0.5)
            dual_pair = dual_centers[idx] if (dual_centers and idx < len(dual_centers)) else None
            composed = _compose_reframed_frame(
                frame, cx=cx, dual_pair=dual_pair, target_w=target_w, target_h=target_h
            )
            data = memoryview(np.ascontiguousarray(composed))

            while not stalled.is_set() and not pipe_broken.is_set():
                try:
                    frame_queue.put(data, timeout=poll_sec)
                    break
                except queue.Full:
                    continue

            if stalled.is_set() or pipe_broken.is_set():
                break

            if on_progress and (idx % progress_step == 0 or idx + 1 >= total_est):
                pct = 50.0 + min(1.0, (idx + 1) / max(1, total_est)) * 45.0
                on_progress(pct, f"Encoding reframed video ({encoder})...")

            idx += 1

        if not stalled.is_set() and not pipe_broken.is_set():
            while not stalled.is_set() and not pipe_broken.is_set():
                try:
                    frame_queue.put(None, timeout=poll_sec)
                    break
                except queue.Full:
                    continue
            while not writer_done.wait(timeout=poll_sec):
                if stalled.is_set() or pipe_broken.is_set():
                    break
    except Exception:
        write_failed = True
        pipe_broken.set()
        stop_watchdog.set()
        try:
            proc.kill()
        except OSError:
            pass
        raise
    finally:
        stop_watchdog.set()
        watchdog_thread.join(timeout=1.0)
        cap.release()
        writer_thread.join(timeout=0.05 if stalled.is_set() else 5.0)
        if proc.stdin and not writer_thread.is_alive():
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

    if writer_error and not stalled.is_set():
        raise writer_error[0]

    if stalled.is_set():
        try:
            proc.wait(timeout=2)
        except Exception:
            pass
        stderr_thread.join(timeout=1)
        return False, f"FFmpeg frame pipe stalled after {timeout_sec:.1f}s without progress."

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
    smoothing: float = 75.0,
    auto_split_2: bool = False,
    stall_timeout_sec: float = 300.0,
    on_log: Optional[LogFn] = None,
    on_progress: Optional[ProgressFn] = None,
) -> Dict[str, Any]:
    """Reframe a clip using 100% automatic FaceBlendshapes tracking with CPU fallback."""
    src = Path(input_path)
    dst = Path(output_path)
    dst.parent.mkdir(parents=True, exist_ok=True)

    ffmpeg = resolve_managed_binary("ffmpeg", bin_dir)
    if ffmpeg is None:
        raise RuntimeError("FFmpeg is not installed. Download it in Settings -> Dependencies.")

    target_w, target_h = ASPECT_DIMENSIONS.get(aspect_ratio, (1080, 1920))

    if on_progress:
        on_progress(15.0, "Tracking active speaker faces...")
    centers, _, meta = _analyze_speaker_track(
        src,
        bin_dir=bin_dir,
        smoothing=smoothing,
        auto_split_2=auto_split_2,
        on_log=on_log,
        on_progress=on_progress,
    )
    dual_centers: Optional[List[Optional[Tuple[float, float]]]] = meta.get("dual_centers") if auto_split_2 else None

    actual_encoder = encoder if (use_gpu and encoder != "libx264") else "libx264"
    attempts = [actual_encoder] if actual_encoder == "libx264" else [actual_encoder, "libx264"]
    ok = False
    err = ""
    for attempt_idx, enc in enumerate(attempts):
        actual_encoder = enc
        if on_progress:
            msg = (
                f"Encoding reframed video ({enc})..."
                if attempt_idx == 0
                else "Retrying portrait encode on CPU (libx264)..."
            )
            on_progress(50.0, msg)
        ok, err = _pipe_cropped_frames(
            src,
            dst,
            ffmpeg,
            centers,
            fps=meta["fps"],
            target_w=target_w,
            target_h=target_h,
            has_audio=has_audio,
            encoder=enc,
            quality=quality,
            use_gpu=(enc != "libx264"),
            dual_centers=dual_centers,
            stall_timeout_sec=stall_timeout_sec,
            on_progress=on_progress,
        )
        if ok:
            break
        if enc != "libx264" and on_log:
            on_log(
                f"GPU encoder '{enc}' failed during reframing ({err[:160]}); "
                "retrying automatically on CPU (libx264)..."
            )

    if not ok:
        raise RuntimeError(f"Active-speaker portrait render failed: {err[:300]}")

    return {
        "output_path": str(dst),
        "encoder_used": actual_encoder,
        "tracker_engine": meta["tracker_engine"],
        "width": target_w,
        "height": target_h,
        "dual_split_frames": sum(1 for item in (dual_centers or []) if item is not None),
    }
