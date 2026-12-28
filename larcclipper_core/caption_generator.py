"""Word-level animated ASS subtitle generator with 8 studio presets and zero-overflow layout."""

from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .fonts import resolve_ass_font_name, resolve_font_path
from .helpers import format_ass_timestamp
from .json3_parser import clean_non_speech_words

_REF_HEIGHT = 1920

# Font-specific width ratios (approximate average glyph advance / em-height)
_FONT_CHAR_FACTORS: Dict[str, Tuple[float, float]] = {
    "anton": (0.45, 0.40),
    "bebas neue": (0.44, 0.40),
    "montserrat": (0.62, 0.54),
    "montserrat black": (0.62, 0.54),
    "plus jakarta sans": (0.60, 0.53),
    "plus jakarta sans extrabold": (0.60, 0.53),
    "inter": (0.55, 0.48),
}

_EMOJI_KEYWORDS: Tuple[Tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"^(?:money|cash|rich|dollar|profit|invest\w*|saham|uang|duit|cuan|kaya|modal|gaji|bisnis|crypto|bitcoin)$", re.I), "💰"),
    (re.compile(r"^(?:fire|viral|crazy|insane|epic|lit|gila|pecah|mantap|keren|meledak|panas|heboh)$", re.I), "🔥"),
    (re.compile(r"^(?:win\w*|won|champion|success\w*|menang|sukses|berhasil|juara|terbaik|hebat)$", re.I), "🏆"),
    (re.compile(r"^(?:secret\w*|truth|fact\w*|rahasia|fakta|jujur|ternyata)$", re.I), "🤫"),
    (re.compile(r"^(?:danger|warning|fail\w*|lost|broke|scam|bahaya|awas|gagal|rugi|bangkrut|parah|hancur)$", re.I), "⚠️"),
    (re.compile(r"^(?:brain|think\w*|idea\w*|smart|mind|strateg\w*|otak|pikir|ide|cerdas|pintar)$", re.I), "🧠"),
    (re.compile(r"^(?:rocket|grow\w*|fast|speed|naik|cepat|melesat|terbang)$", re.I), "🚀"),
    (re.compile(r"^(?:love|heart|cinta|sayang|suka)$", re.I), "❤️"),
    (re.compile(r"^(?:laugh\w*|funny|lol|haha\w*|lucu|ketawa|ngakak)$", re.I), "😂"),
    (re.compile(r"^(?:shock\w*|wtf|omg|kaget|serius|astaga)$", re.I), "😱"),
    (re.compile(r"^(?:time|clock|wait|jam|waktu|detik|menit)$", re.I), "⏱️"),
)

_BASE_PRESETS: Dict[str, Dict[str, Any]] = {
    "viral_pop": {
        "label": "Hormozi Pop",
        "font": "Montserrat",
        "font_size": 76,
        "primary": "#FFFFFF",
        "highlight": "#FACC15",
        "outline": "#000000",
        "outline_width": 6,
        "shadow": 3,
        "spacing": 1,
        "border_style": 1,
        "uppercase": True,
        "words_per_line": 3,
        "effect": "pop",
        "pop_peak": 114,
        "pop_settle": 104,
    },
    "box_highlight": {
        "label": "Submagic Active Pill",
        "font": "Plus Jakarta Sans",
        "font_size": 72,
        "primary": "#FFFFFF",
        "highlight": "#FACC15",
        "outline": "#0B0D12",
        "outline_width": 5,
        "shadow": 2,
        "spacing": 1,
        "border_style": 1,
        "uppercase": True,
        "words_per_line": 3,
        "effect": "pill_2layer",
        "pop_peak": 106,
        "pop_settle": 103,
    },
    "beast_punch": {
        "label": "Beast Punch",
        "font": "Anton",
        "font_size": 84,
        "primary": "#FFFFFF",
        "highlight": "#4ADE80",
        "outline": "#000000",
        "outline_width": 8,
        "shadow": 4,
        "spacing": 1,
        "border_style": 1,
        "uppercase": True,
        "words_per_line": 2,
        "effect": "pop",
        "pop_peak": 116,
        "pop_settle": 106,
    },
    "neon_glow": {
        "label": "Cyber Neon",
        "font": "Plus Jakarta Sans",
        "font_size": 74,
        "primary": "#F8FAFC",
        "highlight": "#38BDF8",
        "glow": "#C084FC",
        "outline": "#0F172A",
        "outline_width": 4,
        "shadow": 0,
        "spacing": 1,
        "border_style": 1,
        "uppercase": True,
        "words_per_line": 3,
        "effect": "neon_2layer",
        "pop_peak": 110,
        "pop_settle": 103,
    },
    "fire_karaoke": {
        "label": "Fire Karaoke",
        "font": "Montserrat",
        "font_size": 72,
        "primary": "#F8FAFC",
        "highlight": "#FB7185",
        "spoken": "#FACC15",
        "outline": "#12090D",
        "outline_width": 6,
        "shadow": 3,
        "spacing": 1,
        "border_style": 1,
        "uppercase": True,
        "words_per_line": 4,
        "effect": "karaoke",
        "pop_peak": 112,
        "pop_settle": 104,
    },
    "golden_luxury": {
        "label": "Editorial Gold",
        "font": "Bebas Neue",
        "font_size": 82,
        "primary": "#F8FAFC",
        "highlight": "#FBBF24",
        "outline": "#111827",
        "outline_width": 5,
        "shadow": 3,
        "spacing": 4,
        "border_style": 1,
        "uppercase": True,
        "words_per_line": 3,
        "effect": "editorial",
        "pop_peak": 107,
        "pop_settle": 102,
    },
    "clean_minimal": {
        "label": "Minimal Glass",
        "font": "Inter",
        "font_size": 56,
        "primary": "#FFFFFF",
        "highlight": "#38BDF8",
        "outline": "#0E1016",
        "outline_alpha": 64,
        "outline_width": 12,
        "shadow": 2,
        "spacing": 0,
        "border_style": 3,
        "uppercase": False,
        "case": "title",
        "words_per_line": 5,
        "effect": "minimal",
        "pop_peak": 104,
        "pop_settle": 100,
    },
    "gaming_arcade": {
        "label": "Streamer Punch",
        "font": "Anton",
        "font_size": 82,
        "primary": "#FFFFFF",
        "highlight": "#FACC15",
        "flash_outline": "#EC4899",
        "outline": "#000000",
        "outline_width": 8,
        "shadow": 4,
        "spacing": 2,
        "border_style": 1,
        "uppercase": True,
        "words_per_line": 2,
        "effect": "arcade",
        "pop_peak": 116,
        "pop_settle": 106,
    },
}

_LEGACY_ALIAS_MAP: Dict[str, str] = {
    "hormozi": "viral_pop",
    "mrbeast": "beast_punch",
    "karaoke": "fire_karaoke",
    "minimal": "clean_minimal",
    "neon": "neon_glow",
    "classic": "clean_minimal",
}

CAPTION_PRESETS: Dict[str, Dict[str, Any]] = {
    **{k: dict(v) for k, v in _BASE_PRESETS.items()},
    **{alias: dict(_BASE_PRESETS[target], alias_of=target) for alias, target in _LEGACY_ALIAS_MAP.items()},
}


def hex_to_ass_color(hex_color: str, alpha: int = 0) -> str:
    """Convert ``#RRGGBB`` to ASS ``&HAABBGGRR`` (00 = opaque, FF = transparent)."""
    raw = (hex_color or "#FFFFFF").strip().lstrip("#")
    if len(raw) == 3:
        raw = "".join(c * 2 for c in raw)
    if not re.fullmatch(r"[0-9a-fA-F]{6}", raw):
        return f"&H{max(0, min(255, int(alpha))):02X}FFFFFF"
    r, g, b = raw[0:2].upper(), raw[2:4].upper(), raw[4:6].upper()
    a = max(0, min(255, int(alpha)))
    return f"&H{a:02X}{b}{g}{r}"


def _hex_luminance(hex_color: str) -> float:
    raw = (hex_color or "#FFFFFF").strip().lstrip("#")
    if len(raw) == 3:
        raw = "".join(c * 2 for c in raw)
    if not re.fullmatch(r"[0-9a-fA-F]{6}", raw):
        return 255.0
    r, g, b = int(raw[0:2], 16), int(raw[2:4], 16), int(raw[4:6], 16)
    return 0.299 * r + 0.587 * g + 0.114 * b


def escape_ass_text(text: str) -> str:
    cleaned = (text or "").replace("\r", " ").replace("\n", " ")
    # Neutralize ASS control sequences (\N, \n, \h) and override tags ({...}) cleanly.
    cleaned = re.sub(r"\\(?=[Nnh])", "\u29f5", cleaned)
    return (
        cleaned
        .replace("\\", r"\\")
        .replace("{", r"\{")
        .replace("}", r"\}")
    )


def escape_ffmpeg_filter_path(path: str | Path) -> str:
    """Escape a filesystem path for FFmpeg libass ``ass='...'`` filter on Windows & POSIX."""
    posix = Path(path).resolve().as_posix()
    # Inside FFmpeg single-quoted ass='...', escape backslashes & colons for libass option parsing,
    # and break out of single quotes using '\\\'' (close ', \\ -> \, \' -> ', reopen ') so
    # Pass 1 (graphparser) outputs \' and Pass 2 (av_opt) unescapes cleanly to '.
    escaped = posix.replace("\\", r"\\").replace(":", r"\:").replace("'", r"'\\\''")
    return escaped


def _apply_case(text: str, case_mode: str) -> str:
    mode = (case_mode or "original").strip().lower()
    if mode in ("caps", "upper", "uppercase"):
        return text.upper()
    if mode in ("lower", "lowercase"):
        return text.lower()
    if mode == "title":
        # Preserve apostrophes like Don't instead of Python's str.title() -> Don'T
        parts = text.split(" ")
        titled: List[str] = []
        for part in parts:
            if not part:
                continue
            m = re.search(r"[A-Za-zÀ-ÖØ-öø-ÿ]", part)
            if m:
                idx = m.start()
                titled.append(part[:idx] + part[idx].upper() + part[idx + 1 :].lower())
            else:
                titled.append(part)
        return " ".join(titled)
    return text


def _pick_emoji(word: str) -> Optional[str]:
    stem = re.sub(r"[^\w]+", "", (word or "").strip())
    if not stem:
        return None
    for pat, emoji in _EMOJI_KEYWORDS:
        if pat.match(stem):
            return emoji
    return None


def _is_power_keyword(word: str) -> bool:
    clean = (word or "").strip()
    if not clean:
        return False
    if any(ch.isdigit() for ch in clean) or "$" in clean or "%" in clean:
        return True
    stem = re.sub(r"[^\w]+", "", clean)
    return len(stem) >= 6


def _measure_font_for_fit(font_name: str, fsize: int) -> Any:
    try:
        from PIL import ImageFont

        fpath = resolve_font_path(font_name)
        if fpath is not None and fpath.is_file():
            return ImageFont.truetype(str(fpath), size=fsize)
    except Exception:
        pass
    return None


def _compute_token_fit_scale(
    token: str,
    *,
    max_chars_per_line: int,
    avail_px: int,
    pil_font: Any,
) -> Optional[int]:
    """Return horizontal percentage (< 100) if a single token exceeds safe line width."""
    char_overflow = len(token) > max_chars_per_line
    px_overflow = False
    px_pct = 100
    if pil_font is not None:
        try:
            tw = float(pil_font.getlength(token))
            if tw > avail_px * 0.94:
                px_overflow = True
                px_pct = int(math.floor(100.0 * (avail_px * 0.92) / max(1.0, tw)))
        except Exception:
            pass

    if not char_overflow and not px_overflow:
        return None

    char_pct = int(math.floor(100.0 * max_chars_per_line / max(1, len(token)))) if char_overflow else 100
    return max(42, min(96, min(char_pct, px_pct)))


def _build_pop_tags(
    peak: int,
    settle: int,
    *,
    fit_pct: Optional[int] = None,
    t1: int = 90,
    t2: int = 180,
) -> str:
    """Build smooth ASS bounce tags, clamped safely when a long token is horizontally scaled."""
    if fit_pct is not None:
        peak_x = min(fit_pct, max(42, int(round(fit_pct * 1.02))))
        peak_y = min(100, peak_x + 12)
        settle_y = min(100, fit_pct + 10)
        return (
            f"\\fscx{fit_pct}\\fscy{settle_y}"
            f"\\t(0,{t1},\\fscx{peak_x}\\fscy{peak_y})"
            f"\\t({t1},{t2},\\fscx{fit_pct}\\fscy{settle_y})"
        )
    return (
        f"\\fscx100\\fscy100"
        f"\\t(0,{t1},\\fscx{peak}\\fscy{peak})"
        f"\\t({t1},{t2},\\fscx{settle}\\fscy{settle})"
    )


def generate_ass_captions(
    words: List[Dict[str, Any]],
    output_path: str | Path,
    *,
    play_res_x: int = 1080,
    play_res_y: int = 1920,
    style_name: str = "viral_pop",
    font_name: str | None = None,
    font_size: int | None = None,
    primary_color: str | None = None,
    highlight_color: str | None = None,
    outline_color: str | None = None,
    position: str = "bottom",
    caption_pos_y: float | None = None,
    words_per_line: int | None = None,
    uppercase: bool | None = None,
    caption_case: str | None = None,
    sync_offset: float = 0.0,
    auto_emoji: bool = False,
    highlight_keywords: bool = False,
    one_line_strict: bool = False,
) -> Path:
    """Write a word-highlighted ASS subtitle file ready for FFmpeg libass burn-in."""
    preset_key = (style_name or "viral_pop").strip().lower()
    preset = CAPTION_PRESETS.get(preset_key, CAPTION_PRESETS["viral_pop"])

    ass_font = resolve_ass_font_name(font_name, default=str(preset["font"]))
    scale = max(0.45, float(play_res_y) / _REF_HEIGHT)
    base_fsize = int(font_size if font_size is not None else preset["font_size"])
    fsize = max(18, int(round(base_fsize * scale)))

    prim_hex = primary_color or preset["primary"]
    hi_hex = highlight_color or preset["highlight"]
    out_hex = outline_color or preset["outline"]
    outline_alpha = int(preset.get("outline_alpha", 0))
    border_style = int(preset.get("border_style", 1))
    outline_w = max(1, int(round(float(preset["outline_width"]) * scale)))
    shadow = max(0, int(round(float(preset["shadow"]) * scale)))
    spacing = max(0, int(round(float(preset.get("spacing", 0)) * scale)))
    wpl = max(1, min(8, int(words_per_line or preset["words_per_line"])))
    if one_line_strict:
        wpl = min(wpl, 3)

    if caption_case is not None and str(caption_case).strip():
        case_mode = str(caption_case).strip().lower()
    elif uppercase is not None:
        case_mode = "caps" if uppercase else "original"
    else:
        case_mode = str(preset.get("case") or ("caps" if preset.get("uppercase", True) else "original"))

    prim_ass = hex_to_ass_color(prim_hex, 0)
    hi_ass = hex_to_ass_color(hi_hex, 0)
    out_ass = hex_to_ass_color(out_hex, outline_alpha)
    back_ass = "&H80000000"

    margin_x = max(48, int(round(play_res_x * 0.08)))
    avail_px = max(120, play_res_x - 2 * margin_x)

    if caption_pos_y is not None:
        pos_y = max(10.0, min(92.0, float(caption_pos_y)))
        alignment = 2
        raw_mv = round(play_res_y * (1.0 - pos_y / 100.0) - fsize * 0.65)
        min_mv = int(play_res_y * 0.04)
        max_mv = max(min_mv, play_res_y - int(fsize * 2.2))
        margin_v = max(min_mv, min(max_mv, raw_mv))
    else:
        pos = (position or "bottom").strip().lower()
        if pos == "top":
            alignment = 8
            margin_v = int(play_res_y * 0.16)
        elif pos == "center":
            alignment = 5
            margin_v = 20
        else:
            alignment = 2
            margin_v = int(play_res_y * 0.17)

    effect = str(preset.get("effect") or "pop")
    pop_peak = int(preset.get("pop_peak", 112))
    pop_settle = int(preset.get("pop_settle", 104))

    style_lines = [
        f"Style: Default,{ass_font},{fsize},{prim_ass},{hi_ass},{out_ass},{back_ass},"
        f"-1,0,0,0,100,100,{spacing},0,{border_style},{outline_w},{shadow},"
        f"{alignment},{margin_x},{margin_x},{margin_v},1"
    ]

    pill_pad = max(6, int(round(10 * scale)))
    if effect == "pill_2layer":
        style_lines.append(
            f"Style: PillBox,{ass_font},{fsize},&HFF000000,{hi_ass},{hi_ass},&H70000000,"
            f"-1,0,0,0,100,100,{spacing},0,3,{pill_pad},2,"
            f"{alignment},{margin_x},{margin_x},{margin_v},1"
        )
    elif effect == "neon_2layer":
        glow_hex = str(preset.get("glow") or hi_hex)
        glow_ass = hex_to_ass_color(glow_hex, 0x45)
        bloom_bord = max(4, int(round(8 * scale)))
        style_lines.append(
            f"Style: GlowBloom,{ass_font},{fsize},{hi_ass},{glow_ass},{glow_ass},&HFF000000,"
            f"-1,0,0,0,100,100,{spacing},0,1,{bloom_bord},0,"
            f"{alignment},{margin_x},{margin_x},{margin_v},1"
        )

    header = [
        "[Script Info]",
        "Title: LarcClipper Pro Captions",
        "ScriptType: v4.00+",
        f"PlayResX: {play_res_x}",
        f"PlayResY: {play_res_y}",
        "ScaledBorderAndShadow: yes",
        "WrapStyle: 0",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, "
        "Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        *style_lines,
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]

    # Strip non-speech audio cues ([Musik], [Applause], ♪) and apply sync offset
    cleaned = clean_non_speech_words(words)
    offset = float(sync_offset or 0.0)
    timed_words: List[Dict[str, Any]] = []
    for w in cleaned:
        s = max(0.0, float(w["start"]) + offset)
        e = max(s + 0.06, float(w["end"]) + offset)
        raw_tok = str(w["word"]).strip()
        if not raw_tok:
            continue
        display = _apply_case(raw_tok, case_mode)
        timed_words.append(
            {
                "raw": raw_tok,
                "display": display,
                "start": s,
                "end": e,
                "is_keyword": _is_power_keyword(raw_tok),
            }
        )

    # Width-budget phrase grouping
    is_upper = case_mode in ("caps", "upper", "uppercase")
    upper_f, mixed_f = _FONT_CHAR_FACTORS.get(ass_font.lower(), (0.56, 0.49))
    char_factor = upper_f if is_upper else mixed_f
    eff_char_w = (fsize * char_factor + spacing * 0.6) * 1.08
    max_chars_per_line = max(8, int(avail_px / max(8.0, eff_char_w)))
    if one_line_strict:
        max_chars_per_line = max(8, int(max_chars_per_line * 0.88))

    pil_font = _measure_font_for_fit(ass_font, fsize)

    groups: List[List[Dict[str, Any]]] = []
    cur: List[Dict[str, Any]] = []
    for w in timed_words:
        tok_len = len(w["display"])
        if cur:
            gap = float(w["start"]) - float(cur[-1]["end"])
            cur_chars = sum(len(item["display"]) for item in cur) + len(cur)
            if len(cur) >= wpl or (cur_chars + tok_len) > max_chars_per_line or gap > 0.65:
                groups.append(cur)
                cur = []
        cur.append(w)
    if cur:
        groups.append(cur)

    # Attach at most 1 contextual emoji per group when auto_emoji=True and width permits
    if auto_emoji:
        for group in groups:
            cur_chars = sum(len(item["display"]) for item in group) + max(0, len(group) - 1)
            if cur_chars + 2 > max_chars_per_line:
                continue
            for item in reversed(group):
                emoji = _pick_emoji(item["raw"])
                if emoji:
                    item["emoji"] = emoji
                    break

    events: List[str] = []
    pill_ink_hex = "#0B0D12" if _hex_luminance(hi_hex) > 145.0 else "#FFFFFF"
    pill_ink_ass = hex_to_ass_color(pill_ink_hex, 0)
    spoken_ass = hex_to_ass_color(str(preset.get("spoken") or "#FACC15"), 0)
    flash_out_ass = hex_to_ass_color(str(preset.get("flash_outline") or "#EC4899"), 0)
    kw_tint_ass = hex_to_ass_color("#FDE68A", 0) if hi_hex.upper() != "#FACC15" else hex_to_ass_color("#E0F2FE", 0)

    for group in groups:
        fit_scales: List[Optional[int]] = [
            _compute_token_fit_scale(
                tok["display"],
                max_chars_per_line=max_chars_per_line,
                avail_px=avail_px,
                pil_font=pil_font,
            )
            for tok in group
        ]

        for active_idx, active_w in enumerate(group):
            w_start = float(active_w["start"])
            if active_idx + 1 < len(group):
                w_end = max(float(active_w["end"]), float(group[active_idx + 1]["start"]))
            else:
                w_end = float(active_w["end"])
            if w_end <= w_start:
                w_end = w_start + 0.08

            ts_start = format_ass_timestamp(w_start)
            ts_end = format_ass_timestamp(w_end)

            group_emoji = next((item.get("emoji") for item in reversed(group) if item.get("emoji")), None)

            if effect == "pill_2layer":
                layer0_tokens: List[str] = []
                layer1_tokens: List[str] = []
                for j, tok in enumerate(group):
                    txt = escape_ass_text(tok["display"])
                    fit_pct = fit_scales[j]
                    if j == active_idx:
                        pop_tags = _build_pop_tags(pop_peak, pop_settle, fit_pct=fit_pct, t1=80, t2=160)
                        layer0_tokens.append(
                            f"{{\\1a&HFF&\\3c{hi_ass}\\3a&H00&\\4a&H70&\\bord{pill_pad}\\shad2{pop_tags}}}{txt}{{\\r}}"
                        )
                        layer1_tokens.append(
                            f"{{\\c{pill_ink_ass}\\bord0\\shad0{pop_tags}}}{txt}{{\\r}}"
                        )
                    else:
                        inactive_scale = (
                            f"\\fscx{fit_pct}\\fscy{min(100, fit_pct + 10)}" if fit_pct is not None else "\\fscx100\\fscy100"
                        )
                        layer0_tokens.append(
                            f"{{\\1a&HFF&\\3a&HFF&\\4a&HFF&\\bord0\\shad0{inactive_scale}}}{txt}{{\\r}}"
                        )
                        if highlight_keywords and tok["is_keyword"]:
                            kw_scale = f"\\fscx{fit_pct}\\fscy{min(100, fit_pct + 10)}" if fit_pct is not None else ""
                            layer1_tokens.append(f"{{\\c{kw_tint_ass}{kw_scale}}}{txt}{{\\r}}")
                        elif fit_pct is not None:
                            layer1_tokens.append(f"{{{inactive_scale}}}{txt}{{\\r}}")
                        else:
                            layer1_tokens.append(txt)

                if group_emoji:
                    layer0_tokens.append(
                        f"{{\\1a&HFF&\\3a&HFF&\\4a&HFF&\\bord0\\shad0\\fscx100\\fscy100}}{group_emoji}{{\\r}}"
                    )
                    layer1_tokens.append(group_emoji)

                sep0 = "{\\1a&HFF&\\3a&HFF&\\4a&HFF&\\bord0\\shad0\\fscx100\\fscy100} {\\r}"
                events.append(f"Dialogue: 0,{ts_start},{ts_end},PillBox,,0,0,0,,{sep0.join(layer0_tokens)}")
                events.append(f"Dialogue: 1,{ts_start},{ts_end},Default,,0,0,0,,{' '.join(layer1_tokens)}")
                continue

            if effect == "neon_2layer":
                glow_hex = str(preset.get("glow") or hi_hex)
                glow_ass_rgb = hex_to_ass_color(glow_hex, 0)
                bloom_bord = max(4, int(round(9 * scale)))
                soft_bord = max(2, bloom_bord // 2)
                sharp_bord = max(1, outline_w // 2)

                layer0_tokens = []
                layer1_tokens = []
                for j, tok in enumerate(group):
                    txt = escape_ass_text(tok["display"])
                    fit_pct = fit_scales[j]
                    if j == active_idx:
                        pop_tags = _build_pop_tags(pop_peak, pop_settle, fit_pct=fit_pct, t1=85, t2=170)
                        layer0_tokens.append(
                            f"{{\\1c{hi_ass}\\3c{glow_ass_rgb}\\1a&H28&\\3a&H38&\\blur6\\bord{bloom_bord}{pop_tags}}}{txt}{{\\r}}"
                        )
                        layer1_tokens.append(
                            f"{{\\c{hi_ass}\\bord{sharp_bord}\\blur0{pop_tags}}}{txt}{{\\r}}"
                        )
                    else:
                        inactive_scale = (
                            f"\\fscx{fit_pct}\\fscy{min(100, fit_pct + 10)}" if fit_pct is not None else "\\fscx100\\fscy100"
                        )
                        layer0_tokens.append(
                            f"{{\\1c{prim_ass}\\3c{hi_ass}\\1a&H85&\\3a&H88&\\blur4\\bord{soft_bord}{inactive_scale}}}{txt}{{\\r}}"
                        )
                        if highlight_keywords and tok["is_keyword"]:
                            kw_scale = f"\\fscx{fit_pct}\\fscy{min(100, fit_pct + 10)}" if fit_pct is not None else ""
                            layer1_tokens.append(f"{{\\c{kw_tint_ass}{kw_scale}\\blur0}}{txt}{{\\r}}")
                        elif fit_pct is not None:
                            layer1_tokens.append(f"{{{inactive_scale}\\blur0}}{txt}{{\\r}}")
                        else:
                            layer1_tokens.append(f"{{\\blur0}}{txt}{{\\r}}")

                if group_emoji:
                    layer0_tokens.append(
                        f"{{\\1a&HFF&\\3a&HFF&\\bord0\\fscx100\\fscy100}}{group_emoji}{{\\r}}"
                    )
                    layer1_tokens.append(group_emoji)

                events.append(f"Dialogue: 0,{ts_start},{ts_end},GlowBloom,,0,0,0,,{' '.join(layer0_tokens)}")
                events.append(f"Dialogue: 1,{ts_start},{ts_end},Default,,0,0,0,,{' '.join(layer1_tokens)}")
                continue

            # Single-layer presets: viral_pop, beast_punch, fire_karaoke, golden_luxury, clean_minimal, gaming_arcade
            rendered_tokens: List[str] = []
            for j, tok in enumerate(group):
                txt = escape_ass_text(tok["display"])
                fit_pct = fit_scales[j]
                inactive_scale = (
                    f"\\fscx{fit_pct}\\fscy{min(100, fit_pct + 10)}" if fit_pct is not None else ""
                )
                if j == active_idx:
                    if effect == "minimal":
                        pop_tags = (
                            f"\\fscx{fit_pct}\\fscy{min(100, fit_pct + 10)}"
                            if fit_pct is not None
                            else f"\\fscx100\\fscy100\\t(0,80,\\fscx{pop_peak}\\fscy{pop_peak})"
                        )
                        rendered_tokens.append(f"{{\\c{hi_ass}{pop_tags}}}{txt}{{\\r}}")
                    elif effect == "editorial":
                        pop_tags = (
                            f"\\fscx{fit_pct}\\fscy{min(100, fit_pct + 10)}"
                            if fit_pct is not None
                            else f"\\fscx100\\fscy100\\t(0,110,\\fscx{pop_peak}\\fscy{pop_peak})"
                        )
                        rendered_tokens.append(f"{{\\c{hi_ass}{pop_tags}}}{txt}{{\\r}}")
                    elif effect == "arcade":
                        pop_tags = _build_pop_tags(pop_peak, pop_settle, fit_pct=fit_pct, t1=80, t2=160)
                        rendered_tokens.append(
                            f"{{\\c{hi_ass}\\3c{flash_out_ass}{pop_tags}\\t(0,110,\\3c{out_ass})}}{txt}{{\\r}}"
                        )
                    else:
                        pop_tags = _build_pop_tags(pop_peak, pop_settle, fit_pct=fit_pct, t1=90, t2=180)
                        rendered_tokens.append(f"{{\\c{hi_ass}{pop_tags}}}{txt}{{\\r}}")
                elif effect == "karaoke" and j < active_idx:
                    rendered_tokens.append(f"{{\\c{spoken_ass}{inactive_scale}}}{txt}{{\\r}}")
                elif highlight_keywords and tok["is_keyword"]:
                    rendered_tokens.append(f"{{\\c{kw_tint_ass}{inactive_scale}}}{txt}{{\\r}}")
                elif inactive_scale:
                    rendered_tokens.append(f"{{{inactive_scale}}}{txt}{{\\r}}")
                else:
                    rendered_tokens.append(txt)

            if group_emoji:
                rendered_tokens.append(group_emoji)

            events.append(f"Dialogue: 0,{ts_start},{ts_end},Default,,0,0,0,,{' '.join(rendered_tokens)}")

    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(header + events) + "\n", encoding="utf-8")
    return out
