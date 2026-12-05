"""Word-level animated ASS subtitle generator and FFmpeg filter path escaping."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List

from .helpers import format_ass_timestamp

CAPTION_PRESETS: Dict[str, Dict[str, Any]] = {
    "hormozi": {
        "font": "Segoe UI",
        "font_size": 76,
        "primary": "#FFFFFF",
        "highlight": "#FACC15",
        "outline": "#000000",
        "outline_width": 6,
        "shadow": 3,
        "uppercase": True,
        "words_per_line": 3,
    },
    "mrbeast": {
        "font": "Impact",
        "font_size": 84,
        "primary": "#FFFFFF",
        "highlight": "#22D3EE",
        "outline": "#000000",
        "outline_width": 7,
        "shadow": 4,
        "uppercase": True,
        "words_per_line": 2,
    },
    "karaoke": {
        "font": "Segoe UI",
        "font_size": 70,
        "primary": "#E5E7EB",
        "highlight": "#A78BFA",
        "outline": "#0B0B10",
        "outline_width": 5,
        "shadow": 2,
        "uppercase": False,
        "words_per_line": 4,
    },
    "minimal": {
        "font": "Segoe UI",
        "font_size": 58,
        "primary": "#FFFFFF",
        "highlight": "#FDE047",
        "outline": "#111111",
        "outline_width": 3,
        "shadow": 1,
        "uppercase": False,
        "words_per_line": 5,
    },
    "neon": {
        "font": "Segoe UI",
        "font_size": 74,
        "primary": "#F8FAFC",
        "highlight": "#34D399",
        "outline": "#052E16",
        "outline_width": 6,
        "shadow": 3,
        "uppercase": True,
        "words_per_line": 3,
    },
    "classic": {
        "font": "Arial",
        "font_size": 60,
        "primary": "#FFFFFF",
        "highlight": "#FFFFFF",
        "outline": "#000000",
        "outline_width": 4,
        "shadow": 2,
        "uppercase": False,
        "words_per_line": 6,
    },
}


def hex_to_ass_color(hex_color: str, alpha: int = 0) -> str:
    """Convert ``#RRGGBB`` to ASS ``&HAABBGGRR`` (00 = opaque, FF = transparent)."""
    raw = (hex_color or "#FFFFFF").strip().lstrip("#")
    if len(raw) == 3:
        raw = "".join(c * 2 for c in raw)
    if not re.fullmatch(r"[0-9a-fA-F]{6}", raw):
        return "&H00FFFFFF"
    r, g, b = raw[0:2].upper(), raw[2:4].upper(), raw[4:6].upper()
    return f"&H{alpha:02X}{b}{g}{r}"


def escape_ass_text(text: str) -> str:
    return (
        (text or "")
        .replace("\\", r"\\")
        .replace("{", r"\{")
        .replace("}", r"\}")
        .replace("\n", " ")
    )


def escape_ffmpeg_filter_path(path: str | Path) -> str:
    """Escape a filesystem path for FFmpeg libass ``ass='...'`` filter on Windows & POSIX."""
    posix = Path(path).resolve().as_posix()
    # Inside FFmpeg single-quoted ass='...', escape backslashes & colons for libass option parsing,
    # and break out of single quotes using '\\'' so apostrophes survive both graphparser and av_opt.
    escaped = posix.replace("\\", r"\\").replace(":", r"\:").replace("'", r"'\\\''")
    return escaped


def generate_ass_captions(
    words: List[Dict[str, Any]],
    output_path: str | Path,
    *,
    play_res_x: int = 1080,
    play_res_y: int = 1920,
    style_name: str = "hormozi",
    font_size: int | None = None,
    primary_color: str | None = None,
    highlight_color: str | None = None,
    outline_color: str | None = None,
    position: str = "bottom",
    words_per_line: int | None = None,
    uppercase: bool | None = None,
) -> Path:
    """Write a word-highlighted ASS subtitle file ready for FFmpeg libass burn-in."""
    preset = CAPTION_PRESETS.get((style_name or "hormozi").lower(), CAPTION_PRESETS["hormozi"])
    font = preset["font"]
    fsize = int(font_size or preset["font_size"])
    prim_hex = primary_color or preset["primary"]
    hi_hex = highlight_color or preset["highlight"]
    out_hex = outline_color or preset["outline"]
    outline_w = int(preset["outline_width"])
    shadow = int(preset["shadow"])
    wpl = max(1, min(8, int(words_per_line or preset["words_per_line"])))
    use_upper = preset["uppercase"] if uppercase is None else bool(uppercase)

    prim_ass = hex_to_ass_color(prim_hex, 0)
    hi_ass = hex_to_ass_color(hi_hex, 0)
    out_ass = hex_to_ass_color(out_hex, 0)
    back_ass = "&H80000000"

    pos = (position or "bottom").lower()
    if pos == "top":
        alignment = 8
        margin_v = int(play_res_y * 0.16)
    elif pos == "center":
        alignment = 5
        margin_v = 20
    else:
        alignment = 2
        margin_v = int(play_res_y * 0.17)

    header = [
        "[Script Info]",
        "Title: LarcClipper Pro Captions",
        "ScriptType: v4.00+",
        f"PlayResX: {play_res_x}",
        f"PlayResY: {play_res_y}",
        "ScaledBorderAndShadow: yes",
        "WrapStyle: 2",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, "
        "Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: Default,{font},{fsize},{prim_ass},{hi_ass},{out_ass},{back_ass},"
        f"-1,0,0,0,100,100,0,0,1,{outline_w},{shadow},{alignment},60,60,{margin_v},1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]

    events: List[str] = []
    # Group words into short punchy phrases (break on pause > 0.7s or reaching wpl)
    groups: List[List[Dict[str, Any]]] = []
    cur: List[Dict[str, Any]] = []
    for w in words:
        if cur:
            gap = float(w["start"]) - float(cur[-1]["end"])
            if len(cur) >= wpl or gap > 0.7:
                groups.append(cur)
                cur = []
        cur.append(w)
    if cur:
        groups.append(cur)

    for group in groups:
        for active_idx, active_w in enumerate(group):
            w_start = float(active_w["start"])
            # Extend to next word in group so captions stay rock solid with zero flicker
            if active_idx + 1 < len(group):
                w_end = max(float(active_w["end"]), float(group[active_idx + 1]["start"]))
            else:
                w_end = float(active_w["end"])
            if w_end <= w_start:
                w_end = w_start + 0.08

            rendered_tokens: List[str] = []
            for j, tok in enumerate(group):
                txt = escape_ass_text(tok["word"].upper() if use_upper else tok["word"])
                if j == active_idx:
                    rendered_tokens.append(f"{{\\c{hi_ass}\\fscx108\\fscy108}}{txt}{{\\r}}")
                else:
                    rendered_tokens.append(txt)

            line_text = " ".join(rendered_tokens)
            events.append(
                f"Dialogue: 0,{format_ass_timestamp(w_start)},{format_ass_timestamp(w_end)},"
                f"Default,,0,0,0,,{line_text}"
            )

    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(header + events) + "\n", encoding="utf-8")
    return out
