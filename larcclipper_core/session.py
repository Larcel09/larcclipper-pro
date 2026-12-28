"""Persistent local clipping session and rendered clips storage."""

from __future__ import annotations

import json
import os
import shutil
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from .constants import get_app_data_dir, get_default_sessions_dir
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


def _atomic_write_json(target: Path, payload: Dict[str, Any]) -> None:
    """Atomically write JSON to ``target`` via a sibling temp file + fsync + ``os.replace``."""
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target.parent / f".{target.name}.tmp.{os.getpid()}.{uuid.uuid4().hex}"
    serialized = json.dumps(payload, indent=2, ensure_ascii=False)
    try:
        with tmp_path.open("w", encoding="utf-8") as fh:
            fh.write(serialized)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, target)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def save_session_data(session_dir: str | Path, payload: Dict[str, Any]) -> Path:
    """Persist ``session_data.json`` inside a session directory."""
    sdir = Path(session_dir)
    sdir.mkdir(parents=True, exist_ok=True)
    data = dict(payload)
    data["session_id"] = sdir.name
    data["session_dir"] = str(sdir)
    if data.get("source_url") and not data.get("url"):
        data["url"] = data["source_url"]
    elif data.get("url") and not data.get("source_url"):
        data["source_url"] = data["url"]
    data["updated_at"] = int(time.time())
    data.setdefault("created_at", data["updated_at"])
    target = sdir / "session_data.json"
    _atomic_write_json(target, data)
    return target


def load_session_data(session_dir: str | Path) -> Optional[Dict[str, Any]]:
    """Load ``session_data.json`` if present."""
    target = Path(session_dir) / "session_data.json"
    if not target.is_file():
        return None
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            if data.get("source_url") and not data.get("url"):
                data["url"] = data["source_url"]
            elif data.get("url") and not data.get("source_url"):
                data["source_url"] = data["url"]
        return data
    except Exception:
        return None


def list_sessions(sessions_root: Optional[str | Path] = None) -> List[Dict[str, Any]]:
    """Return all saved sessions sorted newest first with their clip counts."""
    root = Path(sessions_root) if sessions_root is not None else get_default_sessions_dir()
    if not root.is_dir():
        return []

    dir_entries: List[tuple[float, Path]] = []
    try:
        with os.scandir(root) as it:
            for de in it:
                try:
                    if de.is_symlink() or not de.is_dir(follow_symlinks=False):
                        continue
                    mtime = de.stat(follow_symlinks=False).st_mtime
                    dir_entries.append((mtime, Path(de.path)))
                except OSError:
                    continue
    except OSError:
        return []

    dir_entries.sort(key=lambda item: item[0], reverse=True)

    sessions: List[Dict[str, Any]] = []
    for mtime, entry in dir_entries:
        data = load_session_data(entry)
        if data is None:
            continue
        clips_dir = entry / "clips"
        clip_count = 0
        if clips_dir.is_dir() and not clips_dir.is_symlink():
            try:
                with os.scandir(clips_dir) as cit:
                    for ce in cit:
                        try:
                            if not ce.is_symlink() and ce.is_dir(follow_symlinks=False):
                                if (Path(ce.path) / "master.mp4").is_file():
                                    clip_count += 1
                        except OSError:
                            continue
            except OSError:
                clip_count = 0
        mtime_int = int(mtime)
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
                "created_at": data.get("created_at", mtime_int),
                "updated_at": data.get("updated_at", mtime_int),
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
        if sdir.is_symlink() or not sdir.is_dir():
            continue
        clips_dir = sdir / "clips"
        if not clips_dir.is_dir() or clips_dir.is_symlink():
            continue
        for cdir in clips_dir.iterdir():
            if cdir.is_symlink() or not cdir.is_dir():
                continue
            master = cdir / "master.mp4"
            meta_file = cdir / "data.json"
            if master.is_symlink() or meta_file.is_symlink() or not master.is_file() or not meta_file.is_file():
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


def _is_within_root(target: Path, root: Optional[str | Path]) -> bool:
    effective_root = Path(root) if root is not None else get_default_sessions_dir()
    try:
        resolved_target = target.resolve()
        resolved_root = effective_root.resolve()
        return resolved_target != resolved_root and resolved_target.is_relative_to(resolved_root)
    except (OSError, ValueError):
        return False


def save_session_highlights(
    session_dir: str | Path,
    highlights: List[Dict[str, Any]],
    sessions_root: Optional[str | Path] = None,
) -> Dict[str, Any]:
    """Atomically update ``highlights`` inside ``session_data.json`` while preserving all metadata."""
    raw_dir = str(session_dir).strip()
    if not raw_dir:
        raise ValueError("session_dir is required.")
    if not isinstance(highlights, list):
        raise ValueError("highlights must be a list.")

    target_dir = Path(raw_dir)
    if not _is_within_root(target_dir, sessions_root):
        raise PermissionError(
            "Access denied: session_dir resolves outside configured sessions directory."
        )
    if not target_dir.is_dir():
        raise FileNotFoundError(f"Session directory not found: {session_dir}")

    existing = load_session_data(target_dir)
    if not isinstance(existing, dict):
        raise FileNotFoundError(f"Session not found: {session_dir}")

    updated = dict(existing)
    updated["highlights"] = list(highlights)
    updated["updated_at"] = int(time.time())
    updated.setdefault("session_id", target_dir.name)
    updated.setdefault("session_dir", str(target_dir))
    updated.setdefault("created_at", updated["updated_at"])
    if updated.get("source_url") and not updated.get("url"):
        updated["url"] = updated["source_url"]
    elif updated.get("url") and not updated.get("source_url"):
        updated["source_url"] = updated["url"]

    _atomic_write_json(target_dir / "session_data.json", updated)
    return updated


VALID_CLIP_PUBLISH_STATUSES = ("rendered", "scheduled", "posted")


def update_clip_publish_metadata(
    clip_dir: str | Path,
    *,
    status: str,
    channel_id: str = "",
    account_id: str = "",
    youtube_url: str = "",
    visibility: str = "",
    scheduled_at: Optional[str] = None,
    sessions_root: Optional[str | Path] = None,
) -> Dict[str, Any]:
    """Atomically persist YouTube publish metadata into a clip's ``data.json``."""
    raw_dir = str(clip_dir).strip()
    if not raw_dir:
        raise ValueError("clip_dir is required.")
    if status not in VALID_CLIP_PUBLISH_STATUSES:
        raise ValueError(
            f"Invalid publish status {status!r}: expected one of {VALID_CLIP_PUBLISH_STATUSES}."
        )

    target = Path(raw_dir)
    if not _is_within_root(target, sessions_root):
        raise PermissionError(
            "Access denied: clip_dir resolves outside configured sessions directory."
        )

    meta_file = target / "data.json"
    if not target.is_dir() or not meta_file.is_file():
        raise FileNotFoundError(f"Clip metadata not found: {clip_dir}")

    existing = json.loads(meta_file.read_text(encoding="utf-8"))
    if not isinstance(existing, dict):
        raise ValueError(f"Invalid clip metadata JSON in {meta_file}")

    updated = dict(existing)
    updated["publish_status"] = status
    updated["youtube_channel_id"] = str(channel_id or "")
    updated["youtube_account_id"] = str(account_id or "")
    updated["youtube_url"] = str(youtube_url or "")
    updated["youtube_visibility"] = str(visibility or "")
    updated["scheduled_at"] = scheduled_at
    updated["published_at"] = int(time.time()) if status in ("scheduled", "posted") else None

    _atomic_write_json(meta_file, updated)
    return updated


def delete_clip(clip_dir: str | Path, sessions_root: Optional[str | Path] = None) -> bool:
    target = Path(clip_dir)
    if target.is_symlink() or not _is_within_root(target, sessions_root):
        return False
    if target.is_dir() and (target / "data.json").is_file():
        shutil.rmtree(target, ignore_errors=True)
        return not target.exists()
    return False


def delete_session(session_dir: str | Path, sessions_root: Optional[str | Path] = None) -> bool:
    target = Path(session_dir)
    if target.is_symlink() or not _is_within_root(target, sessions_root):
        return False
    if target.is_dir() and (target / "session_data.json").is_file():
        shutil.rmtree(target, ignore_errors=True)
        return not target.exists()
    return False


def _collect_temp_cache_targets(sessions_root: Optional[str | Path] = None) -> List[Path]:
    root = Path(sessions_root) if sessions_root is not None else get_default_sessions_dir()
    targets: List[Path] = []
    if root.is_dir():
        for sdir in root.iterdir():
            if sdir.is_symlink() or not sdir.is_dir():
                continue
            for session_tmp in ("proxy.mp4", "source_full.mp4"):
                tf = sdir / session_tmp
                if not tf.is_symlink() and tf.is_file():
                    targets.append(tf)
            thumbs = sdir / "thumbs"
            if thumbs.is_dir() and not thumbs.is_symlink():
                for p in thumbs.rglob("*"):
                    if not p.is_symlink() and p.is_file() and _is_within_root(p, thumbs):
                        targets.append(p)
            clips_dir = sdir / "clips"
            if clips_dir.is_dir() and not clips_dir.is_symlink():
                for cdir in clips_dir.iterdir():
                    if cdir.is_symlink() or not cdir.is_dir():
                        continue
                    for tmp_name in ("source_segment.mp4", "reframed.mp4"):
                        tf = cdir / tmp_name
                        if not tf.is_symlink() and tf.is_file():
                            targets.append(tf)
    if sessions_root is None:
        tts_temp = get_app_data_dir() / "temp"
        if tts_temp.is_dir() and not tts_temp.is_symlink():
            for tf in tts_temp.glob("tts_preview_*.mp3"):
                if not tf.is_symlink() and tf.is_file():
                    targets.append(tf)
    return targets


def get_storage_stats(sessions_root: Optional[str | Path] = None) -> Dict[str, Any]:
    """Compute real disk footprint of temporary preview proxies and intermediate files."""
    root = Path(sessions_root) if sessions_root is not None else get_default_sessions_dir()
    targets = _collect_temp_cache_targets(sessions_root)
    total_bytes = 0
    for f in targets:
        try:
            total_bytes += f.stat().st_size
        except OSError:
            pass
    return {
        "sessions_dir": str(root),
        "temp_files_count": len(targets),
        "temp_size_bytes": total_bytes,
        "temp_size_mb": round(total_bytes / (1024 * 1024), 2),
    }


def clear_temp_cache(sessions_root: Optional[str | Path] = None) -> Dict[str, Any]:
    """Remove temporary proxy videos, filmstrip thumbs, TTS previews, and intermediate render files."""
    root = Path(sessions_root) if sessions_root is not None else get_default_sessions_dir()
    targets = _collect_temp_cache_targets(sessions_root)
    freed = 0
    removed = 0
    for f in targets:
        try:
            if f.is_symlink():
                continue
            size = f.stat().st_size
            f.unlink(missing_ok=True)
            freed += size
            removed += 1
        except OSError:
            pass
    # Also prune empty thumbs directories and clear proxy_path references in session_data.json
    if root.is_dir():
        for sdir in root.iterdir():
            if sdir.is_symlink() or not sdir.is_dir():
                continue
            thumbs = sdir / "thumbs"
            if thumbs.is_dir() and not thumbs.is_symlink():
                try:
                    shutil.rmtree(thumbs, ignore_errors=True)
                except OSError:
                    pass
            sdata = load_session_data(sdir)
            if isinstance(sdata, dict) and (sdata.get("proxy_path") or sdata.get("thumbs")):
                sdata["proxy_path"] = None
                sdata["thumbs"] = []
                save_session_data(sdir, sdata)
    return {
        "freed_bytes": freed,
        "freed_mb": round(freed / (1024 * 1024), 2),
        "removed_files": removed,
    }
