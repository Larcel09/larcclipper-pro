"""Pillow-based hook banner PNG overlay generator (cross-platform, zero drawtext font bugs)."""

from __future__ import annotations

import re
import textwrap
from pathlib import Path
from typing import Optional, Tuple

from PIL import Image, ImageDraw, ImageFont

_WINDOWS_BOLD_FONTS = (
    r"C:\Windows\Fonts\segoeuib.ttf",
    r"C:\Windows\Fonts\arialbd.ttf",
    r"C:\Windows\Fonts\calibrib.ttf",
    r"C:\Windows\Fonts\verdanab.ttf",
    r"C:\Windows\Fonts\impact.ttf",
)
_LINUX_BOLD_FONTS = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
)


def load_bold_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    """Load a crisp system bold TrueType font with safe fallback."""
    for path in _WINDOWS_BOLD_FONTS + _LINUX_BOLD_FONTS:
        if Path(path).is_file():
            try:
                return ImageFont.truetype(path, size=size)
            except OSError:
                continue
    return ImageFont.load_default()


def _parse_hex_rgba(hex_color: str, alpha: int = 255) -> Tuple[int, int, int, int]:
    raw = (hex_color or "#FFFFFF").strip().lstrip("#")
    if len(raw) == 3:
        raw = "".join(c * 2 for c in raw)
    if not re.fullmatch(r"[0-9a-fA-F]{6}", raw):
        return (255, 255, 255, alpha)
    return (int(raw[0:2], 16), int(raw[2:4], 16), int(raw[4:6], 16), alpha)


def generate_hook_overlay(
    text: str,
    output_path: str | Path,
    *,
    canvas_width: int = 1080,
    style: str = "viral_box",
    accent_color: str = "#FACC15",
    text_color: str = "#FFFFFF",
    bg_color: str = "#111116",
    font_scale: float = 1.0,
) -> Optional[Path]:
    """Render a transparent PNG hook title banner sized for ``canvas_width``."""
    clean = " ".join((text or "").strip().split())
    style_id = (style or "viral_box").strip().lower()
    if not clean or style_id in ("none", "off", "disabled"):
        return None

    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    font_size = max(24, int(round(canvas_width * 0.044 * max(0.6, min(1.6, font_scale)))))
    font = load_bold_font(font_size)

    max_chars = max(16, int(round(26 / max(0.7, font_scale))))
    lines = textwrap.wrap(clean, width=max_chars)[:3]
    if not lines:
        return None

    probe = Image.new("RGBA", (canvas_width, 64), (0, 0, 0, 0))
    probe_draw = ImageDraw.Draw(probe)
    line_boxes = [probe_draw.textbbox((0, 0), ln, font=font) for ln in lines]
    line_widths = [b[2] - b[0] for b in line_boxes]
    line_heights = [max(font_size, b[3] - b[1]) for b in line_boxes]
    line_gap = int(font_size * 0.28)

    text_block_w = max(line_widths)
    text_block_h = sum(line_heights) + line_gap * max(0, len(lines) - 1)

    pad_x = int(canvas_width * 0.045)
    pad_y = int(font_size * 0.45)
    box_w = min(int(canvas_width * 0.88), text_block_w + pad_x * 2)
    box_h = text_block_h + pad_y * 2

    img_h = box_h + 24
    img = Image.new("RGBA", (canvas_width, img_h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    box_x0 = (canvas_width - box_w) // 2
    box_y0 = 12
    box_x1 = box_x0 + box_w
    box_y1 = box_y0 + box_h

    accent_rgba = _parse_hex_rgba(accent_color, 255)
    txt_rgba = _parse_hex_rgba(text_color, 255)
    bg_rgba = _parse_hex_rgba(bg_color, 224)

    if style_id == "viral_box":
        draw.rounded_rectangle(
            (box_x0, box_y0, box_x1, box_y1),
            radius=20,
            fill=accent_rgba,
        )
        txt_rgba = (16, 16, 20, 255)
    elif style_id == "clean_card":
        draw.rounded_rectangle(
            (box_x0, box_y0, box_x1, box_y1),
            radius=22,
            fill=(255, 255, 255, 240),
        )
        txt_rgba = (18, 18, 22, 255)
    elif style_id == "neon_pill":
        draw.rounded_rectangle(
            (box_x0, box_y0, box_x1, box_y1),
            radius=28,
            fill=bg_rgba,
            outline=accent_rgba,
            width=4,
        )
    else:
        # minimal_bold — translucent dark card with subtle accent bar
        draw.rounded_rectangle(
            (box_x0, box_y0, box_x1, box_y1),
            radius=16,
            fill=bg_rgba,
        )
        draw.rounded_rectangle(
            (box_x0 + 8, box_y0 + 10, box_x0 + 16, box_y1 - 10),
            radius=4,
            fill=accent_rgba,
        )

    cursor_y = box_y0 + pad_y
    for ln, lw, lh in zip(lines, line_widths, line_heights):
        tx = (canvas_width - lw) // 2
        if style_id not in ("viral_box", "clean_card"):
            draw.text((tx + 2, cursor_y + 2), ln, font=font, fill=(0, 0, 0, 175))
        draw.text((tx, cursor_y), ln, font=font, fill=txt_rgba)
        cursor_y += lh + line_gap

    img.save(str(out), format="PNG")
    return out
