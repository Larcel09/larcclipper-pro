"""Netscape cookies.txt validation and local persistence for YouTube auth."""

from __future__ import annotations

import os
import sys
import uuid
from pathlib import Path
from typing import Any, Dict, Optional

from .constants import get_cookies_path


def validate_cookies_text(content: str) -> Dict[str, Any]:
    """Validate Netscape HTTP Cookie File format and detect YouTube/Google domains."""
    if not content or not content.strip():
        return {
            "valid": False,
            "cookie_count": 0,
            "has_youtube": False,
            "has_google": False,
            "error": "Cookies file is empty.",
        }

    lines = content.splitlines()
    cookie_count = 0
    malformed = 0
    has_youtube = False
    has_google = False

    for raw_line in lines:
        line = raw_line.strip()
        if not line:
            continue
        # Netscape HttpOnly cookies use the #HttpOnly_ prefix on valid cookie rows
        if line.startswith("#HttpOnly_"):
            line = line[len("#HttpOnly_"):]
        elif line.startswith("#"):
            continue

        cols = line.split("\t")
        if len(cols) >= 7:
            domain = cols[0].lower()
            cookie_count += 1
            if "youtube.com" in domain or "youtu.be" in domain:
                has_youtube = True
            if "google.com" in domain:
                has_google = True
        else:
            malformed += 1

    if cookie_count == 0:
        return {
            "valid": False,
            "cookie_count": 0,
            "has_youtube": False,
            "has_google": False,
            "error": (
                "No valid 7-column Netscape cookie entries found. "
                "Export cookies using a Netscape cookies.txt browser extension."
            ),
        }

    return {
        "valid": True,
        "cookie_count": cookie_count,
        "malformed_lines": malformed,
        "has_youtube": has_youtube,
        "has_google": has_google,
        "error": None,
    }


def save_cookies(content: str, path: Optional[str | Path] = None) -> Dict[str, Any]:
    """Validate and persist Netscape cookies.txt into AppData."""
    validation = validate_cookies_text(content)
    if not validation["valid"]:
        return {**validation, "saved": False, "path": None}

    target = Path(path) if path is not None else get_cookies_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    normalized = content.replace("\r\n", "\n")
    if not normalized.startswith("# Netscape HTTP Cookie File"):
        normalized = "# Netscape HTTP Cookie File\n" + normalized

    tmp_path = target.parent / f".{target.name}.tmp.{os.getpid()}.{uuid.uuid4().hex}"
    try:
        if sys.platform != "win32":
            fd = os.open(str(tmp_path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(normalized)
                fh.flush()
                os.fsync(fh.fileno())
        else:
            with tmp_path.open("w", encoding="utf-8") as fh:
                fh.write(normalized)
                fh.flush()
                os.fsync(fh.fileno())
        os.replace(tmp_path, target)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise

    return {
        **validation,
        "saved": True,
        "path": str(target),
    }


def load_cookies_status(path: Optional[str | Path] = None) -> Dict[str, Any]:
    """Inspect persisted cookies.txt status without leaking cookie values."""
    target = Path(path) if path is not None else get_cookies_path()
    if not target.is_file():
        return {
            "configured": False,
            "valid": False,
            "cookie_count": 0,
            "has_youtube": False,
            "has_google": False,
            "path": str(target),
            "error": None,
        }
    try:
        content = target.read_text(encoding="utf-8", errors="replace")
        res = validate_cookies_text(content)
        return {
            "configured": bool(res["valid"]),
            "path": str(target),
            **res,
        }
    except Exception as exc:
        return {
            "configured": False,
            "valid": False,
            "cookie_count": 0,
            "has_youtube": False,
            "has_google": False,
            "path": str(target),
            "error": str(exc),
        }


def clear_cookies(path: Optional[str | Path] = None) -> Dict[str, Any]:
    """Delete persisted cookies.txt if present."""
    target = Path(path) if path is not None else get_cookies_path()
    removed = False
    if target.is_file():
        target.unlink()
        removed = True
    return {"cleared": True, "removed": removed, "path": str(target)}
