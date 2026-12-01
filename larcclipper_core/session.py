"""Persistent local clipping session and rendered clips storage."""

from __future__ import annotations

import json
import shutil
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from .constants import get_default_sessions_dir
from .helpers import sanitize_filename


def create_session_dir(
    video_id: str,
    title: str = "",
    sessions_root: Optional[str | Path] = None,
) -> Path:
    """Create a fresh timestamped session folder under AppData/sessions."""
    root = Path(sessions_root) if sessions_root is not None else get_default_sessions_dir()
    root.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    slug = sanitize_filename(video_id or title or "session", max_len=36).replace(" ", "_")
    sdir = root / f"{stamp}_{slug}"
    sdir.mkdir(parents=True, exist_ok=True)
    return sdir


def save_session_data(session_dir: str | Path, payload: Dict[str, Any]) -> Path:
    """Persist ``session_data.json`` inside a session directory."""
    sdir = Path(session_dir)
    sdir.mkdir(parents=True, exist_ok=True)
    data = dict(payload)
    data["session_id"] = sdir.name
    data["session_dir"] = str(sdir)
    data["updated_at"] = int(time.time())
    data.setdefault("created_at", data["updated_at"])
    target = sdir / "session_data.json"
    target.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    return target


def load_session_data(session_dir: str | Path) -> Optional[Dict[str, Any]]:
    """Load ``session_data.json`` if present."""
    target = Path(session_dir) / "session_data.json"
    if not target.is_file():
        return None
    try:
        return json.loads(target.read_text(encoding="utf-8"))
    except Exception:
        return None


def list_sessions(sessions_root: Optional[str | Path] = None) -> List[Dict[str, Any]]:
    """Return all saved sessions sorted newest first with their clip counts."""
    root = Path(sessions_root) if sessions_root is not None else get_default_sessions_dir()
    if not root.is_dir():
        return []

    sessions: List[Dict[str, Any]] = []
    for entry in sorted(root.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
        if not entry.is_dir():
            continue
        data = load_session_data(entry)
        if data is None:
            continue
        clips_dir = entry / "clips"
        clip_count = (
            sum(1 for c in clips_dir.iterdir() if c.is_dir() and (c / "master.mp4").is_file())
            if clips_dir.is_dir()
            else 0
        )
        sessions.append(
            {
                "session_id": entry.name,
                "session_dir": str(entry),
                "video_id": data.get("video_id", ""),
                "source_url": data.get("source_url", ""),
                "title": data.get("title", entry.name),
                "channel": data.get("channel", ""),
                "thumbnail": data.get("thumbnail", ""),
                "duration": data.get("duration", 0.0),
                "proxy_path": data.get("proxy_path"),
                "highlight_count": len(data.get("highlights") or []),
                "clip_count": clip_count,
                "created_at": data.get("created_at", int(entry.stat().st_mtime)),
                "updated_at": data.get("updated_at", int(entry.stat().st_mtime)),
            }
        )
    return sessions


def list_all_clips(sessions_root: Optional[str | Path] = None) -> List[Dict[str, Any]]:
    """Return every rendered clip (``data.json`` + existing ``master.mp4``) across all sessions."""
    root = Path(sessions_root) if sessions_root is not None else get_default_sessions_dir()
    if not root.is_dir():
        return []

    clips: List[Dict[str, Any]] = []
    for sdir in root.iterdir():
        clips_dir = sdir / "clips"
        if not clips_dir.is_dir():
            continue
        for cdir in clips_dir.iterdir():
            if not cdir.is_dir():
                continue
            master = cdir / "master.mp4"
            meta_file = cdir / "data.json"
            if not master.is_file() or not meta_file.is_file():
                continue
            try:
                meta = json.loads(meta_file.read_text(encoding="utf-8"))
                meta["video_path"] = str(master)
                meta["clip_dir"] = str(cdir)
                meta["file_size_bytes"] = master.stat().st_size
                thumb = cdir / "thumb.jpg"
                meta["thumbnail_path"] = str(thumb) if thumb.is_file() else None
                clips.append(meta)
            except Exception:
                continue

    clips.sort(key=lambda c: int(c.get("created_at", 0)), reverse=True)
    return clips


def delete_clip(clip_dir: str | Path) -> bool:
    target = Path(clip_dir)
    if target.is_dir() and (target / "data.json").is_file():
        shutil.rmtree(target, ignore_errors=True)
        return not target.exists()
    return False


def delete_session(session_dir: str | Path) -> bool:
    target = Path(session_dir)
    if target.is_dir() and (target / "session_data.json").is_file():
        shutil.rmtree(target, ignore_errors=True)
        return not target.exists()
    return False
