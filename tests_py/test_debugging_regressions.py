"""TDD regression tests covering bugs discovered during full project debugging audit."""

from __future__ import annotations

import ast
import io
import json
import os
import subprocess
import time
from pathlib import Path
from unittest import mock

import pytest

from larcclipper_core import (
    caption_generator,
    clip_processor,
    gpu,
    helpers,
    highlight_finder,
    hook_generator,
    portrait,
    prompts,
    session,
    sidecar,
    srt_parser,
    subtitle_downloader,
    subtitle_fetcher,
    video_processor,
)


def test_sidecar_spec_does_not_exclude_matplotlib_needed_by_mediapipe() -> None:
    """MediaPipe imports matplotlib.pyplot at top-level; sidecar.spec must NOT exclude matplotlib."""
    spec_path = Path(__file__).resolve().parents[1] / "packaging" / "sidecar.spec"
    tree = ast.parse(spec_path.read_text(encoding="utf-8"))
    excludes: list[str] = []
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "excludes":
                    if isinstance(node.value, ast.List):
                        excludes = [
                            elt.value
                            for elt in node.value.elts
                            if isinstance(elt, ast.Constant) and isinstance(elt.value, str)
                        ]
    assert "matplotlib" not in excludes


def test_intel_gpu_with_intel_corporation_compat_is_not_misclassified_as_amd() -> None:
    """Windows WMI AdapterCompatibility='Intel Corporation' contains 'ati' — must classify as intel."""
    assert gpu.classify_gpu_vendor("Intel(R) UHD Graphics 630", "Intel Corporation") == "intel"
    assert gpu.classify_gpu_vendor("11th Generation Intel(R) Iris(R) Xe Graphics", "Intel Corporation") == "intel"
    assert gpu.classify_gpu_vendor("ATI Radeon HD 5450", "ATI Technologies Inc.") == "amd"
    assert gpu.is_virtual_adapter("NVIDIA RTX Virtual Workstation") is False
    assert gpu.is_virtual_adapter("MuMuPlayer Virtual Display Adapter") is True


def test_subtitle_downloader_prefers_requested_language_over_english_fallback(tmp_path: Path) -> None:
    """When yt-dlp writes sub.id.* then sub.en.*, requested 'id' must win over newer 'en'."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake_ytdlp = bin_dir / helpers.exe_name("yt-dlp")
    fake_ytdlp.write_bytes(b"fake")

    sdir = tmp_path / "session_01"
    subs_dir = sdir / "subtitles"

    def fake_run(cmd, env=None, timeout=None):
        subs_dir.mkdir(parents=True, exist_ok=True)
        proc = mock.MagicMock(returncode=0, stdout="", stderr="")
        if "json3" in cmd:
            id_j3 = subs_dir / "sub.id.json3"
            en_j3 = subs_dir / "sub.en.json3"
            id_j3.write_text(
                json.dumps({"events": [{"tStartMs": 1000, "dDurationMs": 500, "segs": [{"utf8": "Halo"}]}]}),
                encoding="utf-8",
            )
            en_j3.write_text(
                json.dumps({"events": [{"tStartMs": 1000, "dDurationMs": 500, "segs": [{"utf8": "Hello"}]}]}),
                encoding="utf-8",
            )
            # Simulate yt-dlp writing fallback English AFTER requested Indonesian
            now = time.time()
            os.utime(id_j3, (now - 5, now - 5))
            os.utime(en_j3, (now, now))
        else:
            id_srt = subs_dir / "sub.id.srt"
            en_srt = subs_dir / "sub.en.srt"
            id_srt.write_text("1\n00:00:01,000 --> 00:00:03,000\nHalo dunia\n", encoding="utf-8")
            en_srt.write_text("1\n00:00:01,000 --> 00:00:03,000\nHello world\n", encoding="utf-8")
            now = time.time()
            os.utime(id_srt, (now - 5, now - 5))
            os.utime(en_srt, (now, now))
        return proc

    with mock.patch.object(subtitle_downloader, "run_hidden", side_effect=fake_run):
        res = subtitle_downloader.download_subtitles(
            "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            sdir,
            subtitle_lang="id",
            bin_dir=bin_dir,
        )

    assert Path(res["srt_path"]).name == "sub.id.srt"
    assert Path(res["json3_path"]).name == "sub.id.json3"
    assert res["segments"][0]["text"] == "Halo dunia"
    assert res["words"][0]["word"] == "Halo"


def test_escape_ffmpeg_filter_path_handles_apostrophes_and_invalid_hex_colors(tmp_path: Path) -> None:
    """FFmpeg single-quoted ass='...' must break out of quotes for apostrophes, and invalid 6-char hex must not crash."""
    ap_dir = tmp_path / "O'Connor" / "Don't Stop"
    ap_dir.mkdir(parents=True)
    ass_path = ap_dir / "captions.ass"
    ass_path.write_text("", encoding="utf-8")

    escaped = caption_generator.escape_ffmpeg_filter_path(ass_path)
    # Inside FFmpeg single-quoted ass='...', raw \' fails av_get_token; quote breakout '\\\'' is required.
    assert r"'\\\''" in escaped
    assert "O\\'Connor" not in escaped

    # sanitize_filename must not leave single quotes or filter brackets in generated clip folder slugs
    slug = helpers.sanitize_filename("Don't [Break]; This, Now")
    assert "'" not in slug
    assert "[" not in slug and "]" not in slug and ";" not in slug

    # Invalid 6-char non-hex color strings like "yellow" must fall back cleanly instead of crashing/corrupting
    assert hook_generator._parse_hex_rgba("yellow", 255) == (255, 255, 255, 255)
    assert caption_generator.hex_to_ass_color("yellow") == "&H00FFFFFF"


def test_composite_overlays_and_reframe_even_dimensions_and_entire_hook(tmp_path: Path) -> None:
    """Empty-filter copy failure must not emit -filter_complex ''; hook_duration<=0 stays on entire clip; split/pip dims are even."""
    # Even dimensions for 4:5 (1080x1350) split_screen and corner_pip
    split_f = video_processor._build_reframe_filter("split_screen", 1080, 1350)
    assert ":675" not in split_f  # 675 is odd for yuv420p
    pip_f = video_processor._build_reframe_filter("corner_pip", 1080, 1920)
    assert "scale=367:" not in pip_f  # 367 is odd

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / helpers.exe_name("ffmpeg")).write_bytes(b"fake")
    src = tmp_path / "in.mp4"
    src.write_bytes(b"fake")
    dst = tmp_path / "out.mp4"

    # Empty filters + failed copy must NOT pass -filter_complex ""
    captured_args: list[list[str]] = []

    def fake_fallback(ffmpeg_path, args, output_path, **kwargs):
        captured_args.append(list(args))
        return "libx264"

    with mock.patch.object(video_processor, "probe_media_info", return_value={"has_audio": True}), \
         mock.patch.object(video_processor, "run_hidden", return_value=mock.MagicMock(returncode=1)), \
         mock.patch.object(video_processor, "run_ffmpeg_with_fallback", side_effect=fake_fallback):
        video_processor.composite_overlays_and_captions(src, dst, bin_dir=bin_dir)

    assert captured_args
    assert "-filter_complex" not in captured_args[0]

    # hook_duration <= 0 means entire clip (no between(t,0,...) cutoff)
    hook_png = tmp_path / "hook.png"
    hook_png.write_bytes(b"png")
    captured_args.clear()
    with mock.patch.object(video_processor, "probe_media_info", return_value={"has_audio": False}), \
         mock.patch.object(video_processor, "run_ffmpeg_with_fallback", side_effect=fake_fallback):
        video_processor.composite_overlays_and_captions(
            src, dst, bin_dir=bin_dir, hook_png=hook_png, hook_duration=0.0
        )

    fgraph = captured_args[0][captured_args[0].index("-filter_complex") + 1]
    assert "enable=" not in fgraph


def test_portrait_uses_model_asset_buffer_and_drains_stderr_without_deadlock(tmp_path: Path) -> None:
    """MediaPipe must load via model_asset_buffer (Unicode-safe) and _pipe_cropped_frames must drain stderr concurrently."""
    import numpy as np

    # 1. Verify _analyze_speaker_track passes model_asset_buffer rather than model_asset_path
    model_path = tmp_path / "пользователь" / "face_landmarker.task"
    model_path.parent.mkdir(parents=True)
    model_bytes = b"M" * (2 * 1024 * 1024)
    model_path.write_bytes(model_bytes)

    captured_base_opts: dict = {}

    class FakeCap:
        def isOpened(self):
            return True

        def get(self, _prop):
            return 30.0

        def read(self):
            return False, None

        def release(self):
            pass

    fake_mp_python = mock.MagicMock()

    def capture_base_options(**kwargs):
        captured_base_opts.update(kwargs)
        return mock.MagicMock()

    fake_mp_python.BaseOptions.side_effect = capture_base_options
    fake_vision = mock.MagicMock()
    fake_vision.FaceLandmarker.create_from_options.return_value = mock.MagicMock()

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

    assert "model_asset_buffer" in captured_base_opts
    assert captured_base_opts["model_asset_buffer"] == model_bytes
    assert "model_asset_path" not in captured_base_opts

    # 2. Verify _pipe_cropped_frames sets stdout=DEVNULL and reads stderr concurrently while writing frames
    stderr_read_during_write = False

    class BlockingStderr:
        def __init__(self) -> None:
            self.read_called = False

        def read(self, _n: int = -1) -> bytes:
            nonlocal stderr_read_during_write
            self.read_called = True
            stderr_read_during_write = True
            return b""

        def close(self) -> None:
            pass

    class FakeProc:
        def __init__(self) -> None:
            self.stdin = io.BytesIO()
            self.stdout = None
            self.stderr = BlockingStderr()
            self.returncode = 0
            self.killed = False

        def wait(self, timeout=None):
            return 0

        def kill(self):
            self.killed = True

    fake_proc = FakeProc()
    popen_kwargs: dict = {}

    def fake_popen(cmd, **kwargs):
        popen_kwargs.update(kwargs)
        return fake_proc

    frame = np.zeros((120, 160, 3), dtype=np.uint8)
    cap_state = {"n": 0}

    class OneFrameCap:
        def read(self):
            if cap_state["n"] == 0:
                cap_state["n"] += 1
                time.sleep(0.05)  # give stderr reader thread time to start
                return True, frame
            return False, None

        def release(self):
            pass

    out_path = tmp_path / "reframed.mp4"
    out_path.write_bytes(b"\x00" * 2048)

    with mock.patch.object(portrait.subprocess, "Popen", side_effect=fake_popen), \
         mock.patch.object(portrait.cv2, "VideoCapture", return_value=OneFrameCap()):
        ok, _ = portrait._pipe_cropped_frames(
            tmp_path / "in.mp4",
            out_path,
            Path("ffmpeg.exe"),
            [0.5],
            fps=30.0,
            target_w=64,
            target_h=112,
            has_audio=False,
            encoder="libx264",
            quality="fast",
            use_gpu=False,
        )

    assert ok is True
    assert popen_kwargs.get("stdout") == subprocess.DEVNULL
    assert stderr_read_during_write is True


def test_sidecar_rejects_empty_session_dir_and_load_session_exposes_url_and_storage_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LARCCLIPPER_DATA_DIR", str(tmp_path / "appdata"))

    with pytest.raises(ValueError, match="session_dir"):
        sidecar.dispatch_command("download_proxy", {"session_dir": ""})
    with pytest.raises(ValueError, match="session_dir"):
        sidecar.dispatch_command("process_selected_highlights", {"session_dir": "   "})

    # load_session must expose `url` alongside `source_url` so frontend mapVideoMetadata preserves URL
    sdir = session.create_session_dir("vid123", "Test Clip", sessions_root=tmp_path / "sessions")
    session.save_session_data(
        sdir,
        {
            "video_id": "vid123",
            "source_url": "https://www.youtube.com/watch?v=vid123",
            "title": "Test Clip",
            "highlights": [],
        },
    )
    loaded = sidecar.dispatch_command(
        "load_session",
        {"session_dir": str(sdir), "sessions_dir": str(tmp_path / "sessions")},
    )
    assert loaded["session"]["url"] == "https://www.youtube.com/watch?v=vid123"
    assert loaded["session"]["source_url"] == "https://www.youtube.com/watch?v=vid123"

    # Storage stats & clear_temp_cache must count/clean proxy.mp4 & thumbs without touching clips/*/master.mp4
    (sdir / "proxy.mp4").write_bytes(b"\x00" * 50_000)
    (sdir / "thumbs").mkdir()
    (sdir / "thumbs" / "thumb_01.jpg").write_bytes(b"\x00" * 10_000)
    cdir = sdir / "clips" / "clip_01_keep"
    cdir.mkdir(parents=True)
    (cdir / "master.mp4").write_bytes(b"\x00" * 20_000)

    stats = sidecar.dispatch_command("get_storage_stats", {"sessions_dir": str(tmp_path / "sessions")})
    assert stats["temp_size_bytes"] >= 60_000

    cleared = sidecar.dispatch_command("clear_temp_cache", {"sessions_dir": str(tmp_path / "sessions")})
    assert cleared["freed_bytes"] >= 60_000
    assert not (sdir / "proxy.mp4").exists()
    assert (cdir / "master.mp4").is_file()


def test_prompts_duration_presets_update_direction_blocks_and_support_15_45_and_auto() -> None:
    short_dir = prompts.build_highlight_prompt(
        transcript="[00:00:01,000 --> 00:00:05,000] test",
        num_clips=3,
        output_language="en",
        user_direction="Take the opening joke first",
        duration_preset="short",
    )
    assert "must run 30-60 seconds" in short_dir
    assert "60-120 seconds" not in short_dir

    p15 = prompts.build_highlight_prompt(
        transcript="[00:00:01,000 --> 00:00:05,000] test",
        num_clips=3,
        output_language="en",
        duration_preset="15_45",
    )
    assert "15-45 seconds" in p15

    pauto = prompts.build_highlight_prompt(
        transcript="[00:00:01,000 --> 00:00:05,000] test",
        num_clips=3,
        output_language="en",
        duration_preset="auto",
    )
    assert "15-180 seconds" in pauto


def test_srt_rolling_vtt_merge_updates_end_time_string() -> None:
    vtt = (
        "WEBVTT\n\n"
        "00:00:01.000 --> 00:00:02.000\nRolling line\n\n"
        "00:00:02.100 --> 00:00:05.000\nRolling line\n"
    )
    segs = srt_parser.parse_srt_text(vtt)
    assert len(segs) == 1
    assert segs[0]["end"] == pytest.approx(5.0)
    assert segs[0]["end_time"] == "00:00:05,000"


def test_clip_padding_never_exceeds_video_duration_and_preserves_highlight_id(tmp_path: Path) -> None:
    s, e = clip_processor.compute_padded_window(
        60.0, 60.0, padding_before=0.0, padding_after=2.0, video_duration=60.0
    )
    assert e <= 60.0
    assert s < e

    # Verify process_selected_highlights preserves highlight_id and honors per-clip options + explicit encoder
    sdir = tmp_path / "sess"
    sdir.mkdir()
    src = tmp_path / "local.mp4"
    src.write_bytes(b"\x00" * 2048)

    reframe_modes_seen: list[str] = []
    encoders_seen: list[str] = []

    def fake_acquire(_url, _s, _e, dest_path, **_kw):
        dest_path.write_bytes(b"\x00" * 2048)
        return dest_path

    def fake_reframe(_src, dst, **kw):
        reframe_modes_seen.append(kw["reframe_mode"])
        encoders_seen.append(kw["encoder"])
        Path(dst).write_bytes(b"\x00" * 2048)
        return {"output_path": str(dst), "encoder_used": kw["encoder"], "tracker_engine": kw["reframe_mode"]}

    def fake_comp(_src, dst, **kw):
        Path(dst).write_bytes(b"\x00" * 2048)
        return kw["encoder"]

    with mock.patch.object(clip_processor, "_acquire_clip_segment", side_effect=fake_acquire), \
         mock.patch.object(clip_processor, "reframe_video", side_effect=fake_reframe), \
         mock.patch.object(clip_processor, "composite_overlays_and_captions", side_effect=fake_comp), \
         mock.patch.object(clip_processor, "generate_clip_thumbnail", return_value=None), \
         mock.patch.object(clip_processor, "detect_gpu") as mock_detect_gpu:
        res = clip_processor.process_selected_highlights(
            session_dir=sdir,
            source_url=str(src),
            video_title="Demo",
            channel_name="Chan",
            video_duration=120.0,
            highlights=[
                {"id": "hl_1", "title": "Clip 1", "start_seconds": 10, "end_seconds": 30},
                {
                    "id": "hl_2",
                    "title": "Clip 10",
                    "start_seconds": 40,
                    "end_seconds": 60,
                    "options": {"reframe_mode": "center_blur"},
                },
            ],
            options={"reframe_mode": "face_tracking", "encoder": "h264_amf", "use_gpu": True, "hook_enabled": False},
        )

    mock_detect_gpu.assert_not_called()
    assert reframe_modes_seen == ["face_tracking", "center_blur"]
    assert encoders_seen == ["h264_amf", "h264_amf"]
    assert [c["highlight_id"] for c in res["rendered"]] == ["hl_1", "hl_2"]


def test_social_title_handles_malformed_json() -> None:
    fake_resp = mock.MagicMock()
    fake_resp.choices = [mock.MagicMock(message=mock.MagicMock(content="{not valid json at all}"))]
    fake_client = mock.MagicMock()
    fake_client.chat.completions.create.return_value = fake_resp

    with mock.patch.object(highlight_finder, "_make_client", return_value=fake_client):
        out = highlight_finder.generate_social_title(
            title="Fallback Title",
            hook_text="Fallback Hook",
            transcript_excerpt="Excerpt",
            base_url="https://api.openai.com/v1",
            api_key="sk-test",
            model="gpt-4o-mini",
        )
    assert out["social_title"] == "Fallback Title"
    assert out["social_caption"] == "Fallback Hook"


def test_ytdlp_double_dash_and_ffprobe_zero_avg_fps_and_delete_root_guard(tmp_path: Path) -> None:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / helpers.exe_name("yt-dlp")).write_bytes(b"fake")
    (bin_dir / helpers.exe_name("ffprobe")).write_bytes(b"fake")

    seen_cmd: list[str] = []

    def fake_ytdlp_run(cmd, env=None, timeout=None):
        seen_cmd.extend(cmd)
        return mock.MagicMock(
            returncode=0,
            stdout=json.dumps({"id": "-abc1234567", "title": "Dash ID", "duration": 60}),
            stderr="",
        )

    with mock.patch.object(subtitle_fetcher, "run_hidden", side_effect=fake_ytdlp_run):
        subtitle_fetcher.fetch_video_subtitles("-abc1234567", bin_dir=bin_dir)

    assert "--" in seen_cmd
    assert seen_cmd.index("--") < seen_cmd.index("-abc1234567")

    # ffprobe avg_frame_rate == "0/0" must fall back to r_frame_rate "24000/1001"
    fake_video = tmp_path / "sample.mkv"
    fake_video.write_bytes(b"fake")
    ffprobe_json = json.dumps(
        {
            "format": {"duration": "12.5"},
            "streams": [
                {
                    "codec_type": "video",
                    "width": 1280,
                    "height": 720,
                    "avg_frame_rate": "0/0",
                    "r_frame_rate": "24000/1001",
                }
            ],
        }
    )
    with mock.patch.object(
        video_processor, "run_hidden", return_value=mock.MagicMock(returncode=0, stdout=ffprobe_json)
    ):
        info = video_processor.probe_media_info(fake_video, bin_dir=bin_dir)
    assert info["fps"] == pytest.approx(24000 / 1001, rel=1e-3)

    # delete_clip / delete_session must reject paths outside sessions_root
    sessions_root = tmp_path / "sessions"
    sessions_root.mkdir()
    outside = tmp_path / "important_folder"
    outside.mkdir()
    (outside / "data.json").write_text("{}", encoding="utf-8")
    (outside / "session_data.json").write_text("{}", encoding="utf-8")

    assert session.delete_clip(outside, sessions_root=sessions_root) is False
    assert session.delete_session(outside, sessions_root=sessions_root) is False
    assert outside.is_dir()


def test_security_hardening_redos_fail_closed_containment_url_and_sanitizers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import time
    from larcclipper_core import (
        caption_generator,
        fonts,
        json3_parser,
        transcriber,
        youtube_studio,
    )

    # 1. ReDoS fix: 35 repeated non-speech terms with unclosed/non-matching suffix must finish in <100ms
    adversarial = "[" + " ".join(["music"] * 35) + " x]"
    t0 = time.perf_counter()
    assert transcriber._WHISPER_NON_SPEECH_RE.match(adversarial) is None
    assert transcriber._WHISPER_NON_SPEECH_INLINE_RE.sub("", adversarial) == adversarial
    assert json3_parser._BRACKETED_CUE_RE.match(adversarial) is None
    assert (time.perf_counter() - t0) < 0.1

    # 2. Fail-closed containment when sessions_root is omitted (None)
    monkeypatch.setenv("LARCCLIPPER_DATA_DIR", str(tmp_path / "appdata"))
    outside = tmp_path / "outside_clip"
    outside.mkdir()
    (outside / "data.json").write_text("{}", encoding="utf-8")
    (outside / "session_data.json").write_text("{}", encoding="utf-8")
    assert session.delete_clip(outside) is False
    assert session.delete_session(outside) is False
    assert outside.is_dir()

    # 3. Remote URL & subtitle lang & ASS font & Windows reserved filename sanitization
    assert helpers.validate_remote_media_url("https://youtu.be/dQw4w9WgXcQ").startswith("https://")
    assert helpers.validate_remote_media_url("-abc1234567") == "-abc1234567"
    for bad_url in (
        "file:///C:/Windows/win.ini",
        "http://127.0.0.1:8080/video.mp4",
        "http://169.254.169.254/latest/meta-data/",
        "http://localhost:3000/test",
        "--exec=calc.exe",
    ):
        with pytest.raises(ValueError):
            helpers.validate_remote_media_url(bad_url)

    assert helpers.validate_subtitle_lang("id") == "id"
    assert helpers.validate_subtitle_lang("en-US") == "en-US"
    with pytest.raises(ValueError):
        helpers.validate_subtitle_lang("en,-all,.*")

    safe_font = fonts.resolve_ass_font_name("Arial,12\nDialogue: 0,0:00:00.00")
    assert "," not in safe_font and "\n" not in safe_font
    assert "\\N" not in caption_generator.escape_ass_text("Line1\\NLine2\r\n")
    assert helpers.sanitize_filename("CON").lower() != "con"
    assert helpers.sanitize_filename("nul").lower() != "nul"

    # 4. YouTube channelId and avatarUrl validation
    assert youtube_studio._validate_channel_id("UC_1234abcd") == "UC_1234abcd"
    with pytest.raises(ValueError):
        youtube_studio._validate_channel_id("../evil/path")
    assert (
        youtube_studio._sanitize_avatar_url("https://yt3.ggpht.com/ytc/abc=s88")
        == "https://yt3.ggpht.com/ytc/abc=s88"
    )
    assert youtube_studio._sanitize_avatar_url("https://evil.example/a.png") == ""
    assert youtube_studio._sanitize_avatar_url("javascript:alert(1)") == ""
