"""Bundled hook intro SFX discovery and path resolution for dev & PyInstaller builds."""

from __future__ import annotations

from functools import lru_cache
import re
import sys
import wave
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

_ALLOWED_AUDIO_EXTS = frozenset({".wav", ".mp3", ".m4a", ".ogg", ".flac", ".aac", ".opus"})

BUNDLED_SFX_SPECS: Tuple[Dict[str, Any], ...] = (
    {
        "id": "whoosh",
        "label": "Whoosh",
        "filename": "whoosh.wav",
        "duration_ms": 450,
    },
    {
        "id": "pop",
        "label": "Pop",
        "filename": "pop.wav",
        "duration_ms": 180,
    },
    {
        "id": "ding",
        "label": "Ding",
        "filename": "ding.wav",
        "duration_ms": 600,
    },
    {
        "id": "boom",
        "label": "Boom",
        "filename": "boom.wav",
        "duration_ms": 650,
    },
    {
        "id": "swoosh",
        "label": "Swoosh",
        "filename": "swoosh.wav",
        "duration_ms": 350,
    },
    {
        "id": "shutter",
        "label": "Shutter",
        "filename": "shutter.wav",
        "duration_ms": 200,
    },
    {
        "id": "sparkle",
        "label": "Sparkle",
        "filename": "sparkle.wav",
        "duration_ms": 550,
    },
)

_SPEC_BY_ID: Dict[str, Dict[str, Any]] = {spec["id"]: spec for spec in BUNDLED_SFX_SPECS}


def _norm_key(value: Optional[str]) -> str:
    return re.sub(r"[^a-z0-9]+", "", (value or "").strip().lower())


def _probe_wav_duration_ms(path: Path, fallback_ms: int = 0) -> int:
    try:
        with wave.open(str(path), "rb") as wf:
            rate = wf.getframerate()
            if rate > 0:
                return int(round((wf.getnframes() / rate) * 1000.0))
    except (wave.Error, EOFError, OSError):
        pass
    return fallback_ms


@lru_cache(maxsize=8)
def _find_bundled_sfx_dir_cached(meipass: Optional[str], frozen: bool, executable: str) -> Optional[Path]:
    candidates: List[Path] = []
    if meipass:
        candidates.append(Path(meipass) / "assets" / "sfx")

    if frozen:
        exe_dir = Path(executable).resolve().parent
        candidates.append(exe_dir / "assets" / "sfx")
        candidates.append(exe_dir / "_internal" / "assets" / "sfx")

    repo_root = Path(__file__).resolve().parent.parent
    candidates.append(repo_root / "assets" / "sfx")

    for cand in candidates:
        if cand.is_dir() and any(
            p.suffix.lower() == ".wav" for p in cand.iterdir() if p.is_file()
        ):
            return cand
    return None


def get_bundled_sfx_dir() -> Optional[Path]:
    """Locate bundled ``assets/sfx`` in dev or PyInstaller frozen builds."""
    meipass = getattr(sys, "_MEIPASS", None)
    return _find_bundled_sfx_dir_cached(
        str(meipass) if meipass else None,
        bool(getattr(sys, "frozen", False)),
        str(sys.executable),
    )


def list_bundled_sfx() -> List[Dict[str, Any]]:
    """Return metadata for all bundled hook intro WAV files available on disk."""
    sfx_dir = get_bundled_sfx_dir()
    if sfx_dir is None:
        return []

    items: List[Dict[str, Any]] = []
    seen_files = set()
    for spec in BUNDLED_SFX_SPECS:
        spath = sfx_dir / spec["filename"]
        if spath.is_file():
            seen_files.add(spath.name.lower())
            items.append(
                {
                    "id": spec["id"],
                    "label": spec["label"],
                    "filename": spec["filename"],
                    "duration_ms": _probe_wav_duration_ms(spath, int(spec["duration_ms"])),
                    "path": str(spath),
                }
            )

    for extra in sorted(sfx_dir.iterdir(), key=lambda p: p.name.lower()):
        if extra.is_file() and extra.suffix.lower() == ".wav" and extra.name.lower() not in seen_files:
            items.append(
                {
                    "id": _norm_key(extra.stem),
                    "label": extra.stem.replace("_", " ").replace("-", " ").title(),
                    "filename": extra.name,
                    "duration_ms": _probe_wav_duration_ms(extra, 0),
                    "path": str(extra),
                }
            )
    return items


def resolve_sfx_path(
    preset_id: Optional[str],
    custom_path: Optional[str] = None,
) -> Optional[Path]:
    """Resolve a bundled SFX preset ID or custom audio path to an existing file."""
    raw_preset = (preset_id or "").strip().lower()
    if raw_preset in ("none", "off"):
        return None

    if not raw_preset or raw_preset == "custom":
        if custom_path:
            candidate = Path(str(custom_path).strip())
            if candidate.is_file() and candidate.suffix.lower() in _ALLOWED_AUDIO_EXTS:
                return candidate.resolve()
        return None

    key = _norm_key(raw_preset)
    if key.endswith("wav"):
        key = key[:-3]

    sfx_dir = get_bundled_sfx_dir()
    if sfx_dir is not None:
        spec = _SPEC_BY_ID.get(key)
        if spec:
            candidate = sfx_dir / spec["filename"]
            if candidate.is_file():
                return candidate

        for item in list_bundled_sfx():
            if key in (_norm_key(item["id"]), _norm_key(Path(item["filename"]).stem)):
                candidate = Path(item["path"])
                if candidate.is_file():
                    return candidate

    return None
