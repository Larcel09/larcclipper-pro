"""TDD tests for Task 5: Tight-crop hook PNG, X/Y hook overlay, bundled SFX & TTS intro freeze sync."""

from __future__ import annotations

from pathlib import Path
from unittest import mock

import pytest
from PIL import Image

from larcclipper_core import clip_processor, helpers, hook_generator, sidecar, video_processor


def _setup_fake_bin(tmp_path: Path) -> Path:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    for tool in ("ffmpeg", "ffprobe", "yt-dlp", "deno"):
        (bin_dir / helpers.exe_name(tool)).write_bytes(b"fake-bin")
    return bin_dir


def test_hook_overlay_tight_crop_trims_horizontal_dead_space_and_scales(tmp_path: Path) -> None:
    small = hook_generator.generate_hook_overlay(
        "SHORT HOOK", tmp_path / "s.png", canvas_width=1080, font_scale=0.7, tight_crop=True
    )
    large = hook_generator.generate_hook_overlay(
        "SHORT HOOK", tmp_path / "l.png", canvas_width=1080, font_scale=1.4, tight_crop=True
    )
    full = hook_generator.generate_hook_overlay(
        "SHORT HOOK", tmp_path / "f.png", canvas_width=1080, font_scale=1.0, tight_crop=False
    )
    default_cropped = hook_generator.generate_hook_overlay(
        "SHORT HOOK", tmp_path / "d.png", canvas_width=1080
    )

    assert small is not None and large is not None and full is not None and default_cropped is not None
    w_s, h_s = Image.open(small).size
    w_l, h_l = Image.open(large).size
    w_f, _ = Image.open(full).size
    w_d, h_d = Image.open(default_cropped).size

    assert w_f == 1080
    assert w_d < 1080 and h_d % 2 == 0 and w_d % 2 == 0
    assert w_s < 1080 and w_l <= int(1080 * 0.92)
    assert w_s < w_l
    assert h_l > h_s and h_s % 2 == 0 and h_l % 2 == 0 and w_s % 2 == 0 and w_l % 2 == 0

    # Widened font_scale clamp (0.55..1.65) stays within safe bounds across styles
    tiny = hook_generator.generate_hook_overlay(
        "CLAMP TEST", tmp_path / "tiny.png", canvas_width=1080, font_scale=0.55, style="neon_pill"
    )
    huge = hook_generator.generate_hook_overlay(
        "CLAMP TEST WITH MORE WORDS TO WRAP",
        tmp_path / "huge.png",
        canvas_width=1080,
        font_scale=1.65,
        style="neon_pill",
    )
    assert tiny is not None and huge is not None
    w_tiny, h_tiny = Image.open(tiny).size
    w_huge, h_huge = Image.open(huge).size
    assert h_huge > h_tiny
    assert w_tiny % 2 == 0 and h_tiny % 2 == 0
    assert w_huge <= int(1080 * 0.92) and w_huge % 2 == 0 and h_huge % 2 == 0


def test_composite_filter_places_hook_xy_and_freezes_video_with_adelay_and_tts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bin_dir = _setup_fake_bin(tmp_path)
    src = tmp_path / "in.mp4"
    dst = tmp_path / "out.mp4"
    hook_png = tmp_path / "hook.png"
    tts_mp3 = tmp_path / "hook_tts.mp3"
    sfx_wav = tmp_path / "whoosh.wav"
    for p in (src, tts_mp3, sfx_wav):
        p.write_bytes(b"fake")
    Image.new("RGBA", (420, 120), (255, 255, 255, 255)).save(hook_png)

    captured_args: list[list[str]] = []

    def fake_fallback(_ffmpeg, args, _out, **kwargs):
        captured_args.append(list(args))
        return "libx264"

    monkeypatch.setattr(
        video_processor,
        "probe_media_info",
        lambda *_a, **_kw: {"width": 1080, "height": 1920, "duration": 12.0, "fps": 30.0, "has_audio": True},
    )
    monkeypatch.setattr(video_processor, "run_ffmpeg_with_fallback", fake_fallback)

    video_processor.composite_overlays_and_captions(
        src,
        dst,
        bin_dir=bin_dir,
        hook_png=hook_png,
        hook_duration=5.0,
        hook_pos_x=25.0,
        hook_pos_y=40.0,
        tts_audio_path=tts_mp3,
        tts_volume=1.15,
        intro_hold_seconds=6.25,
        sfx_path=sfx_wav,
        sfx_volume=0.6,
    )

    assert captured_args
    args = captured_args[0]
    assert str(tts_mp3) in args
    assert str(sfx_wav) in args
    fgraph = args[args.index("-filter_complex") + 1]

    tpad_expr = "[0:v]tpad=start_duration=6.250:start_mode=clone[vtpad]"
    overlay_expr = (
        "overlay='max(W*0.04,min(W-w-W*0.04,W*0.2500-w/2))':"
        "'max(H*0.02,min(H-h-H*0.02,H*0.4000))':shortest=0:eof_action=pass"
    )
    assert tpad_expr in fgraph
    assert overlay_expr in fgraph
    assert fgraph.index(tpad_expr) < fgraph.index(overlay_expr)
    # effective_hook_dur >= 6.25 + 0.4 = 6.65 -> fade out start >= 6.35
    assert "fade=t=out:st=6.35:d=0.30:alpha=1" in fgraph
    assert "[0:a]volume=1.000,adelay=6250:all=1,aresample=48000,aformat=channel_layouts=stereo[va]" in fgraph
    assert "aresample=48000,aformat=channel_layouts=stereo,volume=1.150[tts]" in fgraph
    assert "aresample=48000,aformat=channel_layouts=stereo,volume=0.600[sfx]" in fgraph
    assert "amix=inputs=3:duration=first:dropout_transition=0:normalize=0[aout]" in fgraph
    assert "[va][tts][sfx]amix=" in fgraph


def test_composite_tts_on_silent_video_creates_anullsrc_base_track(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bin_dir = _setup_fake_bin(tmp_path)
    src = tmp_path / "silent.mp4"
    dst = tmp_path / "out.mp4"
    tts_mp3 = tmp_path / "hook_tts.mp3"
    bgm_mp3 = tmp_path / "bgm.mp3"
    for p in (src, tts_mp3, bgm_mp3):
        p.write_bytes(b"fake")

    captured_args: list[list[str]] = []

    def fake_fallback(_ffmpeg, args, _out, **kwargs):
        captured_args.append(list(args))
        return "libx264"

    monkeypatch.setattr(
        video_processor,
        "probe_media_info",
        lambda *_a, **_kw: {"width": 1080, "height": 1920, "duration": 10.0, "fps": 30.0, "has_audio": False},
    )
    monkeypatch.setattr(video_processor, "run_ffmpeg_with_fallback", fake_fallback)

    video_processor.composite_overlays_and_captions(
        src,
        dst,
        bin_dir=bin_dir,
        tts_audio_path=tts_mp3,
        tts_volume=1.1,
        bgm_path=bgm_mp3,
        bgm_volume=0.25,
        bgm_fade=True,
        intro_hold_seconds=2.5,
    )

    fgraph = captured_args[0][captured_args[0].index("-filter_complex") + 1]
    assert "anullsrc=r=48000:cl=stereo,atrim=duration=12.500[va]" in fgraph
    assert "afade=t=out:st=10.50:d=2.0" in fgraph
    assert "[va][tts][bgm]amix=inputs=3:duration=first:dropout_transition=0:normalize=0[aout]" in fgraph

    # Silent video + TTS only (no BGM/SFX) must still anchor duration=first with [va] anullsrc
    captured_args.clear()
    video_processor.composite_overlays_and_captions(
        src,
        dst,
        bin_dir=bin_dir,
        tts_audio_path=tts_mp3,
        tts_volume=1.1,
        intro_hold_seconds=2.5,
    )
    fgraph_solo = captured_args[0][captured_args[0].index("-filter_complex") + 1]
    assert "anullsrc=r=48000:cl=stereo,atrim=duration=12.500[va]" in fgraph_solo
    assert "[va][tts]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[aout]" in fgraph_solo


def test_clip_processor_shifts_ass_captions_by_intro_hold_and_fails_loudly_on_tts_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bin_dir = _setup_fake_bin(tmp_path)
    src = tmp_path / "src.mp4"
    src.write_bytes(b"\x00" * 2048)

    def fake_acquire(_url, _s, _e, dest_path, **_kw):
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        dest_path.write_bytes(b"\x00" * 2048)
        return dest_path

    def fake_reframe(_src, dst, **kw):
        Path(dst).write_bytes(b"\x00" * 2048)
        return {
            "output_path": str(dst),
            "encoder_used": "libx264",
            "tracker_engine": "center_blur",
            "width": 1080,
            "height": 1920,
        }

    ass_calls: list[dict] = []
    hook_calls: list[dict] = []
    comp_calls: list[dict] = []
    tts_calls: list[dict] = []

    def fake_ass(_words, out_ass, **kw):
        ass_calls.append(dict(kw))
        Path(out_ass).write_text("[Script Info]\n", encoding="utf-8")
        return Path(out_ass)

    def fake_hook(text, out_png, **kw):
        hook_calls.append({"text": text, **kw})
        Path(out_png).write_bytes(b"\x89PNG\r\n\x1a\n")
        return Path(out_png)

    def fake_comp(_src, dst, **kw):
        comp_calls.append(dict(kw))
        Path(dst).write_bytes(b"\x00" * 4096)
        return "libx264"

    def fake_tts(text, out_path, **kw):
        tts_calls.append({"text": text, "out_path": Path(out_path), **kw})
        Path(out_path).write_bytes(b"ID3" + b"\x00" * 512)
        return Path(out_path)

    monkeypatch.setattr(clip_processor, "_acquire_clip_segment", fake_acquire)
    monkeypatch.setattr(clip_processor, "reframe_video", fake_reframe)
    monkeypatch.setattr(clip_processor, "generate_ass_captions", fake_ass)
    monkeypatch.setattr(clip_processor, "generate_hook_overlay", fake_hook)
    monkeypatch.setattr(clip_processor, "composite_overlays_and_captions", fake_comp)
    monkeypatch.setattr(clip_processor, "generate_clip_thumbnail", lambda *_a, **_kw: None)
    monkeypatch.setattr(
        clip_processor,
        "probe_media_info",
        lambda *_a, **_kw: {"width": 0, "height": 0, "duration": 2.0, "fps": 0.0, "has_audio": True},
    )

    # Case A: TTS succeeds (2.0s -> intro_hold=2.25s), bundled SFX, empty hook_tts_voice, ElevenLabs key
    sdir_a = tmp_path / "sess_a"
    sdir_a.mkdir()
    monkeypatch.setattr(clip_processor, "synthesize_hook_tts", fake_tts)
    res_a = clip_processor.process_selected_highlights(
        session_dir=sdir_a,
        source_url=str(src),
        video_title="Demo",
        channel_name="Chan",
        video_duration=120.0,
        highlights=[{"id": "h1", "title": "First Clip", "hook_text": "Watch this!", "start_seconds": 10.0, "end_seconds": 25.0}],
        words=[{"word": "Hello", "start": 11.0, "end": 12.0}],
        options={
            "use_gpu": False,
            "reframe_mode": "center_blur",
            "padding_before": 0.0,
            "padding_after": 0.0,
            "sync_offset": 0.1,
            "hook_scale": 125.0,
            "hook_pos_x": 30.0,
            "hook_pos_y": 20.0,
            "hook_sfx_preset": "whoosh",
            "hook_tts_enabled": True,
            "hook_tts_provider": "elevenlabs",
            "hook_tts_voice": "",
            "hook_tts_rate": 112,
            "hook_tts_volume": 1.2,
        },
        bin_dir=bin_dir,
        elevenlabs_api_key="el_secret_123",
    )

    assert len(res_a["rendered"]) == 1 and not res_a["failed"]
    assert len(tts_calls) == 1
    assert tts_calls[0]["provider"] == "elevenlabs"
    assert tts_calls[0]["voice"] == ""
    assert tts_calls[0]["rate_pct"] == 112
    assert tts_calls[0]["elevenlabs_api_key"] == "el_secret_123"

    assert ass_calls[0]["sync_offset"] == pytest.approx(2.35)
    assert hook_calls[0]["font_scale"] == pytest.approx(1.25)
    assert hook_calls[0]["tight_crop"] is True
    assert comp_calls[0]["intro_hold_seconds"] == pytest.approx(2.25)
    assert comp_calls[0]["hook_pos_x"] == pytest.approx(30.0)
    assert comp_calls[0]["hook_pos_y"] == pytest.approx(20.0)
    assert Path(comp_calls[0]["sfx_path"]).name == "whoosh.wav"
    assert comp_calls[0]["sfx_volume"] == pytest.approx(0.55)
    assert Path(comp_calls[0]["tts_audio_path"]).name == "hook_tts.mp3"
    assert comp_calls[0]["tts_volume"] == pytest.approx(1.2)
    assert res_a["rendered"][0]["duration_seconds"] == pytest.approx(17.25)

    # Case B: TTS raises RuntimeError -> clip must fail loudly (never silently skip TTS)
    sdir_b = tmp_path / "sess_b"
    sdir_b.mkdir()

    def failing_tts(*_a, **_kw):
        raise RuntimeError("Edge TTS offline")

    monkeypatch.setattr(clip_processor, "synthesize_hook_tts", failing_tts)
    res_b = clip_processor.process_selected_highlights(
        session_dir=sdir_b,
        source_url=str(src),
        video_title="Demo",
        channel_name="Chan",
        video_duration=120.0,
        highlights=[{"id": "h1", "title": "Fail Clip", "hook_text": "Watch this!", "start_seconds": 10.0, "end_seconds": 25.0}],
        options={"use_gpu": False, "reframe_mode": "center_blur", "hook_tts_enabled": True},
        bin_dir=bin_dir,
    )
    assert not res_b["rendered"]
    assert len(res_b["failed"]) == 1
    assert "Edge TTS offline" in res_b["failed"][0]["error"]

    # Case B2: Probed TTS duration <= 0.05 raises actionable error
    sdir_b2 = tmp_path / "sess_b2"
    sdir_b2.mkdir()
    monkeypatch.setattr(clip_processor, "synthesize_hook_tts", fake_tts)
    monkeypatch.setattr(
        clip_processor,
        "probe_media_info",
        lambda *_a, **_kw: {"width": 0, "height": 0, "duration": 0.0, "fps": 0.0, "has_audio": False},
    )
    res_b2 = clip_processor.process_selected_highlights(
        session_dir=sdir_b2,
        source_url=str(src),
        video_title="Demo",
        channel_name="Chan",
        video_duration=120.0,
        highlights=[{"id": "h1", "title": "Zero Dur Clip", "hook_text": "Watch this!", "start_seconds": 10.0, "end_seconds": 25.0}],
        options={"use_gpu": False, "reframe_mode": "center_blur", "hook_tts_enabled": True},
        bin_dir=bin_dir,
    )
    assert not res_b2["rendered"]
    assert len(res_b2["failed"]) == 1
    assert "duration" in res_b2["failed"][0]["error"].lower()

    # Case C: Disabled TTS unlinks stale hook_tts.mp3, and empty hook_txt does not crash
    stale_dir = Path(res_a["rendered"][0]["clip_dir"])
    stale_tts = stale_dir / "hook_tts.mp3"
    assert stale_tts.is_file()
    comp_calls.clear()
    res_c = clip_processor.process_selected_highlights(
        session_dir=sdir_a,
        source_url=str(src),
        video_title="Demo",
        channel_name="Chan",
        video_duration=120.0,
        highlights=[{"id": "h1", "title": "First Clip", "hook_text": "Watch this!", "start_seconds": 10.0, "end_seconds": 25.0}],
        options={
            "use_gpu": False,
            "reframe_mode": "center_blur",
            "hook_tts_enabled": False,
            "force_rerender": True,
        },
        bin_dir=bin_dir,
    )
    assert len(res_c["rendered"]) == 1
    assert not stale_tts.exists()
    assert comp_calls[0]["tts_audio_path"] is None
    assert comp_calls[0]["intro_hold_seconds"] == 0.0

    # Empty hook_txt (whitespace title + empty hook_text) when hook_tts_enabled=True skips TTS cleanly
    sdir_empty = tmp_path / "sess_empty"
    sdir_empty.mkdir()
    tts_calls.clear()
    comp_calls.clear()
    res_empty = clip_processor.process_selected_highlights(
        session_dir=sdir_empty,
        source_url=str(src),
        video_title="Demo",
        channel_name="Chan",
        video_duration=120.0,
        highlights=[{"id": "h1", "title": "   ", "hook_text": "", "start_seconds": 10.0, "end_seconds": 25.0}],
        options={"use_gpu": False, "reframe_mode": "center_blur", "hook_tts_enabled": True},
        bin_dir=bin_dir,
    )
    assert len(res_empty["rendered"]) == 1 and not res_empty["failed"]
    assert tts_calls == []
    assert comp_calls[0]["tts_audio_path"] is None

    # Sidecar forwards elevenlabs_api_key into process_selected_highlights
    forwarded_keys: list[str | None] = []

    def spy_process(**kwargs):
        forwarded_keys.append(kwargs.get("elevenlabs_api_key"))
        return {"rendered": [], "failed": [], "merged": None, "total_requested": 0, "total_completed": 0}

    monkeypatch.setattr(clip_processor, "process_selected_highlights", spy_process)
    sidecar.dispatch_command(
        "process_selected_highlights",
        {
            "session_dir": str(sdir_a),
            "sessions_dir": str(tmp_path),
            "highlights": [],
            "elevenlabs_api_key": "el_sidecar_999",
        },
    )
    assert forwarded_keys == ["el_sidecar_999"]


def test_render_fingerprint_changes_for_every_v050_style_option() -> None:
    base = {
        "caption_font_size": 76,
        "hook_scale": 100.0,
        "hook_pos_x": 50.0,
        "hook_pos_y": 8.0,
        "hook_sfx_preset": "none",
        "hook_tts_enabled": False,
        "hook_tts_provider": "edge",
        "hook_tts_voice": "id-ID-GadisNeural",
        "hook_tts_rate": 105,
        "hook_tts_volume": 1.1,
    }
    base_fp = clip_processor.compute_render_fingerprint(5.0, 25.0, base, hook_text="Hook!")
    assert len(base_fp) == 64

    mutations = {
        "caption_font_size": 64,
        "hook_scale": 120.0,
        "hook_pos_x": 35.0,
        "hook_pos_y": 18.0,
        "hook_sfx_preset": "whoosh",
        "hook_tts_enabled": True,
        "hook_tts_provider": "elevenlabs",
        "hook_tts_voice": "en-US-AriaNeural",
        "hook_tts_rate": 115,
        "hook_tts_volume": 1.25,
    }
    for key, new_val in mutations.items():
        mutated = {**base, key: new_val}
        fp = clip_processor.compute_render_fingerprint(5.0, 25.0, mutated, hook_text="Hook!")
        assert len(fp) == 64
        assert fp != base_fp, f"Fingerprint did not change when toggling {key}"
