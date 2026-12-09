"""Tests for v0.4.0 pipeline reliability: FFmpeg GnuTLS URL, avc1 selector, streaming progress & cached fallback."""

from __future__ import annotations

import io
import subprocess
import time
from pathlib import Path
from unittest import mock

import pytest

from larcclipper_core import clip_processor, constants, helpers, session, video_processor


def _setup_fake_bin(tmp_path: Path) -> Path:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    for tool in ("ffmpeg", "ffprobe", "yt-dlp", "deno"):
        (bin_dir / helpers.exe_name(tool)).write_bytes(b"fake-bin")
    return bin_dir


def test_win64_ffmpeg_uses_gyandev_gnutls_8_1_build() -> None:
    win_url = constants.DEPENDENCY_URLS_WIN64["ffmpeg"]
    assert "GyanD/codexffmpeg" in win_url
    assert "8.1." in win_url
    assert constants.DEFAULT_CLIP_PADDING_BEFORE == 1.5
    assert constants.DEFAULT_CLIP_PADDING_AFTER == 2.5

    # Verify compute_padded_window applies the asymmetric default lead-in / tail-out padding
    s, e = clip_processor.compute_padded_window(10.0, 20.0, video_duration=100.0)
    assert s == pytest.approx(8.5)
    assert e == pytest.approx(22.5)


def test_acquire_clip_segment_prefers_avc1_and_falls_back_to_cached_full_download(tmp_path: Path) -> None:
    """Primary yt-dlp uses avc1+--newline; on --download-sections failure it caches source_full.mp4 and reuses it."""
    bin_dir = _setup_fake_bin(tmp_path)
    sdir = tmp_path / "session_01"
    sdir.mkdir()
    url = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"

    popen_calls: list[list[str]] = []
    ffmpeg_cut_calls: list[list[str]] = []
    progress_events: list[tuple[float, str]] = []

    def fake_popen(cmd, **kwargs):
        assert kwargs.get("stdout") == subprocess.PIPE
        assert kwargs.get("stderr") == subprocess.STDOUT
        assert kwargs.get("creationflags") == constants.SUBPROCESS_FLAGS
        popen_calls.append(list(cmd))
        out_path = Path(cmd[cmd.index("-o") + 1])

        proc = mock.MagicMock()
        if "--download-sections" in cmd:
            proc.stdout = io.StringIO(
                "[download]  25.0% of ~ 10.00MiB at  2.00MiB/s ETA 00:04\n"
                "ERROR: ffmpeg exited with code 1\n"
            )
            proc.wait.return_value = 1
        else:
            # Full-video fallback writes >10KB into session_dir/source_full.mp4
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_bytes(b"\x00" * 16_384)
            proc.stdout = io.StringIO(
                "[download]  50.0% of 10.00MiB at  5.00MiB/s ETA 00:01\n"
                "[download] 100% of 10.00MiB in 00:02\n"
            )
            proc.wait.return_value = 0
        return proc

    def fake_run_hidden(cmd, timeout=None, **kwargs):
        ffmpeg_cut_calls.append(list(cmd))
        dest = Path(cmd[-1])
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"\x00" * 4096)
        return mock.MagicMock(returncode=0, stdout="", stderr="")

    dest1 = sdir / "clips" / "clip_01" / "source_segment.mp4"
    dest2 = sdir / "clips" / "clip_02" / "source_segment.mp4"

    with mock.patch.object(clip_processor.subprocess, "Popen", side_effect=fake_popen), \
         mock.patch.object(clip_processor, "run_hidden", side_effect=fake_run_hidden):
        res1 = clip_processor._acquire_clip_segment(
            url,
            12.0,
            42.0,
            dest1,
            session_dir=sdir,
            bin_dir=bin_dir,
            on_progress=lambda pct, msg: progress_events.append((pct, msg)),
        )
        # Second clip in same session must reuse cached source_full.mp4 without invoking yt-dlp
        res2 = clip_processor._acquire_clip_segment(
            url,
            55.0,
            80.0,
            dest2,
            session_dir=sdir,
            bin_dir=bin_dir,
        )

    assert res1 == dest1 and dest1.is_file()
    assert res2 == dest2 and dest2.is_file()

    # Exactly 2 yt-dlp calls total (1 failed primary + 1 fallback full download); 0 for clip 2
    assert len(popen_calls) == 2
    primary_cmd, fallback_cmd = popen_calls
    assert "--newline" in primary_cmd
    assert "--download-sections" in primary_cmd
    fmt_primary = primary_cmd[primary_cmd.index("-f") + 1]
    assert "vcodec^=avc1" in fmt_primary

    assert "--newline" in fallback_cmd
    assert "--download-sections" not in fallback_cmd
    assert Path(fallback_cmd[fallback_cmd.index("-o") + 1]) == sdir / "source_full.mp4"
    assert (sdir / "source_full.mp4").is_file()

    # FFmpeg cut locally for both clips using cached source_full.mp4
    assert len(ffmpeg_cut_calls) == 2
    for cut_cmd in ffmpeg_cut_calls:
        assert str(sdir / "source_full.mp4") in cut_cmd
        assert "-ss" in cut_cmd and "-t" in cut_cmd
        assert "libx264" in cut_cmd and "veryfast" in cut_cmd and "18" in cut_cmd

    # Streaming percentage progress was parsed and reported
    assert any(pct == pytest.approx(25.0) for pct, _ in progress_events)
    assert any(pct == pytest.approx(50.0) for pct, _ in progress_events)


def test_acquire_clip_segment_ignores_tiny_cached_full_and_emits_heartbeat(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Tiny/incomplete source_full.mp4 (<=10KB) is not reused, and slow yt-dlp emits heartbeat logs."""
    bin_dir = _setup_fake_bin(tmp_path)
    sdir = tmp_path / "session_hb"
    sdir.mkdir()
    # Corrupt tiny stub must be ignored
    (sdir / "source_full.mp4").write_bytes(b"tiny")

    class SlowStdout:
        def __init__(self) -> None:
            self._lines = [
                "[download]  10.0% of ~ 50.00MiB at 1.00MiB/s ETA 00:45\n",
                "[download] 100% of 50.00MiB in 00:01\n",
            ]
            self._idx = 0

        def __iter__(self):
            return self

        def __next__(self) -> str:
            if self._idx >= len(self._lines):
                raise StopIteration
            if self._idx == 1:
                time.sleep(0.08)
            line = self._lines[self._idx]
            self._idx += 1
            return line

        def close(self) -> None:
            pass

    def fake_popen(cmd, **kwargs):
        out_path = Path(cmd[cmd.index("-o") + 1])
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(b"\x00" * 4096)
        proc = mock.MagicMock()
        proc.stdout = SlowStdout()
        proc.wait.return_value = 0
        return proc

    logs: list[str] = []
    progress_events: list[tuple[float, str]] = []
    monkeypatch.setattr(clip_processor, "_DOWNLOAD_HEARTBEAT_INTERVAL_SEC", 0.02)

    dest = sdir / "clips" / "c1" / "source_segment.mp4"
    with mock.patch.object(clip_processor.subprocess, "Popen", side_effect=fake_popen):
        res = clip_processor._acquire_clip_segment(
            "https://www.youtube.com/watch?v=test123",
            0.0,
            20.0,
            dest,
            session_dir=sdir,
            bin_dir=bin_dir,
            on_log=logs.append,
            on_progress=lambda pct, msg: progress_events.append((pct, msg)),
        )

    assert res == dest and dest.is_file()
    assert any("Still downloading segment..." in m and "elapsed" in m for m in logs)
    assert any("Still downloading segment..." in msg for _, msg in progress_events)


def test_acquire_clip_segment_surfaces_http_403_expired_cookies_without_retry(tmp_path: Path) -> None:
    """HTTP 403 on --download-sections must fail immediately with a clear cookies error (no full retry)."""
    bin_dir = _setup_fake_bin(tmp_path)
    sdir = tmp_path / "session_403"
    sdir.mkdir()
    popen_calls: list[list[str]] = []

    def fake_popen(cmd, **kwargs):
        popen_calls.append(list(cmd))
        proc = mock.MagicMock()
        proc.stdout = io.StringIO("ERROR: unable to download video data: HTTP Error 403: Forbidden\n")
        proc.wait.return_value = 1
        return proc

    with mock.patch.object(clip_processor.subprocess, "Popen", side_effect=fake_popen):
        with pytest.raises(RuntimeError, match=r"(?i)403.*cookies|cookies.*403"):
            clip_processor._acquire_clip_segment(
                "https://www.youtube.com/watch?v=blocked403",
                5.0,
                25.0,
                sdir / "clips" / "c1" / "source_segment.mp4",
                session_dir=sdir,
                bin_dir=bin_dir,
            )

    assert len(popen_calls) == 1
    assert not (sdir / "source_full.mp4").exists()


def test_process_selected_highlights_forwards_session_dir_for_cached_fallback(tmp_path: Path) -> None:
    """Multi-clip batch in process_selected_highlights must pass session_dir so clip 2 reuses source_full.mp4."""
    bin_dir = _setup_fake_bin(tmp_path)
    sdir = tmp_path / "sess_batch"
    sdir.mkdir()

    seen_session_dirs: list[Path | None] = []

    def spy_acquire(
        source_url: str,
        start_sec: float,
        end_sec: float,
        dest_path: Path,
        *,
        session_dir: Path | None = None,
        **kwargs,
    ) -> Path:
        seen_session_dirs.append(session_dir)
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        dest_path.write_bytes(b"\x00" * 2048)
        return dest_path

    def fake_reframe(_src, dst, **kw):
        Path(dst).write_bytes(b"\x00" * 2048)
        return {"output_path": str(dst), "encoder_used": "libx264", "tracker_engine": "center_blur"}

    def fake_comp(_src, dst, **kw):
        Path(dst).write_bytes(b"\x00" * 2048)
        return "libx264"

    with mock.patch.object(clip_processor, "_acquire_clip_segment", side_effect=spy_acquire), \
         mock.patch.object(clip_processor, "reframe_video", side_effect=fake_reframe), \
         mock.patch.object(clip_processor, "composite_overlays_and_captions", side_effect=fake_comp), \
         mock.patch.object(clip_processor, "generate_clip_thumbnail", return_value=None):
        res = clip_processor.process_selected_highlights(
            session_dir=sdir,
            source_url="https://www.youtube.com/watch?v=batch123",
            video_title="Batch Test",
            channel_name="Chan",
            video_duration=120.0,
            highlights=[
                {"id": "h1", "title": "One", "start_seconds": 5, "end_seconds": 20},
                {"id": "h2", "title": "Two", "start_seconds": 30, "end_seconds": 50},
            ],
            options={"use_gpu": False, "hook_enabled": False},
            bin_dir=bin_dir,
        )

    assert len(res["rendered"]) == 2
    assert seen_session_dirs == [sdir, sdir]


def test_session_storage_stats_and_clear_temp_cache_include_source_full(tmp_path: Path) -> None:
    """get_storage_stats and clear_temp_cache must account for and delete source_full.mp4 without touching master.mp4."""
    sessions_root = tmp_path / "sessions"
    sdir = session.create_session_dir("vid_cache", "Cache Test", sessions_root=sessions_root)
    session.save_session_data(sdir, {"video_id": "vid_cache", "title": "Cache Test"})

    (sdir / "source_full.mp4").write_bytes(b"\x00" * 40_000)
    (sdir / "proxy.mp4").write_bytes(b"\x00" * 10_000)
    cdir = sdir / "clips" / "clip_01_keep"
    cdir.mkdir(parents=True)
    master = cdir / "master.mp4"
    master.write_bytes(b"\x00" * 25_000)

    stats = session.get_storage_stats(sessions_root)
    assert stats["temp_files_count"] == 2
    assert stats["temp_size_bytes"] == 50_000

    cleared = session.clear_temp_cache(sessions_root)
    assert cleared["removed_files"] == 2
    assert cleared["freed_bytes"] == 50_000
    assert not (sdir / "source_full.mp4").exists()
    assert not (sdir / "proxy.mp4").exists()
    assert master.is_file()


def _parse_crop_nums(filter_str: str, prefix: str) -> tuple[int, int, int, int]:
    import re

    m = re.search(rf"{re.escape(prefix)}crop=(\d+):(\d+):(\d+):(\d+)", filter_str)
    assert m is not None, f"Missing crop for {prefix!r} in filter: {filter_str}"
    return int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4))


def test_streamer_split_crops_detected_corner_facecam_on_top_and_centered_gameplay_below() -> None:
    # Review Focus #3: source 1920x1080 with streamer facecam detected at bottom-right
    layout = {
        "layout": "facecam",
        "corner": "bottom-right",
        "face_cx": 0.78,
        "face_cy": 0.74,
        "face_w": 0.14,
        "face_h": 0.22,
        "confidence": 0.92,
    }
    fgraph = video_processor._build_reframe_filter(
        "streamer_split",
        1080,
        1920,
        src_w=1920,
        src_h=1080,
        detected_layout=layout,
    )
    # Backward-compatible split_screen alias routes identically into streamer_split
    alias_fgraph = video_processor._build_reframe_filter(
        "split_screen",
        1080,
        1920,
        src_w=1920,
        src_h=1080,
        detected_layout=layout,
    )
    assert fgraph == alias_fgraph
    assert "crop=iw/2:ih:0:0" not in fgraph
    assert "crop=iw/2:ih:iw/2:0" not in fgraph
    assert "scale=1080:806" in fgraph
    assert "scale=1080:1114" in fgraph
    assert "drawbox=" in fgraph
    assert "[top][bot]vstack=inputs=2[vout]" in fgraph

    tw, th, tx, ty = _parse_crop_nums(fgraph, "[top_in]")
    assert tw % 2 == 0 and th % 2 == 0
    assert 0 <= tx and tx + tw <= 1920
    assert 0 <= ty and ty + th <= 1080
    assert abs((tw / th) - (1080 / 806)) < 0.03
    face_center_x = 0.78 * 1920
    face_center_y = 0.74 * 1080
    assert tx < face_center_x < tx + tw
    assert ty < face_center_y < ty + th

    bw, bh, bx, by = _parse_crop_nums(fgraph, "[bot_in]")
    assert bw % 2 == 0 and bh % 2 == 0
    assert 0 <= bx and bx + bw <= 1920
    assert 0 <= by and by + bh <= 1080
    assert abs((bw / bh) - (1080 / 1114)) < 0.03
    # Gameplay crop must be dead-centered on source center (960) with zero horizontal off-center bias
    assert bx < 960 < bx + bw
    assert abs((bx + bw / 2.0) - 960.0) <= 2.0


def test_facecam_crop_keeps_edge_streamer_centered_with_headroom_and_compact_pip_and_landscape_hook(
    tmp_path: Path,
) -> None:
    from PIL import Image
    from larcclipper_core import hook_generator

    # 1. Edge-near streamer facecams (Windah bottom-right, Luthfi bottom-left) stay centered in top panel
    top_aspect = 1080 / 806
    for face in (
        {"cx": 0.910, "cy": 0.729, "w": 0.071, "h": 0.142},
        {"cx": 0.068, "cy": 0.868, "w": 0.043, "h": 0.092},
        {"cx": 0.880, "cy": 0.160, "w": 0.065, "h": 0.130},
    ):
        tx, ty, tw, th = video_processor.compute_facecam_crop_rect(1920, 1080, face, top_aspect)
        face_x = face["cx"] * 1920
        face_y = face["cy"] * 1080
        face_top = face_y - face["h"] * 1080 * 0.5
        rel_x = (face_x - tx) / tw
        assert 0.38 <= rel_x <= 0.62, f"Face {face} drifted off-center in crop ({tx},{ty},{tw},{th}): rel_x={rel_x:.3f}"
        assert ty < face_top, f"Forehead clipped for {face}: ty={ty}, face_top={face_top}"
        assert ty + th > face_y + face["h"] * 1080 * 0.45

    # 2. Gameplay crop stays dead-centered for left, right, and None facecam corners
    for corner in ("bottom-left", "bottom-right", "top-left", "top-right", None):
        bx, _by, bw, _bh = video_processor.compute_gameplay_crop_rect(
            1920, 1080, 1080 / 1114, facecam_corner=corner
        )
        assert abs((bx + bw / 2.0) - 960.0) <= 2.0

    # 3. corner_pip on 16:9 keeps PiP compact rather than oversized 614px
    pip_16_9 = video_processor._build_reframe_filter(
        "corner_pip", 1920, 1080, src_w=1920, src_h=1080, facecam_corner="bottom-right"
    )
    assert "scale=324:242" in pip_16_9 or "scale=324:244" in pip_16_9

    # 4. Landscape 1920x1080 hook banner stays compact vertically when canvas_height=1080 is supplied
    out_png = hook_generator.generate_hook_overlay(
        "Streamer kaget lihat ending rahasia GTA 6 paling gila malam ini",
        tmp_path / "hook_landscape.png",
        canvas_width=1920,
        canvas_height=1080,
        style="bold_headline",
        tight_crop=False,
    )
    assert out_png is not None
    with Image.open(out_png) as im:
        assert im.width == 1920
        assert im.height <= 300


def test_streamer_split_adapts_to_dual_host_podcast_layout() -> None:
    layout = {
        "layout": "dual_host",
        "left": {"cx": 0.24, "cy": 0.40, "w": 0.14, "h": 0.22},
        "right": {"cx": 0.76, "cy": 0.42, "w": 0.14, "h": 0.22},
        "confidence": 0.90,
    }
    fgraph = video_processor._build_reframe_filter(
        "streamer_split",
        1080,
        1920,
        src_w=1920,
        src_h=1080,
        detected_layout=layout,
    )
    assert "scale=1080:960" in fgraph
    assert "[top][bot]vstack=inputs=2[vout]" in fgraph

    tw, th, tx, ty = _parse_crop_nums(fgraph, "[top_in]")
    bw, bh, bx, by = _parse_crop_nums(fgraph, "[bot_in]")
    assert tx < 0.24 * 1920 < tx + tw
    assert bx < 0.76 * 1920 < bx + bw
    assert (tx + tw / 2.0) < (bx + bw / 2.0)
    assert tw % 2 == 0 and th % 2 == 0 and bw % 2 == 0 and bh % 2 == 0


def test_corner_pip_uses_detected_facecam_and_places_in_all_four_corners(tmp_path: Path) -> None:
    layout = {
        "layout": "facecam",
        "corner": "bottom-right",
        "face_cx": 0.80,
        "face_cy": 0.75,
        "face_w": 0.13,
        "face_h": 0.21,
        "confidence": 0.91,
    }
    expected_xy = {
        "top-left": "overlay=32:180[vout]",
        "top-right": "overlay=W-w-32:180[vout]",
        "bottom-left": "overlay=32:H-h-340[vout]",
        "bottom-right": "overlay=W-w-32:H-h-340[vout]",
    }
    for corner, expected_overlay in expected_xy.items():
        fgraph = video_processor._build_reframe_filter(
            "corner_pip",
            1080,
            1920,
            src_w=1920,
            src_h=1080,
            facecam_corner=corner,
            detected_layout=layout,
        )
        assert expected_overlay in fgraph
        assert "scale=344:258" in fgraph
        assert "drawbox=" in fgraph
        pw, ph, px, py = _parse_crop_nums(fgraph, "[pip_in]")
        assert px < 0.80 * 1920 < px + pw
        assert py < 0.75 * 1080 < py + ph

    # Verify reframe_video auto-runs detect_streamer_facecam for corner_pip and streamer_split
    bin_dir = _setup_fake_bin(tmp_path)
    src = tmp_path / "stream.mp4"
    src.write_bytes(b"\x00" * 1024)
    dst = tmp_path / "out.mp4"

    captured_filters: list[str] = []

    def fake_fallback(_ff, args, _dst, **_kw):
        captured_filters.append(args[args.index("-filter_complex") + 1])
        return "libx264"

    with mock.patch.object(
        video_processor,
        "probe_media_info",
        return_value={"width": 1920, "height": 1080, "duration": 20.0, "fps": 30.0, "has_audio": True},
    ), mock.patch.object(
        video_processor, "detect_streamer_facecam", return_value=layout
    ) as mock_detect, mock.patch.object(
        video_processor, "run_ffmpeg_with_fallback", side_effect=fake_fallback
    ):
        res_pip = video_processor.reframe_video(
            src, dst, reframe_mode="corner_pip", facecam_corner="top-left", bin_dir=bin_dir
        )
        res_split = video_processor.reframe_video(
            src, dst, reframe_mode="streamer_split", bin_dir=bin_dir
        )

    assert mock_detect.call_count == 2
    assert "overlay=32:180[vout]" in captured_filters[0]
    assert "scale=1080:806" in captured_filters[1]
    assert res_pip["tracker_engine"] == "corner_pip"
    assert res_split["tracker_engine"] == "streamer_split"


def test_all_six_reframe_modes_produce_valid_even_dimensions_for_every_aspect_ratio() -> None:
    import re

    assert constants.REFRAME_MODES == (
        "face_tracking",
        "center_blur",
        "center_black",
        "streamer_split",
        "corner_pip",
        "original",
    )
    for mode in constants.REFRAME_MODES:
        for ratio in ("9:16", "1:1", "4:3", "16:9"):
            tw, th = constants.ASPECT_DIMENSIONS[ratio]
            fgraph = video_processor._build_reframe_filter(mode, tw, th, src_w=1920, src_h=1080)
            assert fgraph.endswith("[vout]")
            for w_s, h_s in re.findall(r"(?:scale|pad|crop)=(\d+):(\d+)", fgraph):
                assert int(w_s) % 2 == 0 and int(w_s) >= 2
                assert int(h_s) % 2 == 0 and int(h_s) >= 2
            if mode == "center_blur":
                assert "boxblur=24:6,eq=brightness=-0.10:saturation=0.90" in fgraph
                assert "setsar=1" in fgraph
            elif mode == "center_black":
                assert f"pad={tw}:{th}:" in fgraph and "color=black,setsar=1" in fgraph


def test_original_reframe_mode_bypasses_reencode_and_preserves_source_resolution(tmp_path: Path) -> None:
    bin_dir = _setup_fake_bin(tmp_path)
    src = tmp_path / "source_16_9.mp4"
    src.write_bytes(b"\x00" * 2048)
    dst = tmp_path / "reframed.mp4"

    with mock.patch.object(
        video_processor,
        "probe_media_info",
        return_value={"width": 1920, "height": 1080, "duration": 25.0, "fps": 30.0, "has_audio": True},
    ), mock.patch.object(video_processor, "run_ffmpeg_with_fallback") as mock_ffmpeg, mock.patch.object(
        video_processor, "run_hidden"
    ) as mock_run:
        res = video_processor.reframe_video(
            src,
            dst,
            reframe_mode="original",
            aspect_ratio="9:16",
            bin_dir=bin_dir,
        )

    mock_ffmpeg.assert_not_called()
    mock_run.assert_not_called()
    assert res["output_path"] == str(src)
    assert res["encoder_used"] == "copy"
    assert res["tracker_engine"] == "original"
    assert res["width"] == 1920
    assert res["height"] == 1080

    # clip_processor must forward reframe_res['output_path'] and actual 1920x1080 dimensions into compositing/captions
    sdir = tmp_path / "sess_orig"
    sdir.mkdir()
    comp_inputs: list[Path] = []
    ass_dims: list[tuple[int, int]] = []

    def fake_acquire(_url, _s, _e, dest_path, **_kw):
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        dest_path.write_bytes(b"\x00" * 4096)
        return dest_path

    def fake_orig_reframe(in_path, _out_path, **_kw):
        return {
            "output_path": str(in_path),
            "encoder_used": "copy",
            "tracker_engine": "original",
            "width": 1920,
            "height": 1080,
        }

    def fake_ass(_words, out_ass, **kw):
        ass_dims.append((kw["play_res_x"], kw["play_res_y"]))
        Path(out_ass).write_text("[Script Info]\n", encoding="utf-8")
        return Path(out_ass)

    def fake_comp(in_path, out_path, **_kw):
        comp_inputs.append(Path(in_path))
        Path(out_path).write_bytes(b"\x00" * 4096)
        return "libx264"

    with mock.patch.object(clip_processor, "_acquire_clip_segment", side_effect=fake_acquire), \
         mock.patch.object(clip_processor, "reframe_video", side_effect=fake_orig_reframe), \
         mock.patch.object(clip_processor, "generate_ass_captions", side_effect=fake_ass), \
         mock.patch.object(clip_processor, "composite_overlays_and_captions", side_effect=fake_comp), \
         mock.patch.object(clip_processor, "generate_clip_thumbnail", return_value=None):
        res_batch = clip_processor.process_selected_highlights(
            session_dir=sdir,
            source_url=str(src),
            video_title="Orig Demo",
            channel_name="Chan",
            video_duration=120.0,
            highlights=[{"id": "h1", "title": "Orig Clip", "start_seconds": 5, "end_seconds": 20}],
            words=[{"word": "Hello", "start": 6.0, "end": 7.0}],
            options={"reframe_mode": "original", "aspect_ratio": "9:16", "hook_enabled": False, "use_gpu": False},
            bin_dir=bin_dir,
        )

    assert len(comp_inputs) == 1
    assert comp_inputs[0].name == "source_segment.mp4"
    assert ass_dims == [(1920, 1080)]
    assert res_batch["rendered"][0]["tracker_engine"] == "original"


def test_smart_render_fingerprint_skips_unchanged_clip_and_rerenders_on_style_change(
    tmp_path: Path,
) -> None:
    import json

    bin_dir = _setup_fake_bin(tmp_path)
    sdir = tmp_path / "sess_fp"
    sdir.mkdir()
    src = tmp_path / "src.mp4"
    src.write_bytes(b"\x00" * 2048)

    acquire_calls = 0
    reframe_calls = 0
    comp_calls = 0

    def fake_acquire(_url, _s, _e, dest_path, **_kw):
        nonlocal acquire_calls
        acquire_calls += 1
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        dest_path.write_bytes(b"\x00" * 2048)
        return dest_path

    def fake_reframe(_src, dst, **_kw):
        nonlocal reframe_calls
        reframe_calls += 1
        Path(dst).write_bytes(b"\x00" * 2048)
        return {
            "output_path": str(dst),
            "encoder_used": "libx264",
            "tracker_engine": "face_tracking",
            "width": 1080,
            "height": 1920,
        }

    def fake_comp(_src, dst, **_kw):
        nonlocal comp_calls
        comp_calls += 1
        Path(dst).write_bytes(b"\x00" * 4096)
        return "libx264"

    base_opts = {
        "aspect_ratio": "9:16",
        "reframe_mode": "face_tracking",
        "smoothing": 75,
        "auto_split_2": True,
        "caption_style": "viral_pop",
        "caption_font": "Montserrat",
        "caption_pos_y": 76.0,
        "caption_case": "caps",
        "translate_lang": "none",
        "hook_style": "bold_headline",
        "hook_accent_color": "#FACC15",
        "use_gpu": False,
    }
    hl = [{"id": "h1", "title": "Cached Clip", "hook_text": "Hook!", "start_seconds": 10.0, "end_seconds": 30.0}]

    # Pre-flight check: translate_lang change must alter compute_render_fingerprint
    fp_none = clip_processor.compute_render_fingerprint(8.5, 32.5, {**base_opts, "translate_lang": "none"}, hook_text="Hook!")
    fp_id = clip_processor.compute_render_fingerprint(8.5, 32.5, {**base_opts, "translate_lang": "id"}, hook_text="Hook!")
    assert fp_none != fp_id

    with mock.patch.object(clip_processor, "_acquire_clip_segment", side_effect=fake_acquire), \
         mock.patch.object(clip_processor, "reframe_video", side_effect=fake_reframe), \
         mock.patch.object(clip_processor, "generate_hook_overlay", return_value=None), \
         mock.patch.object(clip_processor, "composite_overlays_and_captions", side_effect=fake_comp), \
         mock.patch.object(clip_processor, "generate_clip_thumbnail", return_value=None):
        # 1st call renders and writes render_fingerprint to data.json
        res1 = clip_processor.process_selected_highlights(
            session_dir=sdir,
            source_url=str(src),
            video_title="FP Demo",
            channel_name="Chan",
            video_duration=120.0,
            highlights=hl,
            options=dict(base_opts),
            bin_dir=bin_dir,
        )
        assert acquire_calls == 1 and reframe_calls == 1 and comp_calls == 1
        assert res1["rendered"][0].get("skipped") is not True
        clip_dir = Path(res1["rendered"][0]["clip_dir"])
        saved_meta = json.loads((clip_dir / "data.json").read_text(encoding="utf-8"))
        assert isinstance(saved_meta.get("render_fingerprint"), str)
        assert len(saved_meta["render_fingerprint"]) == 64

        # 2nd identical call skips _acquire_clip_segment / reframe_video and returns skipped=True
        res2 = clip_processor.process_selected_highlights(
            session_dir=sdir,
            source_url=str(src),
            video_title="FP Demo",
            channel_name="Chan",
            video_duration=120.0,
            highlights=hl,
            options=dict(base_opts),
            bin_dir=bin_dir,
        )
        assert acquire_calls == 1 and reframe_calls == 1 and comp_calls == 1
        assert res2["rendered"][0]["skipped"] is True

        # 3rd call with changed caption_pos_y invalidates fingerprint & re-renders
        res3 = clip_processor.process_selected_highlights(
            session_dir=sdir,
            source_url=str(src),
            video_title="FP Demo",
            channel_name="Chan",
            video_duration=120.0,
            highlights=hl,
            options={**base_opts, "caption_pos_y": 62.0},
            bin_dir=bin_dir,
        )
        assert acquire_calls == 2 and reframe_calls == 2 and comp_calls == 2
        assert res3["rendered"][0].get("skipped") is not True

        # Changing caption_style, hook_style, or end_seconds also invalidates fingerprint
        clip_processor.process_selected_highlights(
            session_dir=sdir,
            source_url=str(src),
            video_title="FP Demo",
            channel_name="Chan",
            video_duration=120.0,
            highlights=hl,
            options={**base_opts, "caption_pos_y": 62.0, "caption_style": "box_highlight"},
            bin_dir=bin_dir,
        )
        assert reframe_calls == 3

        clip_processor.process_selected_highlights(
            session_dir=sdir,
            source_url=str(src),
            video_title="FP Demo",
            channel_name="Chan",
            video_duration=120.0,
            highlights=hl,
            options={**base_opts, "caption_pos_y": 62.0, "caption_style": "box_highlight", "hook_style": "neon_pill"},
            bin_dir=bin_dir,
        )
        assert reframe_calls == 4

        clip_processor.process_selected_highlights(
            session_dir=sdir,
            source_url=str(src),
            video_title="FP Demo",
            channel_name="Chan",
            video_duration=120.0,
            highlights=[{**hl[0], "end_seconds": 35.0}],
            options={**base_opts, "caption_pos_y": 62.0, "caption_style": "box_highlight", "hook_style": "neon_pill"},
            bin_dir=bin_dir,
        )
        assert reframe_calls == 5


def test_clip_processor_forwards_all_style_controls_progress_and_credit_template(
    tmp_path: Path,
) -> None:
    bin_dir = _setup_fake_bin(tmp_path)
    sdir = tmp_path / "sess_fwd"
    sdir.mkdir()
    src = tmp_path / "src.mp4"
    src.write_bytes(b"\x00" * 2048)

    reframe_kwargs: list[dict] = []
    ass_kwargs: list[dict] = []
    hook_kwargs: list[dict] = []
    credit_texts: list[str] = []
    progress_events: list[tuple[float, str]] = []

    def fake_acquire(_url, _s, _e, dest_path, **_kw):
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        dest_path.write_bytes(b"\x00" * 2048)
        return dest_path

    def fake_reframe(_src, dst, **kw):
        reframe_kwargs.append(dict(kw))
        if kw.get("on_progress"):
            kw["on_progress"](0.0, "Starting reframe")
            kw["on_progress"](100.0, "Reframe done")
        Path(dst).write_bytes(b"\x00" * 2048)
        return {
            "output_path": str(dst),
            "encoder_used": "libx264",
            "tracker_engine": kw["reframe_mode"],
            "width": 1080,
            "height": 1920,
        }

    def fake_ass(_words, out_ass, **kw):
        ass_kwargs.append(dict(kw))
        Path(out_ass).write_text("[Script Info]\n", encoding="utf-8")
        return Path(out_ass)

    def fake_hook(text, out_png, **kw):
        hook_kwargs.append({"text": text, **kw})
        Path(out_png).write_bytes(b"\x89PNG\r\n\x1a\n")
        return Path(out_png)

    def fake_credit(text, out_png, **_kw):
        credit_texts.append(text)
        Path(out_png).write_bytes(b"\x89PNG\r\n\x1a\n")
        return Path(out_png)

    def fake_comp(_src, dst, **_kw):
        Path(dst).write_bytes(b"\x00" * 2048)
        return "libx264"

    with mock.patch.object(clip_processor, "_acquire_clip_segment", side_effect=fake_acquire), \
         mock.patch.object(clip_processor, "reframe_video", side_effect=fake_reframe), \
         mock.patch.object(clip_processor, "generate_ass_captions", side_effect=fake_ass), \
         mock.patch.object(clip_processor, "generate_hook_overlay", side_effect=fake_hook), \
         mock.patch.object(clip_processor, "generate_credit_watermark", side_effect=fake_credit), \
         mock.patch.object(clip_processor, "composite_overlays_and_captions", side_effect=fake_comp), \
         mock.patch.object(clip_processor, "generate_clip_thumbnail", return_value=None):
        clip_processor.process_selected_highlights(
            session_dir=sdir,
            source_url=str(src),
            video_title="Podcast Ep 42",
            channel_name="Larc Studio",
            video_duration=120.0,
            highlights=[{"id": "h1", "title": "Fwd Clip", "hook_text": "Wild Moment", "start_seconds": 5.0, "end_seconds": 25.0}],
            words=[{"word": "Money", "start": 6.0, "end": 7.0}],
            options={
                "reframe_mode": "corner_pip",
                "smoothing": 62.0,
                "auto_split_2": True,
                "facecam_corner": "top-left",
                "caption_style": "box_highlight",
                "caption_font": "Anton",
                "caption_pos_y": 64.5,
                "caption_case": "title",
                "sync_offset": -0.25,
                "auto_emoji": True,
                "highlight_keywords": True,
                "one_line_strict": True,
                "hook_enabled": True,
                "hook_style": "glass_dark",
                "hook_accent_color": "#38BDF8",
                "credit_enabled": True,
                "credit_text": "Source: {channel}",
                "use_gpu": False,
            },
            bin_dir=bin_dir,
            on_progress=lambda _cid, _idx, _tot, pct, stage, _msg: progress_events.append((pct, stage)),
        )

    assert len(reframe_kwargs) == 1
    assert reframe_kwargs[0]["smoothing"] == pytest.approx(62.0)
    assert reframe_kwargs[0]["auto_split_2"] is True
    assert reframe_kwargs[0]["facecam_corner"] == "top-left"
    assert callable(reframe_kwargs[0]["on_progress"])
    assert any(stage == "reframing" and pct == pytest.approx(35.0) for pct, stage in progress_events)
    assert any(stage == "reframing" and pct == pytest.approx(70.0) for pct, stage in progress_events)

    assert len(ass_kwargs) == 1
    assert ass_kwargs[0]["style_name"] == "box_highlight"
    assert ass_kwargs[0]["font_name"] == "Anton"
    assert ass_kwargs[0]["caption_pos_y"] == pytest.approx(64.5)
    assert ass_kwargs[0]["caption_case"] == "title"
    assert ass_kwargs[0]["sync_offset"] == pytest.approx(-0.25)
    assert ass_kwargs[0]["auto_emoji"] is True
    assert ass_kwargs[0]["highlight_keywords"] is True
    assert ass_kwargs[0]["one_line_strict"] is True

    assert len(hook_kwargs) == 1
    assert hook_kwargs[0]["style"] == "glass_dark"
    assert hook_kwargs[0]["accent_color"] == "#38BDF8"

    assert credit_texts == ["Source: Larc Studio"]


