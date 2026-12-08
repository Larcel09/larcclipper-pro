"""Tests for v0.4.0 pipeline reliability: FFmpeg GnuTLS URL, avc1 selector, streaming progress & cached fallback."""

from __future__ import annotations

import io
import subprocess
import time
from pathlib import Path
from unittest import mock

import pytest

from larcclipper_core import clip_processor, constants, helpers, session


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
