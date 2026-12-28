"""2x-supersampled Pillow hook banner PNG overlay generator (6 studio templates + bundled OFL fonts)."""

from __future__ import annotations

import math
import re
import textwrap
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from .fonts import resolve_font_path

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

_BASE_HOOK_STYLES: Dict[str, Dict[str, Any]] = {
    "bold_headline": {
        "label": "Bold Headline",
        "font": "Montserrat",
        "uppercase": False,
    },
    "highlight_tape": {
        "label": "Highlight Tape",
        "font": "Montserrat",
        "uppercase": True,
    },
    "glass_dark": {
        "label": "Glass Dark",
        "font": "Plus Jakarta Sans",
        "uppercase": False,
    },
    "breaking_banner": {
        "label": "Breaking Banner",
        "font": "Montserrat",
        "uppercase": True,
    },
    "neon_pill": {
        "label": "Neon Pill",
        "font": "Plus Jakarta Sans",
        "uppercase": False,
    },
    "clean_outline": {
        "label": "Clean Outline",
        "font": "Anton",
        "uppercase": True,
    },
}

_HOOK_LEGACY_ALIASES: Dict[str, str] = {
    "viral_box": "highlight_tape",
    "clean_card": "bold_headline",
    "minimal_bold": "glass_dark",
}

HOOK_STYLES: Dict[str, Dict[str, Any]] = {
    **{k: dict(v) for k, v in _BASE_HOOK_STYLES.items()},
    **{alias: dict(_BASE_HOOK_STYLES[target], alias_of=target) for alias, target in _HOOK_LEGACY_ALIASES.items()},
}


def _resolve_bold_font_file(font_name: Optional[str] = None) -> Optional[str]:
    candidates: List[str] = []
    if font_name:
        resolved = resolve_font_path(font_name)
        if resolved is not None:
            candidates.append(str(resolved))
    for fallback_name in ("Montserrat", "Plus Jakarta Sans", "Inter"):
        resolved = resolve_font_path(fallback_name)
        if resolved is not None and str(resolved) not in candidates:
            candidates.append(str(resolved))
    candidates.extend(_WINDOWS_BOLD_FONTS)
    candidates.extend(_LINUX_BOLD_FONTS)
    for path in candidates:
        if Path(path).is_file():
            return path
    return None


def load_bold_font(
    size: int,
    font_name: Optional[str] = None,
    *,
    _resolved_path: Optional[str] = None,
) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    """Load a bundled OFL bold/display TrueType font first, falling back to system bold fonts."""
    if _resolved_path:
        try:
            return ImageFont.truetype(_resolved_path, size=max(10, int(size)))
        except OSError:
            pass
    path = _resolve_bold_font_file(font_name)
    if path:
        try:
            return ImageFont.truetype(path, size=max(10, int(size)))
        except OSError:
            pass
    return ImageFont.load_default()


def _parse_hex_rgba(hex_color: str, alpha: int = 255) -> Tuple[int, int, int, int]:
    raw = (hex_color or "#FFFFFF").strip().lstrip("#")
    if len(raw) == 3:
        raw = "".join(c * 2 for c in raw)
    if not re.fullmatch(r"[0-9a-fA-F]{6}", raw):
        return (255, 255, 255, alpha)
    return (int(raw[0:2], 16), int(raw[2:4], 16), int(raw[4:6], 16), alpha)


def _contrast_ink(rgba: Tuple[int, int, int, int]) -> Tuple[int, int, int, int]:
    lum = 0.299 * rgba[0] + 0.587 * rgba[1] + 0.114 * rgba[2]
    return (15, 17, 21, 255) if lum > 145.0 else (248, 250, 252, 255)


def _fit_wrapped_lines(
    text: str,
    *,
    font_name: str,
    base_size_1x: int,
    max_text_w_2x: int,
    stroke_ratio: float = 0.0,
) -> Tuple[ImageFont.FreeTypeFont | ImageFont.ImageFont, int, List[str], List[Tuple[int, int, int, int]]]:
    """Auto-shrink font size & wrap text into <= 3 lines guaranteed to fit inside ``max_text_w_2x``."""
    scale = 2
    probe = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    probe_draw = ImageDraw.Draw(probe)
    resolved_font_file = _resolve_bold_font_file(font_name)

    best_result: Optional[
        Tuple[ImageFont.FreeTypeFont | ImageFont.ImageFont, int, List[str], List[Tuple[int, int, int, int]]]
    ] = None

    for fs_1x in range(max(12, base_size_1x), 11, -2):
        fs_2x = fs_1x * scale
        stroke_w = max(4, int(round(fs_2x * stroke_ratio))) if stroke_ratio > 0 else 0
        font = load_bold_font(fs_2x, font_name=font_name, _resolved_path=resolved_font_file)

        try:
            sample = probe_draw.textbbox((0, 0), "ABCDEFGHIJKLMNOPQRSTUVWXYZ", font=font)
            avg_char_w = max(6.0, (sample[2] - sample[0]) / 26.0)
        except Exception:
            avg_char_w = fs_2x * 0.58

        base_chars = max(8, int(max_text_w_2x / avg_char_w))
        for width_try in (base_chars, max(8, base_chars - 2), max(6, base_chars - 4), base_chars + 2):
            wrapped = textwrap.wrap(
                text,
                width=width_try,
                break_long_words=True,
                break_on_hyphens=True,
            )
            if not wrapped or len(wrapped) > 3:
                continue
            boxes = [probe_draw.textbbox((0, 0), ln, font=font, stroke_width=stroke_w) for ln in wrapped]
            widths = [b[2] - b[0] for b in boxes]
            if max(widths) <= max_text_w_2x:
                return font, fs_2x, wrapped, boxes

        # Fallback candidate at smallest tested font size
        if fs_1x <= 13:
            wrapped = textwrap.wrap(
                text,
                width=max(8, base_chars),
                break_long_words=True,
                break_on_hyphens=True,
            )[:3]
            if wrapped:
                boxes = [probe_draw.textbbox((0, 0), ln, font=font, stroke_width=stroke_w) for ln in wrapped]
                best_result = (font, fs_2x, wrapped, boxes)

    if best_result is not None:
        return best_result

    fs_2x = 12 * scale
    font = load_bold_font(fs_2x, font_name=font_name)
    wrapped = [text[:32]]
    boxes = [probe_draw.textbbox((0, 0), ln, font=font) for ln in wrapped]
    return font, fs_2x, wrapped, boxes


def _drop_shadow_from_shape(
    canvas_size: Tuple[int, int],
    shape_fn: Any,
    *,
    offset: Tuple[int, int] = (0, 12),
    blur_radius: int = 20,
    shadow_rgba: Tuple[int, int, int, int] = (0, 0, 0, 140),
) -> Image.Image:
    layer = Image.new("RGBA", canvas_size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    shape_fn(draw, offset, shadow_rgba)
    bbox = layer.getbbox()
    if bbox is None:
        return layer
    pad = max(4, int(blur_radius) * 3)
    x0 = max(0, bbox[0] - pad)
    y0 = max(0, bbox[1] - pad)
    x1 = min(canvas_size[0], bbox[2] + pad)
    y1 = min(canvas_size[1], bbox[3] + pad)
    cropped_blur = layer.crop((x0, y0, x1, y1)).filter(ImageFilter.GaussianBlur(radius=blur_radius))
    out = Image.new("RGBA", canvas_size, (0, 0, 0, 0))
    out.paste(cropped_blur, (x0, y0))
    return out


def _draw_centered_lines(
    draw: ImageDraw.ImageDraw,
    lines: List[str],
    boxes: List[Tuple[int, int, int, int]],
    line_widths: List[int],
    line_heights: List[int],
    *,
    canvas_w: int,
    start_y: int,
    line_gap: int,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    fill: Tuple[int, int, int, int],
    shadow_fill: Optional[Tuple[int, int, int, int]] = None,
    shadow_offset: Tuple[int, int] = (2, 3),
    stroke_width: int = 0,
    stroke_fill: Optional[Tuple[int, int, int, int]] = None,
) -> None:
    cursor_y = start_y
    for ln, box, lw, lh in zip(lines, boxes, line_widths, line_heights):
        tx = (canvas_w - lw) // 2 - box[0]
        ty = cursor_y - box[1]
        if shadow_fill is not None:
            draw.text(
                (tx + shadow_offset[0], ty + shadow_offset[1]),
                ln,
                font=font,
                fill=shadow_fill,
                stroke_width=stroke_width,
                stroke_fill=shadow_fill if stroke_width else None,
            )
        draw.text(
            (tx, ty),
            ln,
            font=font,
            fill=fill,
            stroke_width=stroke_width,
            stroke_fill=stroke_fill if stroke_width else None,
        )
        cursor_y += lh + line_gap


def generate_hook_overlay(
    text: str,
    output_path: str | Path,
    *,
    canvas_width: int = 1080,
    canvas_height: Optional[int] = None,
    style: str = "bold_headline",
    accent_color: str = "#FACC15",
    text_color: str = "#FFFFFF",
    bg_color: str = "#0E1016",
    font_scale: float = 1.0,
    tight_crop: bool = True,
) -> Optional[Path]:
    """Render a 2x-supersampled transparent PNG hook title banner within strict safe margins."""
    clean = " ".join((text or "").strip().split())
    raw_style = (style or "bold_headline").strip().lower()
    if not clean or raw_style in ("none", "off", "disabled"):
        return None

    canonical = _HOOK_LEGACY_ALIASES.get(raw_style, raw_style)
    if canonical not in _BASE_HOOK_STYLES:
        canonical = "bold_headline"
    spec = _BASE_HOOK_STYLES[canonical]

    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    render_text = clean.upper() if spec["uppercase"] else clean
    scale = 2
    w2 = canvas_width * scale
    safe_margin_1x = math.ceil(canvas_width * 0.07) + 2
    effect_pad_1x = max(18, int(round(canvas_width * 0.026)))
    max_card_w_2x = max(200, (canvas_width - 2 * (safe_margin_1x + effect_pad_1x)) * scale)

    pad_x_2x = (
        int(round(canvas_width * 0.014 * scale))
        if canonical == "clean_outline"
        else int(round(canvas_width * 0.038 * scale))
    )
    max_text_w_2x = max(160, max_card_w_2x - pad_x_2x * 2)

    ref_dim = min(canvas_width, int(canvas_height)) if canvas_height else canvas_width
    base_fs_1x = max(14, int(round(ref_dim * 0.044 * max(0.55, min(1.65, float(font_scale or 1.0))))))
    stroke_ratio = 0.09 if canonical == "clean_outline" else 0.0
    font, fs_2x, lines, boxes = _fit_wrapped_lines(
        render_text,
        font_name=str(spec["font"]),
        base_size_1x=base_fs_1x,
        max_text_w_2x=max_text_w_2x,
        stroke_ratio=stroke_ratio,
    )

    line_widths = [max(1, b[2] - b[0]) for b in boxes]
    line_heights = [max(int(fs_2x * 0.85), b[3] - b[1]) for b in boxes]
    line_gap_2x = int(round(fs_2x * (0.36 if canonical == "highlight_tape" else 0.30)))

    text_block_w_2x = max(line_widths)
    text_block_h_2x = sum(line_heights) + line_gap_2x * max(0, len(lines) - 1)

    pad_y_2x = max(16, int(round(fs_2x * 0.48)))
    header_h_2x = 0
    if canonical == "breaking_banner":
        header_h_2x = max(32, int(round(fs_2x * 0.35)))
        top_inner_pad_2x = header_h_2x + 6 + max(16, int(round(pad_y_2x * 0.72)))
        bot_inner_pad_2x = max(18, pad_y_2x)
    elif canonical == "bold_headline":
        eyebrow_extra_2x = max(18, int(round(fs_2x * 0.28)))
        top_inner_pad_2x = pad_y_2x + eyebrow_extra_2x + 4
        bot_inner_pad_2x = pad_y_2x
    elif canonical == "glass_dark":
        top_inner_pad_2x = pad_y_2x + 12
        bot_inner_pad_2x = pad_y_2x
    else:
        top_inner_pad_2x = pad_y_2x
        bot_inner_pad_2x = pad_y_2x

    box_w_2x = min(max_card_w_2x, text_block_w_2x + pad_x_2x * 2)
    box_h_2x = top_inner_pad_2x + text_block_h_2x + bot_inner_pad_2x

    top_pad_2x = effect_pad_1x * scale + (24 if canonical == "neon_pill" else 0)
    bot_pad_2x = (effect_pad_1x + 22) * scale + (20 if canonical == "neon_pill" else 0)
    img_h_2x = box_h_2x + top_pad_2x + bot_pad_2x
    # Ensure height divisible by 4 so 1x height is an even integer for video compositing
    while img_h_2x % 4 != 0:
        img_h_2x += 1

    img2 = Image.new("RGBA", (w2, img_h_2x), (0, 0, 0, 0))
    box_x0 = (w2 - box_w_2x) // 2
    box_y0 = top_pad_2x
    box_x1 = box_x0 + box_w_2x
    box_y1 = box_y0 + box_h_2x

    accent_rgba = _parse_hex_rgba(accent_color, 255)
    txt_rgba = _parse_hex_rgba(text_color, 255)
    bg_rgba = _parse_hex_rgba(bg_color, 224)
    text_start_y = box_y0 + top_inner_pad_2x

    if canonical == "bold_headline":
        shadow = _drop_shadow_from_shape(
            (w2, img_h_2x),
            lambda d, off, col: d.rounded_rectangle(
                (box_x0 + off[0], box_y0 + off[1], box_x1 + off[0], box_y1 + off[1]),
                radius=44,
                fill=col,
            ),
            offset=(0, 12),
            blur_radius=20,
            shadow_rgba=(0, 0, 0, 115),
        )
        img2 = Image.alpha_composite(img2, shadow)
        draw = ImageDraw.Draw(img2)
        draw.rounded_rectangle(
            (box_x0, box_y0, box_x1, box_y1),
            radius=44,
            fill=(248, 250, 252, 246),
            outline=(226, 232, 240, 255),
            width=2,
        )
        bar_w = min(int(box_w_2x * 0.28), 220)
        bar_x0 = (w2 - bar_w) // 2
        bar_y0 = box_y0 + int(round(pad_y_2x * 0.55))
        draw.rounded_rectangle(
            (bar_x0, bar_y0, bar_x0 + bar_w, bar_y0 + 10),
            radius=5,
            fill=accent_rgba,
        )
        render_ink = (15, 23, 42, 255)
        _draw_centered_lines(
            draw,
            lines,
            boxes,
            line_widths,
            line_heights,
            canvas_w=w2,
            start_y=text_start_y,
            line_gap=line_gap_2x,
            font=font,
            fill=render_ink,
        )

    elif canonical == "highlight_tape":
        tape_px = min(pad_x_2x, max(24, int(round(fs_2x * 0.36))))
        tape_py = max(10, int(round(fs_2x * 0.16)))
        tape_rects: List[Tuple[int, int, int, int]] = []
        cursor_y = box_y0 + pad_y_2x
        for lw, lh in zip(line_widths, line_heights):
            rx0 = (w2 - lw) // 2 - tape_px
            rx1 = rx0 + lw + tape_px * 2
            ry0 = cursor_y - tape_py
            ry1 = cursor_y + lh + tape_py
            tape_rects.append((rx0, ry0, rx1, ry1))
            cursor_y += lh + line_gap_2x

        def _draw_tapes(d: ImageDraw.ImageDraw, off: Tuple[int, int], col: Tuple[int, int, int, int]) -> None:
            for r0, r1, r2, r3 in tape_rects:
                d.rounded_rectangle(
                    (r0 + off[0], r1 + off[1], r2 + off[0], r3 + off[1]),
                    radius=18,
                    fill=col,
                )

        shadow = _drop_shadow_from_shape(
            (w2, img_h_2x),
            _draw_tapes,
            offset=(0, 10),
            blur_radius=18,
            shadow_rgba=(0, 0, 0, 150),
        )
        img2 = Image.alpha_composite(img2, shadow)
        draw = ImageDraw.Draw(img2)
        _draw_tapes(draw, (0, 0), accent_rgba)
        _draw_centered_lines(
            draw,
            lines,
            boxes,
            line_widths,
            line_heights,
            canvas_w=w2,
            start_y=box_y0 + pad_y_2x,
            line_gap=line_gap_2x,
            font=font,
            fill=_contrast_ink(accent_rgba),
        )

    elif canonical == "glass_dark":
        shadow = _drop_shadow_from_shape(
            (w2, img_h_2x),
            lambda d, off, col: d.rounded_rectangle(
                (box_x0 + off[0], box_y0 + off[1], box_x1 + off[0], box_y1 + off[1]),
                radius=44,
                fill=col,
            ),
            offset=(0, 12),
            blur_radius=22,
            shadow_rgba=(0, 0, 0, 160),
        )
        img2 = Image.alpha_composite(img2, shadow)

        stripe_y0 = box_y0 + 16
        stripe_pad = min(96, int(box_w_2x * 0.12))
        glow_layer = Image.new("RGBA", (w2, img_h_2x), (0, 0, 0, 0))
        gdraw = ImageDraw.Draw(glow_layer)
        gdraw.rounded_rectangle(
            (box_x0 + stripe_pad, stripe_y0, box_x1 - stripe_pad, stripe_y0 + 8),
            radius=4,
            fill=(accent_rgba[0], accent_rgba[1], accent_rgba[2], 210),
        )
        glow_layer = glow_layer.filter(ImageFilter.GaussianBlur(radius=10))

        draw = ImageDraw.Draw(img2)
        draw.rounded_rectangle(
            (box_x0, box_y0, box_x1, box_y1),
            radius=44,
            fill=(bg_rgba[0], bg_rgba[1], bg_rgba[2], 220),
            outline=(255, 255, 255, 44),
            width=2,
        )
        img2 = Image.alpha_composite(img2, glow_layer)
        draw = ImageDraw.Draw(img2)
        draw.rounded_rectangle(
            (box_x0 + stripe_pad, stripe_y0, box_x1 - stripe_pad, stripe_y0 + 6),
            radius=3,
            fill=accent_rgba,
        )
        _draw_centered_lines(
            draw,
            lines,
            boxes,
            line_widths,
            line_heights,
            canvas_w=w2,
            start_y=text_start_y,
            line_gap=line_gap_2x,
            font=font,
            fill=txt_rgba,
            shadow_fill=(0, 0, 0, 140),
        )

    elif canonical == "breaking_banner":
        shadow = _drop_shadow_from_shape(
            (w2, img_h_2x),
            lambda d, off, col: d.rounded_rectangle(
                (box_x0 + off[0], box_y0 + off[1], box_x1 + off[0], box_y1 + off[1]),
                radius=32,
                fill=col,
            ),
            offset=(0, 12),
            blur_radius=20,
            shadow_rgba=(0, 0, 0, 170),
        )
        img2 = Image.alpha_composite(img2, shadow)

        card_layer = Image.new("RGBA", (w2, img_h_2x), (0, 0, 0, 0))
        cdraw = ImageDraw.Draw(card_layer)
        cdraw.rectangle((box_x0, box_y0, box_x1, box_y1), fill=(bg_rgba[0], bg_rgba[1], bg_rgba[2], 242))
        cdraw.rectangle((box_x0, box_y0, box_x1, box_y0 + header_h_2x), fill=(220, 38, 38, 252))
        cdraw.rectangle((box_x0, box_y0 + header_h_2x, box_x1, box_y0 + header_h_2x + 6), fill=accent_rgba)

        mask = Image.new("L", (w2, img_h_2x), 0)
        mdraw = ImageDraw.Draw(mask)
        mdraw.rounded_rectangle((box_x0, box_y0, box_x1, box_y1), radius=32, fill=255)
        card_layer.putalpha(Image.composite(card_layer.getchannel("A"), Image.new("L", (w2, img_h_2x), 0), mask))
        img2 = Image.alpha_composite(img2, card_layer)

        draw = ImageDraw.Draw(img2)
        draw.rounded_rectangle(
            (box_x0, box_y0, box_x1, box_y1),
            radius=32,
            outline=(255, 255, 255, 36),
            width=2,
        )
        banner_ink = (
            _contrast_ink(bg_rgba)
            if (text_color or "#FFFFFF").strip().upper() in ("#FFFFFF", "#FFF")
            and _contrast_ink(bg_rgba) != (248, 250, 252, 255)
            else txt_rgba
        )
        _draw_centered_lines(
            draw,
            lines,
            boxes,
            line_widths,
            line_heights,
            canvas_w=w2,
            start_y=text_start_y,
            line_gap=line_gap_2x,
            font=font,
            fill=banner_ink,
            shadow_fill=(0, 0, 0, 165) if banner_ink[0] > 128 else None,
        )

    elif canonical == "neon_pill":
        pill_r = min(box_h_2x // 2, 72)
        outer_glow = Image.new("RGBA", (w2, img_h_2x), (0, 0, 0, 0))
        og_draw = ImageDraw.Draw(outer_glow)
        og_draw.rounded_rectangle(
            (box_x0, box_y0, box_x1, box_y1),
            radius=pill_r,
            outline=(accent_rgba[0], accent_rgba[1], accent_rgba[2], 240),
            width=18,
        )
        outer_glow = outer_glow.filter(ImageFilter.GaussianBlur(radius=18))

        inner_halo = Image.new("RGBA", (w2, img_h_2x), (0, 0, 0, 0))
        ih_draw = ImageDraw.Draw(inner_halo)
        ih_draw.rounded_rectangle(
            (box_x0, box_y0, box_x1, box_y1),
            radius=pill_r,
            outline=(accent_rgba[0], accent_rgba[1], accent_rgba[2], 255),
            width=10,
        )
        inner_halo = inner_halo.filter(ImageFilter.GaussianBlur(radius=7))

        img2 = Image.alpha_composite(img2, outer_glow)
        img2 = Image.alpha_composite(img2, inner_halo)

        draw = ImageDraw.Draw(img2)
        draw.rounded_rectangle(
            (box_x0, box_y0, box_x1, box_y1),
            radius=pill_r,
            fill=(bg_rgba[0], bg_rgba[1], bg_rgba[2], 226),
            outline=accent_rgba,
            width=6,
        )
        _draw_centered_lines(
            draw,
            lines,
            boxes,
            line_widths,
            line_heights,
            canvas_w=w2,
            start_y=box_y0 + pad_y_2x,
            line_gap=line_gap_2x,
            font=font,
            fill=txt_rgba,
            shadow_fill=(accent_rgba[0], accent_rgba[1], accent_rgba[2], 115),
            shadow_offset=(0, 2),
        )

    else:
        stroke_w = max(4, int(round(fs_2x * stroke_ratio)))
        text_shadow = Image.new("RGBA", (w2, img_h_2x), (0, 0, 0, 0))
        sdraw = ImageDraw.Draw(text_shadow)
        _draw_centered_lines(
            sdraw,
            lines,
            boxes,
            line_widths,
            line_heights,
            canvas_w=w2,
            start_y=box_y0 + pad_y_2x + 8,
            line_gap=line_gap_2x,
            font=font,
            fill=(0, 0, 0, 210),
            stroke_width=stroke_w,
            stroke_fill=(0, 0, 0, 210),
        )
        text_shadow = text_shadow.filter(ImageFilter.GaussianBlur(radius=14))
        img2 = Image.alpha_composite(img2, text_shadow)

        draw = ImageDraw.Draw(img2)
        _draw_centered_lines(
            draw,
            lines,
            boxes,
            line_widths,
            line_heights,
            canvas_w=w2,
            start_y=box_y0 + pad_y_2x,
            line_gap=line_gap_2x,
            font=font,
            fill=txt_rgba,
            stroke_width=stroke_w,
            stroke_fill=(0, 0, 0, 255),
        )

    # 2x -> 1x LANCZOS downsample and guarantee strict >= 7% transparent left/right safe margins
    img1 = img2.resize((canvas_width, img_h_2x // scale), Image.Resampling.LANCZOS)
    guard_px = math.ceil(canvas_width * 0.07)
    if guard_px > 0:
        clear_left = Image.new("RGBA", (guard_px, img1.height), (0, 0, 0, 0))
        img1.paste(clear_left, (0, 0))
        img1.paste(clear_left, (canvas_width - guard_px, 0))

    if tight_crop:
        bbox = img1.getchannel("A").getbbox()
        if bbox is not None:
            pad = 8
            x0 = max(0, bbox[0] - pad)
            x1 = min(canvas_width, bbox[2] + pad)
            if (x1 - x0) % 2 != 0:
                if x1 < canvas_width:
                    x1 += 1
                elif x0 > 0:
                    x0 -= 1
                else:
                    x1 -= 1
            if (x1 - x0) >= 2:
                img1 = img1.crop((x0, 0, x1, img1.height))

    img1.save(str(out), format="PNG")
    return out
