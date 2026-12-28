"""Unit tests for Task 3: portrait smoothing, hooks, ASS captions, watermarks, padding & fallback."""

from __future__ import annotations

from pathlib import Path
from unittest import mock

import pytest
from PIL import Image

from larcclipper_core import (
    caption_generator,
    clip_processor,
    hook_generator,
    portrait,
    session,
    video_processor,
    watermark,
)


def test_camera_smoothing_snaps_on_scene_cuts_and_respects_deadzone() -> None:
    raw = [0.5, 0.51, 0.51, 0.2, 0.2]
    cuts = [False, False, False, True, False]
    out = portrait.smooth_camera_positions(raw, cuts, alpha=0.2, deadzone=0.02)
    assert out[0] == pytest.approx(0.5)
    assert out[1] == pytest.approx(0.5)  # inside deadzone -> stays locked
    assert out[3] == pytest.approx(0.2)  # snapped cleanly on scene cut


def test_compute_crop_box_preserves_9_16_even_dimensions() -> None:
    x, y, cw, ch = portrait.compute_crop_box(1920, 1080, 1080, 1920, center_x_norm=0.5)
    assert ch == 1080
    assert cw % 2 == 0 and ch % 2 == 0
    assert abs((cw / ch) - (9 / 16)) < 0.01
    assert 0 <= x <= 1920 - cw
    assert y == 0


def test_hook_overlay_generates_valid_rgba_png(tmp_path: Path) -> None:
    out = hook_generator.generate_hook_overlay(
        "He said 'I lost everything' and then built it back!",
        tmp_path / "hook.png",
        canvas_width=1080,
        style="viral_box",
        tight_crop=False,
    )
    assert out is not None and out.is_file()
    img = Image.open(out)
    assert img.mode == "RGBA"
    assert img.width == 1080
    assert img.height > 60
    assert hook_generator.generate_hook_overlay("Test", tmp_path / "none.png", style="none") is None


def test_ass_caption_generation_and_windows_path_escaping(tmp_path: Path) -> None:
    words = [
        {"word": "Halo", "start": 0.1, "end": 0.4},
        {"word": "semua", "start": 0.45, "end": 0.8},
        {"word": "viral!", "start": 0.85, "end": 1.3},
    ]
    ass_path = caption_generator.generate_ass_captions(
        words,
        tmp_path / "captions.ass",
        style_name="hormozi",
        position="bottom",
    )
    content = ass_path.read_text(encoding="utf-8")
    assert "[Script Info]" in content
    assert "PlayResX: 1080" in content
    assert "HALO" in content
    assert "Dialogue:" in content

    escaped = caption_generator.escape_ffmpeg_filter_path(ass_path)
    assert r"\:" in escaped or escaped.startswith("/")


def test_credit_and_logo_watermark_pngs(tmp_path: Path) -> None:
    credit = watermark.generate_credit_watermark("Source: @LarcelPodcast", tmp_path / "credit.png")
    assert credit is not None and credit.is_file()

    src_logo = tmp_path / "raw_logo.png"
    Image.new("RGBA", (400, 200), (99, 102, 241, 255)).save(src_logo)
    prepped = watermark.prepare_logo_watermark(src_logo, tmp_path / "logo_out.png", canvas_width=1080, scale_percent=15)
    assert prepped is not None and prepped.is_file()
    img = Image.open(prepped)
    assert img.width == 162


def test_clip_padding_clamps_to_video_bounds() -> None:
    s, e = clip_processor.compute_padded_window(0.5, 59.5, padding_before=2.0, padding_after=3.0, video_duration=60.0)
    assert s == 0.0
    assert e == 60.0


def test_ffmpeg_gpu_automatically_falls_back_to_cpu(tmp_path: Path) -> None:
    out_file = tmp_path / "out.mp4"
    calls = []

    def fake_run(cmd, timeout=None):
        calls.append(cmd)
        proc = mock.MagicMock()
        if "h264_nvenc" in cmd:
            proc.returncode = 1
            proc.stderr = "NVENC init failed"
            proc.stdout = ""
        else:
            out_file.write_bytes(b"\x00" * 2048)
            proc.returncode = 0
            proc.stderr = ""
            proc.stdout = ""
        return proc

    logs: list[str] = []
    with mock.patch.object(video_processor, "run_hidden", side_effect=fake_run):
        enc = video_processor.run_ffmpeg_with_fallback(
            Path("ffmpeg.exe"),
            ["-i", "in.mp4"],
            out_file,
            has_audio=True,
            encoder="h264_nvenc",
            use_gpu=True,
            on_log=logs.append,
        )
    assert enc == "libx264"
    assert len(calls) == 2
    assert any("falling back to CPU" in m for m in logs)


def test_session_and_clips_persistence_round_trip(tmp_path: Path) -> None:
    sdir = session.create_session_dir("abc123", "Test Video", sessions_root=tmp_path)
    session.save_session_data(
        sdir,
        {"video_id": "abc123", "title": "Test Video", "highlights": [{"id": "hl_1"}]},
    )
    cdir = sdir / "clips" / "clip_01_test"
    cdir.mkdir(parents=True)
    (cdir / "master.mp4").write_bytes(b"\x00" * 4096)
    (cdir / "data.json").write_text('{"id":"c1","title":"Clip 1","created_at":100}', encoding="utf-8")

    sessions_list = session.list_sessions(tmp_path)
    assert len(sessions_list) == 1
    assert sessions_list[0]["clip_count"] == 1

    clips = session.list_all_clips(tmp_path)
    assert len(clips) == 1
    assert clips[0]["title"] == "Clip 1"
    assert session.delete_clip(cdir, sessions_root=tmp_path) is True
    assert session.list_all_clips(tmp_path) == []


def test_zero_ytclip_org_references_anywhere_in_python_core() -> None:
    """Enforce zero ytclip.org / telemetry / billing / repliz endpoints in larcclipper_core/."""
    core_dir = Path(__file__).resolve().parents[1] / "larcclipper_core"
    for py_file in core_dir.glob("*.py"):
        content = py_file.read_text(encoding="utf-8").lower()
        assert "ytclip.org" not in content, f"Forbidden ytclip.org reference found in {py_file.name}"
        assert "api.repliz.com" not in content, f"Forbidden Repliz reference found in {py_file.name}"
