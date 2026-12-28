"""Logo image preparation and Pillow-rendered credit watermark overlays."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Optional, Tuple

from PIL import Image, ImageDraw

from .hook_generator import load_bold_font


def resolve_credit_text(
    template: str,
    channel_name: str = "",
    video_title: str = "",
) -> str:
    """Substitute ``{channel}`` and ``{title}`` placeholders; return ``''`` if required vars are blank."""
    raw = (template or "").strip()
    if not raw:
        return ""
    chan = (channel_name or "").strip()
    title = (video_title or "").strip()

    uses_channel = bool(re.search(r"\{channel(?:_name)?\}", raw))
    uses_title = bool(re.search(r"\{(?:video_)?title\}", raw))

    if uses_channel and not chan and not (uses_title and title):
        return ""
    if uses_title and not title and not (uses_channel and chan):
        return ""

    resolved = re.sub(r"\{channel(?:_name)?\}", chan, raw)
    resolved = re.sub(r"\{(?:video_)?title\}", title, resolved)
    resolved = re.sub(r"\s*[—–|-]\s*$", "", resolved)
    resolved = re.sub(r"^\s*[—–|-]\s*", "", resolved)
    resolved = re.sub(r"\s+", " ", resolved).strip()
    return resolved


def generate_credit_watermark(
    credit_text: str,
    output_path: str | Path,
    *,
    canvas_width: int = 1080,
    opacity: float = 0.72,
) -> Optional[Path]:
    """Render a clean translucent credit badge PNG (avoids FFmpeg drawtext font issues)."""
    clean = " ".join((credit_text or "").strip().split())
    if not clean:
        return None

    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    font_size = max(18, int(round(canvas_width * 0.024)))
    font = load_bold_font(font_size, font_name="Inter")

    probe = Image.new("RGBA", (canvas_width, 64), (0, 0, 0, 0))
    draw = ImageDraw.Draw(probe)
    bbox = draw.textbbox((0, 0), clean, font=font)
    tw = bbox[2] - bbox[0]
    th = max(font_size, bbox[3] - bbox[1])

    pad_x = 18
    pad_y = 10
    w = tw + pad_x * 2
    h = th + pad_y * 2

    alpha_bg = int(round(max(0.15, min(1.0, opacity)) * 165))
    alpha_txt = int(round(max(0.25, min(1.0, opacity)) * 255))

    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    idraw = ImageDraw.Draw(img)
    idraw.rounded_rectangle((0, 0, w - 1, h - 1), radius=h // 2, fill=(10, 10, 14, alpha_bg))
    idraw.text((pad_x, pad_y - 2), clean, font=font, fill=(255, 255, 255, alpha_txt))
    img.save(str(out), format="PNG")
    return out


_MAX_LOGO_BYTES = 20 * 1024 * 1024  # 20 MiB safety cap
_MAX_LOGO_PIXELS = 25_000_000  # 25 megapixels decompression bomb cap
_ALLOWED_LOGO_FORMATS = frozenset({"PNG", "JPEG", "WEBP", "BMP", "GIF"})


def prepare_logo_watermark(
    logo_path: str | Path,
    output_path: str | Path,
    *,
    canvas_width: int = 1080,
    scale_percent: float = 14.0,
    opacity: float = 0.85,
) -> Optional[Path]:
    """Scale and adjust opacity of a user logo into a ready-to-overlay PNG."""
    src = Path(str(logo_path))
    if not src.is_file() or src.is_symlink():
        return None
    if src.stat().st_size > _MAX_LOGO_BYTES:
        raise ValueError("Watermark logo file exceeds the 20 MB maximum size limit.")

    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    with Image.open(str(src)) as raw_img:
        fmt = (raw_img.format or "").upper()
        if fmt and fmt not in _ALLOWED_LOGO_FORMATS:
            raise ValueError(f"Unsupported watermark image format: {fmt}")
        if raw_img.width * raw_img.height > _MAX_LOGO_PIXELS:
            raise ValueError("Watermark logo image dimensions exceed safe maximum pixel limit.")
        img = raw_img.convert("RGBA")
    target_w = max(48, int(round(canvas_width * (max(4.0, min(40.0, scale_percent)) / 100.0))))
    ratio = target_w / max(1, img.width)
    target_h = max(24, int(round(img.height * ratio)))
    img = img.resize((target_w, target_h), Image.Resampling.LANCZOS)

    op = max(0.05, min(1.0, float(opacity)))
    if op < 0.99:
        r, g, b, a = img.split()
        a = a.point(lambda px: int(px * op))
        img = Image.merge("RGBA", (r, g, b, a))

    img.save(str(out), format="PNG")
    return out


def overlay_xy_expr(position: str, margin: int = 36) -> Tuple[str, str]:
    """Return FFmpeg overlay ``(x_expr, y_expr)`` for a named corner/edge position."""
    pos = (position or "top-right").strip().lower().replace("_", "-")
    if pos == "top-left":
        return str(margin), str(margin)
    if pos == "top-center":
        return "(W-w)/2", str(margin)
    if pos == "bottom-left":
        return str(margin), f"H-h-{margin}"
    if pos == "bottom-center":
        return "(W-w)/2", f"H-h-{margin}"
    if pos == "bottom-right":
        return f"W-w-{margin}", f"H-h-{margin}"
    return f"W-w-{margin}", str(margin)
