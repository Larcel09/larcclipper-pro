"""TDD tests for newly wired backend features: Audio mixing, Merge compilation, and Local Auto-SRT."""

from __future__ import annotations

import os
from pathlib import Path
from unittest import mock

import pytest

from larcclipper_core import clip_processor, helpers, subtitle_downloader, video_processor


def test_local_video_auto_loads_sibling_srt_and_fails_cleanly_without_subtitles(tmp_path: Path) -> None:
    """Local videos auto-discover sibling <stem>.srt/.vtt and raise a clear error (never calling yt-dlp) if missing."""
    video = tmp_path / "interview.mp4"
    video.write_bytes(b"fake-video")
    sdir = tmp_path / "session_local"

    # Without sibling SRT, must raise clear local-subtitle error without invoking yt-dlp
    with mock.patch.object(subtitle_downloader, "run_hidden") as mock_run:
        with pytest.raises(RuntimeError, match=r"subtitle|\.srt"):
            subtitle_downloader.download_subtitles(str(video), sdir, bin_dir=tmp_path / "empty_bin")
        mock_run.assert_not_called()

    # With sibling interview.srt, must auto-load and parse segments + words
    sibling_srt = tmp_path / "interview.srt"
    sibling_srt.write_text(
        "1\n00:00:01,000 --> 00:00:04,000\nHalo dari video lokal!\n",
        encoding="utf-8",
    )
    res = subtitle_downloader.download_subtitles(str(video), sdir, bin_dir=tmp_path / "empty_bin")
    assert len(res["segments"]) == 1
    assert res["segments"][0]["text"] == "Halo dari video lokal!"
    assert len(res["words"]) >= 3


def test_composite_overlays_builds_audio_mix_filtergraph_for_bgm_sfx_and_voice_boost(tmp_path: Path) -> None:
    """composite_overlays_and_captions must wire voice_boost, BGM (with loop+fade), and SFX via FFmpeg amix."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / helpers.exe_name("ffmpeg")).write_bytes(b"fake")

    src = tmp_path / "reframed.mp4"
    src.write_bytes(b"fake")
    bgm = tmp_path / "lofi.mp3"
    bgm.write_bytes(b"fake-bgm")
    sfx = tmp_path / "whoosh.wav"
    sfx.write_bytes(b"fake-sfx")
    dst = tmp_path / "master.mp4"

    captured_args: list[list[str]] = []

    def fake_fallback(_ffmpeg, args, _out, **kwargs):
        captured_args.append(list(args))
        return "libx264"

    with mock.patch.object(
        video_processor,
        "probe_media_info",
        return_value={"width": 1080, "height": 1920, "duration": 25.0, "fps": 30.0, "has_audio": True},
    ), mock.patch.object(video_processor, "run_ffmpeg_with_fallback", side_effect=fake_fallback):
        video_processor.composite_overlays_and_captions(
            src,
            dst,
            bin_dir=bin_dir,
            bgm_path=bgm,
            bgm_volume=0.22,
            bgm_start=5.0,
            bgm_fade=True,
            sfx_path=sfx,
            sfx_volume=0.65,
            voice_boost=1.3,
        )

    assert captured_args
    args = captured_args[0]
    assert "-stream_loop" in args
    assert str(bgm) in args
    assert str(sfx) in args
    fgraph = args[args.index("-filter_complex") + 1]
    assert "volume=1.300" in fgraph
    assert "volume=0.220" in fgraph
    assert "afade=t=in" in fgraph
    assert "afade=t=out" in fgraph
    assert "volume=0.650" in fgraph
    assert "amix=inputs=3" in fgraph
    assert "[aout]" in args


def test_merge_clips_and_process_selected_highlights_merge_mode(tmp_path: Path) -> None:
    """RenderMode='merge' must invoke video_processor.merge_clips and persist compilation_merged/master.mp4."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / helpers.exe_name("ffmpeg")).write_bytes(b"fake")

    c1 = tmp_path / "c1.mp4"
    c2 = tmp_path / "c2.mp4"
    c1.write_bytes(b"mp4-1")
    c2.write_bytes(b"mp4-2")
    merged_out = tmp_path / "merged.mp4"

    captured_merge_args: list[list[str]] = []

    def fake_fallback(_ffmpeg, args, out_path, **kwargs):
        captured_merge_args.append(list(args))
        Path(out_path).write_bytes(b"\x00" * 4096)
        return "libx264"

    with mock.patch.object(
        video_processor,
        "probe_media_info",
        return_value={"width": 1080, "height": 1920, "duration": 20.0, "fps": 30.0, "has_audio": True},
    ), mock.patch.object(video_processor, "run_ffmpeg_with_fallback", side_effect=fake_fallback):
        enc = video_processor.merge_clips([c1, c2], merged_out, bin_dir=bin_dir)

    assert enc == "libx264"
    assert merged_out.is_file()
    fgraph = captured_merge_args[0][captured_merge_args[0].index("-filter_complex") + 1]
    assert "concat=n=2:v=1:a=1" in fgraph

    # Now verify process_selected_highlights runs merge_clips when options['mode'] == 'merge'
    sdir = tmp_path / "sess_merge"
    sdir.mkdir()
    src = tmp_path / "local.mp4"
    src.write_bytes(b"\x00" * 2048)

    def fake_acquire(_url, _s, _e, dest_path, **_kw):
        dest_path.write_bytes(b"\x00" * 2048)
        return dest_path

    def fake_reframe(_src, dst, **kw):
        Path(dst).write_bytes(b"\x00" * 2048)
        return {"output_path": str(dst), "encoder_used": "libx264", "tracker_engine": "center_blur"}

    def fake_comp(_src, dst, **kw):
        Path(dst).write_bytes(b"\x00" * 2048)
        return "libx264"

    def fake_merge(paths, dst, **kw):
        assert len(paths) == 2
        Path(dst).write_bytes(b"\x00" * 8192)
        return "libx264"

    with mock.patch.object(clip_processor, "_acquire_clip_segment", side_effect=fake_acquire), \
         mock.patch.object(clip_processor, "reframe_video", side_effect=fake_reframe), \
         mock.patch.object(clip_processor, "composite_overlays_and_captions", side_effect=fake_comp), \
         mock.patch.object(clip_processor, "merge_clips", side_effect=fake_merge), \
         mock.patch.object(clip_processor, "generate_clip_thumbnail", return_value=None):
        res = clip_processor.process_selected_highlights(
            session_dir=sdir,
            source_url=str(src),
            video_title="Podcast Compilation",
            channel_name="Chan",
            video_duration=120.0,
            highlights=[
                {"id": "h1", "title": "Part A", "start_seconds": 5, "end_seconds": 25},
                {"id": "h2", "title": "Part B", "start_seconds": 40, "end_seconds": 65},
            ],
            options={"mode": "merge", "use_gpu": False, "hook_enabled": False},
        )

    assert res["merged"] is not None
    assert Path(res["merged"]["video_path"]).is_file()
    assert res["merged"]["is_merged"] is True
    assert any(c.get("is_merged") for c in res["rendered"])


def test_sidecar_self_check_verifies_mediapipe_and_core_modules():
    """Sidecar self_check verifies frozen/dev runtime modules including mediapipe vision."""
    from larcclipper_core import sidecar

    result = sidecar.dispatch_command("self_check", {})
    assert result["ok"] is True, f"self_check errors: {result.get('errors')}"
    assert result["modules"]["mediapipe_vision"] is True
    assert result["modules"]["cv2"] is True
    assert result["modules"]["numpy"] is True
    assert result["modules"]["pil"] is True
    assert result["modules"]["openai"] is True
    assert result["bundled_fonts_count"] >= 5
    assert len(result["bundled_fonts"]) >= 5


def test_ffmpeg_download_url_uses_stable_n81_for_nvenc_compatibility():
    """Managed FFmpeg must use stable 8.1 (Windows GyanD GnuTLS 8.1.x / Linux BtbN n8.1) rather than nightly master."""
    from larcclipper_core import constants

    win_url = constants.DEPENDENCY_URLS_WIN64["ffmpeg"]
    linux_url = constants.DEPENDENCY_URLS_LINUX["ffmpeg"]
    assert "master" not in win_url.lower()
    assert "codexffmpeg" in win_url
    assert "8.1." in win_url
    assert "master" not in linux_url.lower()
    assert "n8.1" in linux_url


def test_default_binaries_dir_anchors_to_launcher_dir_dependencies(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """When LARCCLIPPER_LAUNCHER_DIR is set, dependencies live fixed next to the .exe."""
    from larcclipper_core import constants

    monkeypatch.delenv("LARCCLIPPER_BIN_DIR", raising=False)
    exe_dir = tmp_path / "portable_release"
    exe_dir.mkdir()
    monkeypatch.setenv("LARCCLIPPER_LAUNCHER_DIR", str(exe_dir))

    resolved = constants.get_default_binaries_dir()
    assert resolved == exe_dir / "bin"
    assert resolved.is_dir()


def test_detect_gpu_is_flexible_and_omits_absent_vendors(tmp_path: Path):
    """GPU detection must be dynamic per machine and never list encoders for absent GPU vendors."""
    from larcclipper_core import gpu

    bin_dir = tmp_path / "deps"
    bin_dir.mkdir()
    fake_ffmpeg = bin_dir / ("ffmpeg.exe" if os.name == "nt" else "ffmpeg")
    fake_ffmpeg.write_bytes(b"fake")

    # Machine A: NVIDIA + AMD only -> must NOT fabricate an Intel Quick Sync entry
    gpus_a = [
        {"name": "NVIDIA GeForce GTX 1050", "vendor": "nvidia", "driver_version": "582.78", "source": "nvidia-smi"},
        {"name": "AMD Radeon Vega 8 Graphics", "vendor": "amd", "driver_version": "27.20", "source": "wmi"},
    ]
    with mock.patch.object(gpu, "detect_hardware_gpus", return_value=gpus_a), \
         mock.patch.object(gpu, "probe_ffmpeg_encoder", side_effect=lambda _p, enc: (enc == "h264_nvenc", None if enc == "h264_nvenc" else "unavailable")):
        res_a = gpu.detect_gpu(bin_dir)
    ids_a = [e["id"] for e in res_a["encoders"]]
    assert ids_a == ["h264_nvenc", "h264_amf"]
    assert res_a["encoder"] == "h264_nvenc"

    # Machine B: CPU-only / no GPU adapters -> hardware encoders list must stay empty when probes fail
    with mock.patch.object(gpu, "detect_hardware_gpus", return_value=[]), \
         mock.patch.object(gpu, "probe_ffmpeg_encoder", return_value=(False, "no device")):
        res_b = gpu.detect_gpu(bin_dir)
    assert res_b["encoders"] == []
    assert res_b["encoder"] == "libx264"
