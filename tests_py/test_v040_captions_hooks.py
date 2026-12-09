"""TDD tests for Task 5: Bundled OFL fonts, zero-overflow ASS captions, 6 hook styles, fades & credit templates."""

from __future__ import annotations

import re
from pathlib import Path
from unittest import mock

import pytest
from PIL import Image, ImageChops, ImageFont

from larcclipper_core import (
    caption_generator,
    fonts,
    helpers,
    hook_generator,
    video_processor,
    watermark,
)


def test_bundled_fonts_resolve_and_sidecar_spec_includes_assets_fonts() -> None:
    fonts_dir = fonts.get_bundled_fonts_dir()
    assert fonts_dir is not None and fonts_dir.is_dir()

    bundled = fonts.list_bundled_fonts()
    filenames = {item["filename"] for item in bundled}
    expected_files = {
        "PlusJakartaSans-ExtraBold.ttf",
        "Montserrat-Black.ttf",
        "Anton-Regular.ttf",
        "BebasNeue-Regular.ttf",
        "Inter-Bold.ttf",
    }
    assert expected_files.issubset(filenames)

    for item in bundled:
        fpath = Path(item["path"])
        assert fpath.is_file()
        assert fpath.stat().st_size > 20_480
        loaded = ImageFont.truetype(str(fpath), size=48)
        assert loaded is not None

    anton = fonts.resolve_font_path("Anton")
    assert anton is not None and anton.name == "Anton-Regular.ttf" and anton.is_file()
    pjs = fonts.resolve_font_path("Plus Jakarta Sans")
    assert pjs is not None and pjs.name == "PlusJakartaSans-ExtraBold.ttf"
    mont = fonts.resolve_font_path("Montserrat")
    assert mont is not None and mont.name == "Montserrat-Black.ttf"
    bebas = fonts.resolve_font_path("Bebas Neue")
    assert bebas is not None and bebas.name == "BebasNeue-Regular.ttf"
    inter = fonts.resolve_font_path("Inter")
    assert inter is not None and inter.name == "Inter-Bold.ttf"

    spec_text = (Path(__file__).resolve().parents[1] / "packaging" / "sidecar.spec").read_text(
        encoding="utf-8"
    )
    assert "assets/fonts" in spec_text or "assets', 'fonts'" in spec_text or 'assets" / "fonts"' in spec_text


def test_bundled_fonts_dir_honors_pyinstaller_meipass(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    meipass = tmp_path / "frozen_bundle"
    fdir = meipass / "assets" / "fonts"
    fdir.mkdir(parents=True)
    (fdir / "Anton-Regular.ttf").write_bytes(b"\x00" * 32)
    monkeypatch.setattr(fonts.sys, "_MEIPASS", str(meipass), raising=False)
    assert fonts.get_bundled_fonts_dir() == fdir
    assert fonts.resolve_font_path("Anton") == fdir / "Anton-Regular.ttf"


def _extract_style_field(ass_text: str, style_name: str, field_name: str) -> str:
    fmt_line = next(ln for ln in ass_text.splitlines() if ln.startswith("Format: Name,"))
    cols = [c.strip() for c in fmt_line.split(":", 1)[1].split(",")]
    idx = cols.index(field_name)
    style_line = next(ln for ln in ass_text.splitlines() if ln.startswith(f"Style: {style_name},"))
    vals = style_line.split(":", 1)[1].split(",")
    return vals[idx].strip()


def test_ass_captions_never_overflow_frame_and_honor_exact_caption_pos_y(tmp_path: Path) -> None:
    words = [
        {"word": "[Musik]", "start": 0.0, "end": 0.3},
        {"word": "INVESTMENT-NYA", "start": 0.4, "end": 0.8},
        {"word": "BERHASIL", "start": 0.85, "end": 1.2},
        {"word": "YANG", "start": 1.25, "end": 1.5},
        {"word": "LUAR", "start": 1.55, "end": 1.85},
        {"word": "BIASA", "start": 1.9, "end": 2.3},
        {"word": "[Tepuk tangan]", "start": 2.35, "end": 2.7},
        {"word": "SUPERCALIFRAGILISTICEXPIALIDOCIOUS", "start": 3.2, "end": 4.0},
    ]

    ass_68 = caption_generator.generate_ass_captions(
        words,
        tmp_path / "cap_68.ass",
        play_res_x=1080,
        play_res_y=1920,
        style_name="viral_pop",
        caption_pos_y=68.0,
    )
    content = ass_68.read_text(encoding="utf-8")

    assert "WrapStyle: 0" in content
    assert "WrapStyle: 2" not in content
    margin_l = int(_extract_style_field(content, "Default", "MarginL"))
    margin_r = int(_extract_style_field(content, "Default", "MarginR"))
    assert margin_l >= 80
    assert margin_r >= 80

    # Non-speech markers must be stripped completely
    assert "MUSIK" not in content.upper()
    assert "TEPUK" not in content.upper()

    # Check phrase splitting + ultra-long token horizontal scaling safeguard
    dialogues = [ln for ln in content.splitlines() if ln.startswith("Dialogue:")]
    assert dialogues
    for d in dialogues:
        payload = d.split(",", 9)[-1]
        plain = re.sub(r"\{[^}]*\}", "", payload).strip()
        if "SUPERCALIFRAGILISTICEXPIALIDOCIOUS" in plain:
            # Ultra-long single token must receive explicit horizontal shrink \fscx<pct> (< 100)
            m_scale = re.search(r"\\fscx(\d+)", payload)
            assert m_scale is not None and int(m_scale.group(1)) < 100
        else:
            # Normal phrases must split cleanly so no line overflows horizontal frame width
            assert len(plain) <= 22

    # Continuous caption_pos_y -> calibrated Alignment=2 + distinct monotonic MarginV
    ass_82 = caption_generator.generate_ass_captions(
        words, tmp_path / "cap_82.ass", style_name="viral_pop", caption_pos_y=82.0
    ).read_text(encoding="utf-8")
    ass_26 = caption_generator.generate_ass_captions(
        words, tmp_path / "cap_26.ass", style_name="viral_pop", caption_pos_y=26.0
    ).read_text(encoding="utf-8")

    assert _extract_style_field(ass_82, "Default", "Alignment") == "2"
    assert _extract_style_field(content, "Default", "Alignment") == "2"
    assert _extract_style_field(ass_26, "Default", "Alignment") == "2"

    mv_82 = int(_extract_style_field(ass_82, "Default", "MarginV"))
    mv_68 = int(_extract_style_field(content, "Default", "MarginV"))
    mv_26 = int(_extract_style_field(ass_26, "Default", "MarginV"))
    assert mv_82 < mv_68 < mv_26

    # Sync offset, title case, auto_emoji (even when keyword is not last word), one_line_strict
    ass_extra = caption_generator.generate_ass_captions(
        [{"word": "investment", "start": 1.0, "end": 1.5}, {"word": "oke", "start": 1.6, "end": 2.0}],
        tmp_path / "cap_extra.ass",
        style_name="viral_pop",
        caption_case="title",
        sync_offset=0.5,
        auto_emoji=True,
        one_line_strict=True,
    ).read_text(encoding="utf-8")
    assert "0:00:01.50" in ass_extra
    assert "Investment" in ass_extra
    assert "💰" in ass_extra


def test_ass_presets_emit_distinct_animations_and_dual_layer_effects(tmp_path: Path) -> None:
    sample_words = [
        {"word": "This", "start": 0.1, "end": 0.4},
        {"word": "clip", "start": 0.45, "end": 0.8},
        {"word": "pops", "start": 0.85, "end": 1.25},
    ]
    canonical_presets = [
        "viral_pop",
        "box_highlight",
        "beast_punch",
        "neon_glow",
        "fire_karaoke",
        "golden_luxury",
        "clean_minimal",
        "gaming_arcade",
    ]
    legacy_aliases = ["hormozi", "mrbeast", "karaoke", "minimal", "neon", "classic"]

    for name in canonical_presets + legacy_aliases:
        assert name in caption_generator.CAPTION_PRESETS
        p = caption_generator.generate_ass_captions(
            sample_words, tmp_path / f"{name}.ass", style_name=name
        )
        assert p.is_file() and p.stat().st_size > 100

    box_txt = (tmp_path / "box_highlight.ass").read_text(encoding="utf-8")
    assert "Style: PillBox," in box_txt
    assert _extract_style_field(box_txt, "PillBox", "BorderStyle") == "3"
    assert "Dialogue: 0," in box_txt and ",PillBox," in box_txt
    assert "Dialogue: 1," in box_txt and ",Default," in box_txt
    box_l0 = next(ln for ln in box_txt.splitlines() if ln.startswith("Dialogue: 0,"))
    assert "{\\r}" in box_l0
    assert "{\\1a&HFF&\\3a&HFF&\\4a&HFF&\\bord0\\shad0\\fscx100\\fscy100} {\\r}" in box_l0

    neon_txt = (tmp_path / "neon_glow.ass").read_text(encoding="utf-8")
    assert "Style: GlowBloom," in neon_txt
    assert "Dialogue: 0," in neon_txt and "\\blur" in neon_txt
    assert "Dialogue: 1," in neon_txt and ",Default," in neon_txt
    neon_l0 = next(ln for ln in neon_txt.splitlines() if ln.startswith("Dialogue: 0,"))
    assert "THIS{\\r} " in neon_l0

    # Verify Layer 0 resets scale after ultra-long fitted tokens & auto_emoji, and highlight_keywords works on neon_glow
    kw_neon_txt = caption_generator.generate_ass_captions(
        [
            {"word": "big", "start": 0.1, "end": 0.4},
            {"word": "investment", "start": 0.45, "end": 0.9},
            {"word": "SUPERCALIFRAGILISTICEXPIALIDOCIOUS", "start": 1.0, "end": 1.6},
        ],
        tmp_path / "neon_kw.ass",
        style_name="neon_glow",
        highlight_keywords=True,
        auto_emoji=True,
    ).read_text(encoding="utf-8")
    kw_l1_first = next(ln for ln in kw_neon_txt.splitlines() if ln.startswith("Dialogue: 1,"))
    assert "\\c&H008AE6FD" in kw_l1_first and "INVESTMENT" in kw_l1_first
    assert any("{\\r}" in ln for ln in kw_neon_txt.splitlines() if ln.startswith("Dialogue: 0,") and "SUPERCALIFRAGILISTICEXPIALIDOCIOUS" in ln)

    viral_txt = (tmp_path / "viral_pop.ass").read_text(encoding="utf-8")
    beast_txt = (tmp_path / "beast_punch.ass").read_text(encoding="utf-8")
    assert "\\t(0," in viral_txt and "\\fscx114\\fscy114" in viral_txt
    assert "\\t(0," in beast_txt and "\\fscx116\\fscy116" in beast_txt

    minimal_txt = (tmp_path / "clean_minimal.ass").read_text(encoding="utf-8")
    assert _extract_style_field(minimal_txt, "Default", "Fontname") == "Inter"
    assert _extract_style_field(minimal_txt, "Default", "BorderStyle") == "3"
    assert "THIS" not in minimal_txt and "This" in minimal_txt


def test_all_six_redesigned_hook_styles_render_within_safe_bounds(tmp_path: Path) -> None:
    styles = [
        "bold_headline",
        "highlight_tape",
        "glass_dark",
        "breaking_banner",
        "neon_pill",
        "clean_outline",
    ]
    for s in styles:
        assert s in hook_generator.HOOK_STYLES
    for alias in ("viral_box", "clean_card", "minimal_bold"):
        assert alias in hook_generator.HOOK_STYLES

    long_title = "He lost everything in 2024 then rebuilt a million-dollar studio again!"
    canvas_w = 1080
    safe_margin_px = int(canvas_w * 0.07)
    raw_signatures: set[bytes] = set()

    for s in styles:
        out = hook_generator.generate_hook_overlay(
            long_title,
            tmp_path / f"hook_{s}.png",
            canvas_width=canvas_w,
            style=s,
            tight_crop=False,
        )
        assert out is not None and out.is_file()
        img = Image.open(out)
        assert img.mode == "RGBA"
        assert img.width == canvas_w
        assert img.height >= 80

        alpha = img.getchannel("A")
        # Strictly transparent margins >= 7% on left and right edges
        left_strip = alpha.crop((0, 0, safe_margin_px, img.height))
        right_strip = alpha.crop((canvas_w - safe_margin_px, 0, canvas_w, img.height))
        assert left_strip.getextrema()[1] == 0, f"{s}: leaked non-transparent pixels into left 7% margin"
        assert right_strip.getextrema()[1] == 0, f"{s}: leaked non-transparent pixels into right 7% margin"

        # Center area must contain visible rendered content
        center_bbox = alpha.getbbox()
        assert center_bbox is not None
        assert (center_bbox[2] - center_bbox[0]) > canvas_w * 0.35

        raw_signatures.add(img.resize((64, 32)).tobytes())

    # Every redesigned hook style must look visually distinct
    assert len(raw_signatures) == len(styles)

    # Regression for breaking_banner on narrow canvas + font_scale=0.6 (fs_1x <= 20) + custom text_color / light bg
    narrow_w = 480
    long_narrow = "This extremely long narrow-canvas breaking banner test must never clip bottom!"
    narrow_default = hook_generator.generate_hook_overlay(
        long_narrow,
        tmp_path / "narrow_default.png",
        canvas_width=narrow_w,
        style="breaking_banner",
        font_scale=0.6,
        tight_crop=False,
    )
    narrow_yellow = hook_generator.generate_hook_overlay(
        long_narrow,
        tmp_path / "narrow_yellow.png",
        canvas_width=narrow_w,
        style="breaking_banner",
        font_scale=0.6,
        text_color="#FACC15",
        tight_crop=False,
    )
    narrow_light_bg = hook_generator.generate_hook_overlay(
        long_narrow,
        tmp_path / "narrow_light.png",
        canvas_width=narrow_w,
        style="breaking_banner",
        font_scale=0.6,
        bg_color="#F8FAFC",
        tight_crop=False,
    )
    assert narrow_default and narrow_yellow and narrow_light_bg
    im_def = Image.open(narrow_default)
    im_yel = Image.open(narrow_yellow)
    im_lgt = Image.open(narrow_light_bg)
    assert im_def.width == narrow_w
    # Verify bottom card border and drop-shadow margin remain cleanly intact below text
    assert im_def.getchannel("A").crop((0, im_def.height - 2, narrow_w, im_def.height)).getextrema()[1] == 0
    # Verify rendered glyph bounding box fits strictly inside card body without clipping bottom
    glyph_diff = ImageChops.difference(im_def.convert("RGB"), im_yel.convert("RGB")).getbbox()
    assert glyph_diff is not None
    assert glyph_diff[3] <= im_def.height - 34
    assert im_def.tobytes() != im_lgt.tobytes()


def test_composite_escapes_ass_and_fontsdir_with_windows_apostrophes_and_fades_hook(
    tmp_path: Path,
) -> None:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / helpers.exe_name("ffmpeg")).write_bytes(b"fake")

    tricky_dir = tmp_path / "O'Connor's Clips"
    tricky_fonts = tricky_dir / "Fonts"
    tricky_dir.mkdir(parents=True)
    tricky_fonts.mkdir(parents=True)

    src = tmp_path / "in.mp4"
    src.write_bytes(b"fake")
    dst = tmp_path / "out.mp4"
    ass_path = tricky_dir / "captions.ass"
    ass_path.write_text("[Script Info]\n", encoding="utf-8")
    hook_png = tricky_dir / "hook.png"
    Image.new("RGBA", (1080, 180), (255, 255, 255, 255)).save(hook_png)

    captured_args: list[list[str]] = []

    def fake_fallback(_ffmpeg, args, _out, **kwargs):
        captured_args.append(list(args))
        return "libx264"

    with mock.patch.object(
        video_processor,
        "probe_media_info",
        return_value={"width": 1080, "height": 1920, "duration": 20.0, "fps": 30.0, "has_audio": False},
    ), mock.patch.object(
        video_processor, "get_bundled_fonts_dir", return_value=tricky_fonts
    ), mock.patch.object(
        video_processor, "run_ffmpeg_with_fallback", side_effect=fake_fallback
    ):
        video_processor.composite_overlays_and_captions(
            src,
            dst,
            bin_dir=bin_dir,
            ass_path=ass_path,
            hook_png=hook_png,
            hook_duration=3.5,
        )

    assert captured_args
    args = captured_args[0]
    assert "-loop" in args and "1" in args
    fgraph = args[args.index("-filter_complex") + 1]

    assert "fade=t=in:st=0:d=0.22:alpha=1" in fgraph
    assert "fade=t=out:st=3.20:d=0.30:alpha=1" in fgraph
    assert (
        "overlay='max(W*0.04,min(W-w-W*0.04,W*0.5000-w/2))':"
        "'max(H*0.02,min(H-h-H*0.02,H*0.0800))':shortest=0:eof_action=pass"
    ) in fgraph

    expected_ass = caption_generator.escape_ffmpeg_filter_path(ass_path)
    expected_fonts = caption_generator.escape_ffmpeg_filter_path(tricky_fonts)
    assert f"ass='{expected_ass}':fontsdir='{expected_fonts}'" in fgraph
    assert expected_ass.count(r"'\\\''") == 2
    assert expected_fonts.count(r"'\\\''") == 2

    # Pure FFmpeg two-pass av_get_token parity check (graphparser -> av_opt_set_from_string)
    def _av_get_token(buf: str, term: str) -> tuple[str, str]:
        out: list[str] = []
        i = 0
        n = len(buf)
        while i < n and buf[i] not in term:
            c = buf[i]
            i += 1
            if c == "\\" and i < n:
                out.append(buf[i])
                i += 1
            elif c == "'":
                while i < n and buf[i] != "'":
                    out.append(buf[i])
                    i += 1
                if i < n:
                    i += 1
            else:
                out.append(c)
        return "".join(out), buf[i:]

    ass_segment = fgraph[fgraph.index("ass=") :]
    filt_name, after_eq = _av_get_token(ass_segment, "=,;[\n")
    assert filt_name == "ass" and after_eq.startswith("=")
    pass1_opts, pass1_tail = _av_get_token(after_eq[1:], "[],;\n")
    assert pass1_tail == "[vsub]"

    parsed_ass_val, after_ass = _av_get_token(pass1_opts, ":")
    assert after_ass.startswith(":")
    opt_key, after_opt_eq = _av_get_token(after_ass[1:], "=")
    assert opt_key == "fontsdir" and after_opt_eq.startswith("=")
    parsed_fonts_val, rem = _av_get_token(after_opt_eq[1:], ":")
    assert rem == ""
    assert parsed_ass_val == ass_path.resolve().as_posix()
    assert parsed_fonts_val == tricky_fonts.resolve().as_posix()


def test_credit_template_substitutes_channel_and_title() -> None:
    assert watermark.resolve_credit_text("Source: {channel}", "Podcast ID") == "Source: Podcast ID"
    assert watermark.resolve_credit_text("Source: {channel}", "") == ""
    assert watermark.resolve_credit_text("Clip: {title} — {channel}", "Ch", "Ep 1") == "Clip: Ep 1 — Ch"
    assert watermark.resolve_credit_text("From {title}", "", "") == ""
    assert watermark.resolve_credit_text("@LarcClipper", "") == "@LarcClipper"
