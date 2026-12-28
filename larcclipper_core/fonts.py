"""Bundled SIL OFL font discovery and path resolution for dev & PyInstaller builds."""

from __future__ import annotations

from functools import lru_cache
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

BUNDLED_FONT_SPECS: Tuple[Dict[str, str], ...] = (
    {
        "id": "plus_jakarta_sans",
        "family": "Plus Jakarta Sans",
        "ass_name": "Plus Jakarta Sans ExtraBold",
        "style": "ExtraBold",
        "filename": "PlusJakartaSans-ExtraBold.ttf",
        "license": "SIL OFL 1.1",
    },
    {
        "id": "montserrat",
        "family": "Montserrat",
        "ass_name": "Montserrat Black",
        "style": "Black",
        "filename": "Montserrat-Black.ttf",
        "license": "SIL OFL 1.1",
    },
    {
        "id": "anton",
        "family": "Anton",
        "ass_name": "Anton",
        "style": "Regular",
        "filename": "Anton-Regular.ttf",
        "license": "SIL OFL 1.1",
    },
    {
        "id": "bebas_neue",
        "family": "Bebas Neue",
        "ass_name": "Bebas Neue",
        "style": "Regular",
        "filename": "BebasNeue-Regular.ttf",
        "license": "SIL OFL 1.1",
    },
    {
        "id": "inter",
        "family": "Inter",
        "ass_name": "Inter",
        "style": "Bold",
        "filename": "Inter-Bold.ttf",
        "license": "SIL OFL 1.1",
    },
)

_FONT_ALIASES: Dict[str, str] = {
    "plusjakartasans": "PlusJakartaSans-ExtraBold.ttf",
    "plusjakartasansextrabold": "PlusJakartaSans-ExtraBold.ttf",
    "plusjakarta": "PlusJakartaSans-ExtraBold.ttf",
    "jakarta": "PlusJakartaSans-ExtraBold.ttf",
    "pjs": "PlusJakartaSans-ExtraBold.ttf",
    "montserrat": "Montserrat-Black.ttf",
    "montserratblack": "Montserrat-Black.ttf",
    "montserratextrabold": "Montserrat-Black.ttf",
    "montserratbold": "Montserrat-Black.ttf",
    "anton": "Anton-Regular.ttf",
    "antonregular": "Anton-Regular.ttf",
    "bebasneue": "BebasNeue-Regular.ttf",
    "bebasneueregular": "BebasNeue-Regular.ttf",
    "bebas": "BebasNeue-Regular.ttf",
    "inter": "Inter-Bold.ttf",
    "interbold": "Inter-Bold.ttf",
    "interdisplay": "Inter-Bold.ttf",
}

_ASS_NAME_BY_ALIAS: Dict[str, str] = {
    alias: next(spec["ass_name"] for spec in BUNDLED_FONT_SPECS if spec["filename"] == fname)
    for alias, fname in _FONT_ALIASES.items()
}


def _norm_key(value: Optional[str]) -> str:
    return re.sub(r"[^a-z0-9]+", "", (value or "").strip().lower())


@lru_cache(maxsize=8)
def _find_bundled_fonts_dir_cached(meipass: Optional[str], frozen: bool, executable: str) -> Optional[Path]:
    candidates: List[Path] = []
    if meipass:
        candidates.append(Path(meipass) / "assets" / "fonts")

    if frozen:
        exe_dir = Path(executable).resolve().parent
        candidates.append(exe_dir / "assets" / "fonts")
        candidates.append(exe_dir / "_internal" / "assets" / "fonts")

    repo_root = Path(__file__).resolve().parent.parent
    candidates.append(repo_root / "assets" / "fonts")

    for cand in candidates:
        if cand.is_dir() and any(
            p.suffix.lower() in (".ttf", ".otf") for p in cand.iterdir() if p.is_file()
        ):
            return cand
    return None


def get_bundled_fonts_dir() -> Optional[Path]:
    """Locate bundled ``assets/fonts`` in dev or PyInstaller frozen builds."""
    meipass = getattr(sys, "_MEIPASS", None)
    return _find_bundled_fonts_dir_cached(
        str(meipass) if meipass else None,
        bool(getattr(sys, "frozen", False)),
        str(sys.executable),
    )


def list_bundled_fonts() -> List[Dict[str, str]]:
    """Return metadata for all bundled TrueType/OpenType fonts available on disk."""
    fonts_dir = get_bundled_fonts_dir()
    if fonts_dir is None:
        return []

    items: List[Dict[str, str]] = []
    seen_files = set()
    for spec in BUNDLED_FONT_SPECS:
        fpath = fonts_dir / spec["filename"]
        if fpath.is_file():
            seen_files.add(fpath.name.lower())
            items.append({**spec, "path": str(fpath)})

    for extra in sorted(fonts_dir.iterdir(), key=lambda p: p.name.lower()):
        if extra.is_file() and extra.suffix.lower() in (".ttf", ".otf") and extra.name.lower() not in seen_files:
            items.append(
                {
                    "id": _norm_key(extra.stem),
                    "family": extra.stem,
                    "ass_name": extra.stem,
                    "style": "Regular",
                    "filename": extra.name,
                    "license": "SIL OFL 1.1",
                    "path": str(extra),
                }
            )
    return items


def resolve_font_path(font_name: Optional[str] = None) -> Optional[Path]:
    """Resolve a font name, alias, or filename to an existing bundled ``.ttf`` path."""
    if font_name:
        direct = Path(str(font_name).strip())
        if direct.is_file() and direct.suffix.lower() in (".ttf", ".otf", ".ttc"):
            return direct

    fonts_dir = get_bundled_fonts_dir()
    if fonts_dir is None:
        return None

    raw = (font_name or "").strip()
    if not raw:
        default_path = fonts_dir / BUNDLED_FONT_SPECS[0]["filename"]
        if default_path.is_file():
            return default_path
        listed = list_bundled_fonts()
        return Path(listed[0]["path"]) if listed else None

    key = _norm_key(raw)
    if key.endswith(("ttf", "otf")):
        key = key[:-3]

    mapped = _FONT_ALIASES.get(key)
    if mapped:
        candidate = fonts_dir / mapped
        if candidate.is_file():
            return candidate

    for item in list_bundled_fonts():
        item_keys = {
            _norm_key(item["id"]),
            _norm_key(item["family"]),
            _norm_key(item["ass_name"]),
            _norm_key(Path(item["filename"]).stem),
        }
        if key in item_keys:
            return Path(item["path"])
    return None


def resolve_ass_font_name(font_name: Optional[str], default: str = "Plus Jakarta Sans ExtraBold") -> str:
    """Resolve a UI/preset font name to its bundled ASS family name and strip ASS control characters."""
    raw = (font_name or "").strip() or default
    key = _norm_key(raw)
    if key in _ASS_NAME_BY_ALIAS:
        return _ASS_NAME_BY_ALIAS[key]
    sanitized = re.sub(r"[\r\n,{}\\\x00-\x1f]+", " ", raw)
    sanitized = re.sub(r"\s+", " ", sanitized).strip()
    return sanitized or default
