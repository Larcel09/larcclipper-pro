"""TDD tests for v0.4.0 Face Tracking v2 in larcclipper_core/portrait.py."""

from __future__ import annotations

import inspect
import io
import time
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import numpy as np
import pytest

from larcclipper_core import portrait


def test_smoothing_to_alpha_maps_ui_range_inversely() -> None:
    assert portrait.smoothing_to_alpha(0.0) == pytest.approx(0.45)
    assert portrait.smoothing_to_alpha(100.0) == pytest.approx(0.04)
    assert portrait.smoothing_to_alpha(75.0) == pytest.approx(0.1425)
    assert portrait.smoothing_to_alpha(-20.0) == pytest.approx(0.45)
    assert portrait.smoothing_to_alpha(150.0) == pytest.approx(0.04)


def test_interpolate_sampled_centers_interpolates_smoothly_and_breaks_at_cuts() -> None:
    sampled = [0.2, None, None, 0.5, None, 0.8]
    cuts = [False, False, False, False, True, False]
    out = portrait.interpolate_sampled_centers(sampled, cuts)
    assert out == pytest.approx([0.2, 0.3, 0.4, 0.5, 0.8, 0.8])

    # Trailing None within same segment forward-fills; all-None segment centers at 0.5
    out2 = portrait.interpolate_sampled_centers([0.3, None, None, None], [False, False, True, False])
    assert out2 == pytest.approx([0.3, 0.3, 0.5, 0.5])


def test_speaker_hysteresis_blocks_brief_ping_pong_but_snaps_on_scene_cut() -> None:
    # Global v0.4.0 constraint: 100% automatic framing, zero manual speaker override
    assert "speaker_preset" not in inspect.signature(portrait.select_active_speaker).parameters
    assert "speaker_preset" not in inspect.signature(portrait.reframe_active_speaker).parameters

    faces = [
        {"cx": 0.25, "cy": 0.4, "w": 0.15, "h": 0.25, "area": 0.0375, "lip_open": 0.01, "speak_score": 0.02},
        {"cx": 0.75, "cy": 0.4, "w": 0.15, "h": 0.25, "area": 0.0375, "lip_open": 0.12, "speak_score": 0.65},
    ]

    # Brief speaking by B while hold_frames < min_hold_frames stays locked on A
    cx, hold = portrait.select_active_speaker(
        faces, current_cx=0.25, hold_frames=5, min_hold_frames=27, is_cut=False
    )
    assert cx == pytest.approx(0.25)
    assert hold == 6

    # Once hold_frames >= min_hold_frames, switch cleanly to B and reset hold_frames to 0
    cx2, hold2 = portrait.select_active_speaker(
        faces, current_cx=0.25, hold_frames=27, min_hold_frames=27, is_cut=False
    )
    assert cx2 == pytest.approx(0.75)
    assert hold2 == 0

    # On a scene cut, snap immediately regardless of hold_frames
    cx3, hold3 = portrait.select_active_speaker(
        faces, current_cx=0.25, hold_frames=1, min_hold_frames=27, is_cut=True
    )
    assert cx3 == pytest.approx(0.75)
    assert hold3 == 0


def test_detect_dual_speaker_frames_ignores_brief_phantom_faces_and_activates_on_sustained_2shot() -> None:
    face_a = {"cx": 0.24, "cy": 0.40, "w": 0.14, "h": 0.24, "area": 0.034}
    face_b = {"cx": 0.76, "cy": 0.42, "w": 0.14, "h": 0.24, "area": 0.034}
    phantom_small = {"cx": 0.80, "cy": 0.30, "w": 0.04, "h": 0.05, "area": 0.002}
    close_face = {"cx": 0.35, "cy": 0.40, "w": 0.14, "h": 0.24, "area": 0.034}

    # 1-frame phantom prominent second face surrounded by single-face frames -> ignored
    frames_phantom = [[face_a]] * 4 + [[face_a, face_b]] + [[face_a]] * 4
    res_phantom = portrait.detect_dual_speaker_frames(frames_phantom, min_consecutive=8)
    assert all(item is None for item in res_phantom)

    # Small background face (< 0.015) or horizontally too close (< 0.28) -> ignored
    assert all(x is None for x in portrait.detect_dual_speaker_frames([[face_a, phantom_small]] * 12, min_consecutive=8))
    assert all(x is None for x in portrait.detect_dual_speaker_frames([[face_a, close_face]] * 12, min_consecutive=8))

    # 10 consecutive prominent well-separated frames -> activates on that 10-frame span
    frames_sustained = [[face_a]] * 2 + [[face_a, face_b]] * 10 + [[face_a]] * 2
    res_sustained = portrait.detect_dual_speaker_frames(frames_sustained, min_consecutive=8)
    assert res_sustained[0] is None and res_sustained[1] is None
    assert res_sustained[-1] is None and res_sustained[-2] is None
    for idx in range(2, 12):
        assert res_sustained[idx] == pytest.approx((0.24, 0.76))


def test_detect_streamer_facecam_identifies_corner_facecam_and_dual_host_layouts(tmp_path: Path) -> None:
    rng = np.random.default_rng(42)

    # 1. Persistent bottom-right streamer facecam + randomly moving GTA NPC faces -> locks facecam!
    facecam_samples = []
    for i in range(14):
        cam = {
            "cx": 0.78 + float(rng.uniform(-0.008, 0.008)),
            "cy": 0.74 + float(rng.uniform(-0.008, 0.008)),
            "w": 0.14,
            "h": 0.22,
            "area": 0.0308,
        }
        npc = {
            "cx": float(rng.uniform(0.25, 0.65)),
            "cy": float(rng.uniform(0.25, 0.65)),
            "w": 0.10,
            "h": 0.16,
            "area": 0.016,
        }
        facecam_samples.append([npc, cam] if i % 2 == 0 else [cam])

    res_cam = portrait._classify_facecam_samples(facecam_samples)
    assert res_cam["layout"] == "facecam"
    assert res_cam["corner"] == "bottom-right"
    assert res_cam["face_cx"] == pytest.approx(0.78, abs=0.02)
    assert res_cam["face_cy"] == pytest.approx(0.74, abs=0.02)
    assert res_cam["face_w"] == pytest.approx(0.14, abs=0.02)
    assert res_cam["face_h"] == pytest.approx(0.22, abs=0.02)
    assert res_cam["confidence"] >= 0.85

    # Check top-left corner detection as well
    tl_samples = [[{"cx": 0.16, "cy": 0.20, "w": 0.12, "h": 0.18, "area": 0.0216}] for _ in range(14)]
    assert portrait._classify_facecam_samples(tl_samples)["corner"] == "top-left"

    # 2. Two stationary podcast hosts -> layout="dual_host"
    dual_samples = [
        [
            {"cx": 0.24, "cy": 0.40, "w": 0.16, "h": 0.26, "area": 0.0416},
            {"cx": 0.76, "cy": 0.42, "w": 0.16, "h": 0.26, "area": 0.0416},
        ]
        for _ in range(14)
    ]
    res_dual = portrait._classify_facecam_samples(dual_samples)
    assert res_dual["layout"] == "dual_host"
    assert res_dual["left"]["cx"] == pytest.approx(0.24, abs=0.02)
    assert res_dual["right"]["cx"] == pytest.approx(0.76, abs=0.02)

    # 3. Single centered presenter -> layout="center_single"
    center_samples = [[{"cx": 0.50, "cy": 0.36, "w": 0.18, "h": 0.28, "area": 0.0504}] for _ in range(14)]
    assert portrait._classify_facecam_samples(center_samples)["layout"] == "center_single"

    # 4. Empty -> layout="none"
    assert portrait._classify_facecam_samples([[] for _ in range(14)])["layout"] == "none"

    # 5. End-to-end detect_streamer_facecam sampling from a VideoCapture
    frame = np.zeros((180, 320, 3), dtype=np.uint8)

    class FakeCap:
        def __init__(self) -> None:
            self.pos = 0

        def isOpened(self) -> bool:
            return True

        def get(self, prop: int) -> float:
            if prop == portrait.cv2.CAP_PROP_FRAME_COUNT:
                return 140.0
            return 30.0

        def set(self, prop: int, val: float) -> bool:
            self.pos = int(val)
            return True

        def read(self):
            return True, frame

        def release(self) -> None:
            pass

    fake_cascade = mock.MagicMock()
    # Return persistent bottom-right face + moving NPC via Haar fallback
    call_idx = {"n": 0}

    def fake_detect(_gray, **_kw):
        idx = call_idx["n"]
        call_idx["n"] += 1
        # (x, y, w, h) in 320x180 -> cx=0.78 -> x=227, w=45; cy=0.74 -> y=113, h=40
        npc_x = (idx * 37) % 180
        return np.array([[227, 113, 45, 40], [npc_x, 40, 36, 36]])

    fake_cascade.detectMultiScale.side_effect = fake_detect
    with mock.patch.object(portrait, "resolve_face_landmarker_model", return_value=None), \
         mock.patch.object(portrait.cv2, "VideoCapture", return_value=FakeCap()), \
         mock.patch.object(portrait.cv2, "CascadeClassifier", return_value=fake_cascade), \
         mock.patch("pathlib.Path.is_file", return_value=True):
        layout = portrait.detect_streamer_facecam(tmp_path / "stream.mp4", sample_count=14)

    assert layout["layout"] == "facecam"
    assert layout["corner"] == "bottom-right"


def test_pipe_cropped_frames_stall_watchdog_kills_hung_ffmpeg(tmp_path: Path) -> None:
    class HungStdin:
        def write(self, _data: bytes) -> int:
            time.sleep(1.5)
            return len(_data)

        def close(self) -> None:
            pass

    class FakeProc:
        def __init__(self) -> None:
            self.stdin = HungStdin()
            self.stdout = None
            self.stderr = io.BytesIO(b"")
            self.returncode = -9
            self.killed = False

        def kill(self) -> None:
            self.killed = True

        def wait(self, timeout=None) -> int:
            return self.returncode

    fake_proc = FakeProc()
    frame = np.zeros((120, 160, 3), dtype=np.uint8)
    cap_state = {"n": 0}

    class TwoFrameCap:
        def get(self, _prop):
            return 2.0

        def read(self):
            if cap_state["n"] < 2:
                cap_state["n"] += 1
                return True, frame
            return False, None

        def release(self) -> None:
            pass

    out_path = tmp_path / "hung.mp4"
    t0 = time.monotonic()
    with mock.patch.object(portrait.subprocess, "Popen", return_value=fake_proc), \
         mock.patch.object(portrait.cv2, "VideoCapture", return_value=TwoFrameCap()):
        ok, msg = portrait._pipe_cropped_frames(
            tmp_path / "in.mp4",
            out_path,
            Path("ffmpeg.exe"),
            [0.5, 0.5],
            fps=30.0,
            target_w=64,
            target_h=112,
            has_audio=False,
            encoder="libx264",
            quality="fast",
            use_gpu=False,
            stall_timeout_sec=0.2,
        )
    elapsed = time.monotonic() - t0

    assert ok is False
    assert fake_proc.killed is True
    assert "stalled" in msg.lower()
    assert elapsed < 1.2


def test_pipe_cropped_frames_auto_split_2_composes_top_bottom_and_emits_progress(tmp_path: Path) -> None:
    # Frame has left half pure blue (BGR: 255,0,0) and right half pure red (BGR: 0,0,255)
    frame = np.zeros((120, 320, 3), dtype=np.uint8)
    frame[:, :160] = (255, 0, 0)
    frame[:, 160:] = (0, 0, 255)

    written_frames: list[bytes] = []

    class CaptureStdin:
        def write(self, data: bytes) -> int:
            written_frames.append(data)
            return len(data)

        def close(self) -> None:
            pass

    class FakeProc:
        def __init__(self) -> None:
            self.stdin = CaptureStdin()
            self.stdout = None
            self.stderr = io.BytesIO(b"")
            self.returncode = 0

        def kill(self) -> None:
            pass

        def wait(self, timeout=None) -> int:
            return 0

    cap_state = {"n": 0}

    class TwoFrameCap:
        def get(self, _prop):
            return 2.0

        def read(self):
            if cap_state["n"] < 2:
                cap_state["n"] += 1
                return True, frame
            return False, None

        def release(self) -> None:
            pass

    out_path = tmp_path / "split2.mp4"
    out_path.write_bytes(b"\x00" * 2048)
    progress_events: list[float] = []

    with mock.patch.object(portrait.subprocess, "Popen", return_value=FakeProc()), \
         mock.patch.object(portrait.cv2, "VideoCapture", return_value=TwoFrameCap()):
        ok, _ = portrait._pipe_cropped_frames(
            tmp_path / "in.mp4",
            out_path,
            Path("ffmpeg.exe"),
            [0.25, 0.25],
            fps=30.0,
            target_w=64,
            target_h=112,
            has_audio=False,
            encoder="libx264",
            quality="fast",
            use_gpu=False,
            dual_centers=[(0.2, 0.8), None],
            on_progress=lambda pct, _msg: progress_events.append(pct),
        )

    assert ok is True
    assert len(written_frames) == 2
    assert any(50.0 <= p <= 95.0 for p in progress_events)

    # Frame 0: dual split -> top half centered on left (blue), bottom half centered on right (red)
    img0 = np.frombuffer(written_frames[0], dtype=np.uint8).reshape((112, 64, 3))
    top_mean = img0[:56].mean(axis=(0, 1))
    bot_mean = img0[56:].mean(axis=(0, 1))
    assert top_mean[0] > 200 and top_mean[2] < 30
    assert bot_mean[2] > 200 and bot_mean[0] < 30

    # Frame 1: single crop centered on 0.25 -> full frame predominantly blue
    img1 = np.frombuffer(written_frames[1], dtype=np.uint8).reshape((112, 64, 3))
    assert img1.mean(axis=(0, 1))[0] > 180


def test_mediapipe_uses_blendshapes_and_model_asset_buffer(tmp_path: Path) -> None:
    assert len(portrait.LIP_INDICES) == 24

    model_path = tmp_path / "пользователь" / "face_landmarker.task"
    model_path.parent.mkdir(parents=True)
    model_bytes = b"M" * (2 * 1024 * 1024)
    model_path.write_bytes(model_bytes)

    captured_base_opts: dict = {}
    captured_landmarker_opts: dict = {}

    class FakeCap:
        def isOpened(self) -> bool:
            return True

        def get(self, _prop) -> float:
            return 30.0

        def read(self):
            return False, None

        def release(self) -> None:
            pass

    fake_vision = mock.MagicMock()
    fake_vision.FaceLandmarkerOptions.side_effect = (
        lambda **kw: (captured_landmarker_opts.update(kw), mock.MagicMock())[1]
    )
    fake_vision.FaceLandmarker.create_from_options.return_value = mock.MagicMock()
    fake_mp_python = mock.MagicMock(vision=fake_vision)
    fake_mp_python.BaseOptions.side_effect = lambda **kw: (captured_base_opts.update(kw), mock.MagicMock())[1]

    with mock.patch.object(portrait, "resolve_face_landmarker_model", return_value=model_path), \
         mock.patch.object(portrait.cv2, "VideoCapture", return_value=FakeCap()), \
         mock.patch.dict(
             "sys.modules",
             {
                 "mediapipe": mock.MagicMock(),
                 "mediapipe.tasks": mock.MagicMock(python=fake_mp_python),
                 "mediapipe.tasks.python": fake_mp_python,
                 "mediapipe.tasks.python.vision": fake_vision,
             },
         ):
        portrait._analyze_speaker_track(tmp_path / "in.mp4", bin_dir=tmp_path)

    assert captured_base_opts.get("model_asset_buffer") == model_bytes
    assert captured_landmarker_opts.get("output_face_blendshapes") is True

    # Verify _detect_faces_mediapipe blendshape formula + 24-landmark LIP_INDICES fallback
    lms = [SimpleNamespace(x=0.5, y=0.5) for _ in range(468)]
    lms[0] = SimpleNamespace(x=0.5, y=0.45)
    lms[13] = SimpleNamespace(x=0.5, y=0.48)
    lms[14] = SimpleNamespace(x=0.5, y=0.52)
    lms[17] = SimpleNamespace(x=0.5, y=0.55)
    lms[10] = SimpleNamespace(x=0.4, y=0.30)
    lms[152] = SimpleNamespace(x=0.6, y=0.70)

    blendshapes = [
        SimpleNamespace(category_name="jawOpen", score=0.5),
        SimpleNamespace(category_name="mouthFunnel", score=0.25),
        SimpleNamespace(category_name="mouthPucker", score=0.1),
    ]
    expected_bs_score = 0.5 * 1.4 + 0.25 * 0.6 + 0.1 * 0.4

    fake_mp = mock.MagicMock()
    landmarker_with_bs = mock.MagicMock()
    landmarker_with_bs.detect_for_video.return_value = SimpleNamespace(
        face_landmarks=[lms],
        face_blendshapes=[blendshapes],
    )
    with mock.patch.dict("sys.modules", {"mediapipe": fake_mp}):
        faces_bs = portrait._detect_faces_mediapipe(np.zeros((64, 64, 3), dtype=np.uint8), landmarker_with_bs, 0)
    assert len(faces_bs) == 1
    face = faces_bs[0]
    for key in ("cx", "cy", "w", "h", "area", "lip_open", "speak_score"):
        assert key in face
    assert face["speak_score"] == pytest.approx(expected_bs_score)

    landmarker_no_bs = mock.MagicMock()
    landmarker_no_bs.detect_for_video.return_value = SimpleNamespace(
        face_landmarks=[lms],
        face_blendshapes=[],
    )
    with mock.patch.dict("sys.modules", {"mediapipe": fake_mp}):
        faces_fb = portrait._detect_faces_mediapipe(np.zeros((64, 64, 3), dtype=np.uint8), landmarker_no_bs, 33)
    assert len(faces_fb) == 1
    # Fallback uses 24-landmark LIP_INDICES vertical span (0.55 - 0.45 = 0.10) / face_h (0.40) = 0.25
    assert faces_fb[0]["speak_score"] == pytest.approx(0.25)


def test_smooth_snaps_on_spatial_jump_and_no_face_drifts_to_center(tmp_path: Path) -> None:
    # Spatial snap_threshold=0.35 snaps without a scene cut
    out = portrait.smooth_camera_positions([0.2, 0.22, 0.85], [False, False, False], alpha=0.14, snap_threshold=0.35)
    assert out[2] == pytest.approx(0.85)

    # No-face drift: face seen at cx=0.15 for first 15 frames, then absent for 90 frames (3s @ 30fps) -> drifts back toward 0.5
    frame = np.zeros((120, 160, 3), dtype=np.uint8)
    state = {"idx": 0}

    class DriftCap:
        def isOpened(self) -> bool:
            return True

        def get(self, prop: int) -> float:
            if prop == portrait.cv2.CAP_PROP_FRAME_COUNT:
                return 105.0
            if prop == portrait.cv2.CAP_PROP_FPS:
                return 30.0
            if prop == portrait.cv2.CAP_PROP_FRAME_WIDTH:
                return 160.0
            if prop == portrait.cv2.CAP_PROP_FRAME_HEIGHT:
                return 120.0
            return 0.0

        def read(self):
            if state["idx"] < 105:
                state["idx"] += 1
                return True, frame
            return False, None

        def release(self) -> None:
            pass

    def fake_haar(_frame, _cascade):
        # Note: frame index in state["idx"] is already incremented by 1 before detection
        if state["idx"] <= 15:
            return [{"cx": 0.15, "cy": 0.45, "w": 0.15, "h": 0.25, "area": 0.0375, "lip_open": 0.0, "speak_score": 0.0}]
        return []

    progress: list[float] = []
    with mock.patch.object(portrait, "resolve_face_landmarker_model", return_value=None), \
         mock.patch.object(portrait.cv2, "VideoCapture", return_value=DriftCap()), \
         mock.patch.object(portrait.cv2, "CascadeClassifier", return_value=mock.MagicMock()), \
         mock.patch.object(portrait, "_detect_faces_haar", side_effect=fake_haar), \
         mock.patch("pathlib.Path.is_file", return_value=True):
        centers, _cuts, _meta = portrait._analyze_speaker_track(
            tmp_path / "drift.mp4",
            on_progress=lambda pct, _msg: progress.append(pct),
        )

    assert len(centers) == 105
    assert centers[0] == pytest.approx(0.15, abs=0.05)
    # No drift before 1.5s (face disappears after frame 14 -> 45 frames is frame 59; frame 55 is < 1.5s)
    assert centers[40] < 0.20
    assert centers[55] < 0.20
    # Drifted substantially toward 0.5 by end of 3s absence
    assert centers[-1] > 0.38
    assert any(15.0 <= p <= 48.0 for p in progress)


def test_scene_cut_with_empty_cut_frame_snaps_to_new_speaker_without_lag(tmp_path: Path) -> None:
    """When a scene cut frame has no detected face, the first face in the new shot must snap immediately."""
    frame_a = np.full((120, 160, 3), 20, dtype=np.uint8)
    frame_b = np.full((120, 160, 3), 230, dtype=np.uint8)
    state = {"idx": 0}

    class CutCap:
        def isOpened(self) -> bool:
            return True

        def get(self, prop: int) -> float:
            if prop == portrait.cv2.CAP_PROP_FRAME_COUNT:
                return 45.0
            if prop == portrait.cv2.CAP_PROP_FPS:
                return 30.0
            if prop == portrait.cv2.CAP_PROP_FRAME_WIDTH:
                return 160.0
            if prop == portrait.cv2.CAP_PROP_FRAME_HEIGHT:
                return 120.0
            return 0.0

        def read(self):
            i = state["idx"]
            if i < 45:
                state["idx"] += 1
                return True, (frame_a if i < 30 else frame_b)
            return False, None

        def release(self) -> None:
            pass

    def fake_haar(_frame, _cascade):
        # state["idx"] is already incremented (+1), so frame_idx = state["idx"] - 1
        fidx = state["idx"] - 1
        if fidx < 30:
            return [{"cx": 0.20, "cy": 0.45, "w": 0.15, "h": 0.25, "area": 0.0375, "lip_open": 0.0, "speak_score": 0.0}]
        if fidx == 30:
            # Exact scene-cut frame yields no detected face
            return []
        return [{"cx": 0.80, "cy": 0.45, "w": 0.15, "h": 0.25, "area": 0.0375, "lip_open": 0.0, "speak_score": 0.0}]

    with mock.patch.object(portrait, "resolve_face_landmarker_model", return_value=None), \
         mock.patch.object(portrait.cv2, "VideoCapture", return_value=CutCap()), \
         mock.patch.object(portrait.cv2, "CascadeClassifier", return_value=mock.MagicMock()), \
         mock.patch.object(portrait, "_detect_faces_haar", side_effect=fake_haar), \
         mock.patch("pathlib.Path.is_file", return_value=True):
        centers, cuts, _meta = portrait._analyze_speaker_track(tmp_path / "cut_empty.mp4")

    assert cuts[30] is True
    assert centers[29] == pytest.approx(0.20, abs=0.05)
    # Must snap immediately to new speaker 0.80 at cut / next detected frame (zero 0.9s hysteresis lag)
    assert centers[30] == pytest.approx(0.80, abs=0.05)
    assert centers[33] == pytest.approx(0.80, abs=0.05)


def test_reframe_active_speaker_forwards_v2_options_and_falls_back_to_cpu(tmp_path: Path) -> None:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / portrait.resolve_managed_binary.__globals__["exe_name"]("ffmpeg")).write_bytes(b"fake")
    src = tmp_path / "clip.mp4"
    src.write_bytes(b"\x00" * 1024)
    dst = tmp_path / "out.mp4"

    pipe_calls: list[dict] = []
    progress_events: list[float] = []
    logs: list[str] = []

    def fake_analyze(_src, **kw):
        assert kw["smoothing"] == 60.0
        assert kw["auto_split_2"] is True
        if kw["on_progress"]:
            kw["on_progress"](30.0, "Tracking...")
        return (
            [0.3] * 10,
            [False] * 10,
            {
                "fps": 30.0,
                "width": 1920,
                "height": 1080,
                "frame_count": 10,
                "tracker_engine": "mediapipe_face_landmarker",
                "dual_centers": [(0.25, 0.75)] * 10,
            },
        )

    def fake_pipe(_src, output_path, _ff, _centers, **kw):
        pipe_calls.append(dict(kw))
        if kw["encoder"] != "libx264":
            return False, "NVENC unsupported"
        output_path.write_bytes(b"\x00" * 2048)
        if kw["on_progress"]:
            kw["on_progress"](95.0, "Done")
        return True, ""

    with mock.patch.object(portrait, "_analyze_speaker_track", side_effect=fake_analyze), \
         mock.patch.object(portrait, "_pipe_cropped_frames", side_effect=fake_pipe):
        res = portrait.reframe_active_speaker(
            src,
            dst,
            bin_dir=bin_dir,
            encoder="h264_nvenc",
            use_gpu=True,
            smoothing=60.0,
            auto_split_2=True,
            stall_timeout_sec=120.0,
            on_log=logs.append,
            on_progress=lambda pct, _msg: progress_events.append(pct),
        )

    assert len(pipe_calls) == 2
    assert pipe_calls[0]["encoder"] == "h264_nvenc"
    assert pipe_calls[1]["encoder"] == "libx264"
    assert pipe_calls[1]["stall_timeout_sec"] == 120.0
    assert pipe_calls[1]["dual_centers"] == [(0.25, 0.75)] * 10
    assert res["encoder_used"] == "libx264"
    assert res["dual_split_frames"] == 10
    assert any("retrying automatically on CPU" in m for m in logs)
    assert min(progress_events) >= 15.0 and max(progress_events) <= 95.0


def test_detect_streamer_facecam_multiscale_tiles_find_small_corner_facecam_over_center_3d_npc(
    tmp_path: Path,
) -> None:
    """Multi-scale perimeter tiles must detect small corner webcams missed by full-frame MediaPipe."""
    frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
    # Mark bottom-left corner region distinctly so fake landmarker only detects face inside BL tile
    frame[860:1080, 0:260] = 200

    class TileOnlyCap:
        def isOpened(self) -> bool:
            return True

        def get(self, prop: int) -> float:
            if prop == portrait.cv2.CAP_PROP_FRAME_COUNT:
                return 180.0
            return 30.0

        def set(self, _prop: int, _val: float) -> bool:
            return True

        def read(self):
            return True, frame

        def release(self) -> None:
            pass

    def fake_mp_detect(frame_rgb, _lm, _ts=0, *, is_video=False):
        h, w = frame_rgb.shape[:2]
        # Full 1920x1080 frame misses tiny corner facecam and only sees a big 3D GTA NPC in center!
        if w >= 1800 and h >= 1000:
            return [{"cx": 0.52, "cy": 0.40, "w": 0.12, "h": 0.26, "area": 0.0312, "lip_open": 0.02, "speak_score": 0.05}]
        # Zoomed perimeter tile containing the bright bottom-left webcam pixels sees the streamer!
        if float(frame_rgb.mean()) > 10.0 and h <= 650 and w <= 900:
            return [{"cx": 0.18, "cy": 0.74, "w": 0.11, "h": 0.19, "area": 0.0209, "lip_open": 0.03, "speak_score": 0.10}]
        return []

    fake_lm = mock.MagicMock()
    with mock.patch.object(
        portrait, "_init_face_detector", return_value=(fake_lm, None, "mediapipe_face_landmarker")
    ), mock.patch.object(portrait.cv2, "VideoCapture", return_value=TileOnlyCap()), mock.patch.object(
        portrait, "_detect_faces_mediapipe", side_effect=fake_mp_detect
    ):
        layout = portrait.detect_streamer_facecam(tmp_path / "gta_stream.mp4")

    assert layout["layout"] == "facecam"
    assert layout["corner"] == "bottom-left"
    assert layout["face_cx"] < 0.20
    assert layout["face_cy"] > 0.75


def test_classify_facecam_never_mistakes_small_corner_cam_plus_npc_for_dual_host() -> None:
    # Small corner webcam on bottom-left + large GTA character on right -> MUST be facecam, NOT dual_host
    mixed_samples = [
        [
            {"cx": 0.08, "cy": 0.82, "w": 0.05, "h": 0.10, "area": 0.005},
            {"cx": 0.64, "cy": 0.46, "w": 0.15, "h": 0.28, "area": 0.042},
        ]
        for _ in range(16)
    ]
    res = portrait._classify_facecam_samples(mixed_samples)
    assert res["layout"] == "facecam"
    assert res["corner"] == "bottom-left"

    # Intermittent streamer (visible in 25% of frames while looking away/laughing) still locks facecam
    intermittent = [
        [{"cx": 0.90, "cy": 0.74, "w": 0.07, "h": 0.14, "area": 0.0098}] if i % 4 == 0 else []
        for i in range(16)
    ]
    res_inter = portrait._classify_facecam_samples(intermittent)
    assert res_inter["layout"] == "facecam"
    assert res_inter["corner"] == "bottom-right"


def test_haar_fallback_guards_empty_cascade_without_crashing() -> None:
    empty_cascade = portrait.cv2.CascadeClassifier()
    assert empty_cascade.empty()
    frame = np.zeros((180, 320, 3), dtype=np.uint8)
    assert portrait._detect_faces_haar(frame, empty_cascade) == []
