"""YouTube channel profile store, system browser discovery, native login, and upload locks."""

from __future__ import annotations

import ctypes
import csv
import io
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple

from .constants import SUBPROCESS_FLAGS, get_app_data_dir
from .session import _atomic_write_json, _is_within_root

YOUTUBE_STUDIO_URL = "https://studio.youtube.com"
_PROFILE_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{4,64}$")
_CHROMIUM_LOCK_NAMES = ("SingletonLock", "SingletonCookie", "SingletonSocket", "Lockfile")
_UPLOAD_LOCK_FILENAME = ".larc_upload.lock"

_ACCOUNTS_LOCK = threading.RLock()
_PENDING_LOCK = threading.RLock()
_PENDING_LOGINS: Dict[str, Dict[str, Any]] = {}
_PROFILE_THREAD_LOCKS_GUARD = threading.Lock()
_PROFILE_THREAD_LOCKS: Dict[str, threading.Lock] = {}


def _validate_profile_id(profile_id: str) -> str:
    pid = str(profile_id or "").strip()
    if not _PROFILE_ID_RE.fullmatch(pid):
        raise ValueError(
            f"Invalid profile_id {profile_id!r}: must match ^[a-zA-Z0-9_-]{{4,64}}$."
        )
    return pid


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def get_youtube_profiles_dir() -> Path:
    """Return the persistent directory holding isolated YouTube Chromium profiles."""
    path = get_app_data_dir() / "youtube_profiles"
    path.mkdir(parents=True, exist_ok=True)
    return path


def get_youtube_accounts_path() -> Path:
    """Return the persisted ``youtube_accounts.json`` index file path."""
    return get_app_data_dir() / "youtube_accounts.json"


def get_youtube_pending_logins_path() -> Path:
    """Return the persisted ``youtube_pending_logins.json`` state file path."""
    return get_app_data_dir() / "youtube_pending_logins.json"


def _dedupe_paths(items: List[Optional[str | Path]]) -> List[Path]:
    seen: set[str] = set()
    result: List[Path] = []
    for item in items:
        if not item:
            continue
        raw = str(item).strip()
        if not raw:
            continue
        p = Path(raw)
        key = os.path.normcase(str(p))
        if key not in seen:
            seen.add(key)
            result.append(p)
    return result


def _candidate_browser_paths() -> Dict[str, List[Path]]:
    """Return candidate executable paths for Microsoft Edge and Google Chrome."""
    if sys.platform == "win32":
        pf_x86 = os.environ.get("ProgramFiles(x86)", "")
        pf = os.environ.get("ProgramFiles", "")
        local_app = os.environ.get("LOCALAPPDATA", "")

        edge_candidates: List[Optional[str | Path]] = [
            Path(pf_x86) / "Microsoft" / "Edge" / "Application" / "msedge.exe" if pf_x86 else None,
            Path(pf) / "Microsoft" / "Edge" / "Application" / "msedge.exe" if pf else None,
            Path(local_app) / "Microsoft" / "Edge" / "Application" / "msedge.exe" if local_app else None,
            shutil.which("msedge"),
        ]
        chrome_candidates: List[Optional[str | Path]] = [
            Path(pf) / "Google" / "Chrome" / "Application" / "chrome.exe" if pf else None,
            Path(pf_x86) / "Google" / "Chrome" / "Application" / "chrome.exe" if pf_x86 else None,
            Path(local_app) / "Google" / "Chrome" / "Application" / "chrome.exe" if local_app else None,
            shutil.which("chrome"),
        ]
        return {
            "msedge": _dedupe_paths(edge_candidates),
            "chrome": _dedupe_paths(chrome_candidates),
        }

    if sys.platform == "darwin":
        return {
            "msedge": _dedupe_paths(
                [
                    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
                    shutil.which("msedge"),
                ]
            ),
            "chrome": _dedupe_paths(
                [
                    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                    shutil.which("google-chrome"),
                    shutil.which("chrome"),
                ]
            ),
        }

    return {
        "msedge": _dedupe_paths(
            [
                shutil.which("microsoft-edge"),
                shutil.which("microsoft-edge-stable"),
                shutil.which("msedge"),
                "/usr/bin/microsoft-edge",
            ]
        ),
        "chrome": _dedupe_paths(
            [
                shutil.which("google-chrome"),
                shutil.which("google-chrome-stable"),
                shutil.which("chrome"),
                "/usr/bin/google-chrome",
            ]
        ),
    }


def detect_system_browsers(preferred: Optional[str] = None) -> Dict[str, Any]:
    """Detect installed system Edge/Chrome executables without downloading Chromium."""
    candidates = _candidate_browser_paths()
    found: Dict[str, str] = {}
    detected: List[str] = []

    for channel in ("msedge", "chrome"):
        for path in candidates.get(channel, []):
            try:
                if path.is_file():
                    found[channel] = str(path)
                    detected.append(channel)
                    break
            except OSError:
                continue

    pref = str(preferred or "").strip().lower()
    if pref in found:
        selected = pref
    elif "msedge" in found:
        selected = "msedge"
    elif "chrome" in found:
        selected = "chrome"
    else:
        selected = ""

    return {
        "available": bool(selected),
        "browserChannel": selected,
        "browserPath": found.get(selected, ""),
        "detectedBrowsers": detected,
    }


def _normalize_account(record: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": str(record.get("id") or "").strip(),
        "channelId": str(record.get("channelId") or "").strip(),
        "channelName": str(record.get("channelName") or "").strip(),
        "handle": str(record.get("handle") or "").strip(),
        "avatarUrl": str(record.get("avatarUrl") or "").strip(),
        "profileDir": str(record.get("profileDir") or "").strip(),
        "browserChannel": str(record.get("browserChannel") or "").strip(),
        "isDefault": bool(record.get("isDefault", False)),
        "connectedAt": str(record.get("connectedAt") or "").strip(),
    }


def _load_accounts_locked() -> List[Dict[str, Any]]:
    path = get_youtube_accounts_path()
    if not path.is_file():
        return []
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return []
    if not isinstance(payload, dict):
        return []
    raw_accounts = payload.get("accounts")
    if not isinstance(raw_accounts, list):
        return []
    return [_normalize_account(item) for item in raw_accounts if isinstance(item, dict)]


def _save_accounts_locked(accounts: List[Dict[str, Any]]) -> None:
    _atomic_write_json(get_youtube_accounts_path(), {"accounts": accounts})


def _normalize_pending_login(profile_id: str, record: Dict[str, Any]) -> Dict[str, Any]:
    raw_pid = record.get("pid", 0)
    try:
        pid_val = int(raw_pid or 0)
    except (TypeError, ValueError):
        pid_val = 0
    raw_account = record.get("accountId")
    account_id = str(raw_account).strip() or None if raw_account is not None else None
    return {
        "profileId": str(record.get("profileId") or profile_id).strip() or profile_id,
        "profileDir": str(record.get("profileDir") or "").strip(),
        "pid": pid_val,
        "browserChannel": str(record.get("browserChannel") or "").strip().lower(),
        "browserPath": str(record.get("browserPath") or "").strip(),
        "accountId": account_id,
        "createdAt": str(record.get("createdAt") or "").strip(),
    }


def _load_pending_logins_locked() -> Dict[str, Dict[str, Any]]:
    path = get_youtube_pending_logins_path()
    if not path.is_file():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    if not isinstance(payload, dict):
        return {}
    raw_pending = payload.get("pending")
    if not isinstance(raw_pending, dict):
        return {}
    result: Dict[str, Dict[str, Any]] = {}
    for key, val in raw_pending.items():
        pid_key = str(key or "").strip()
        if not _PROFILE_ID_RE.fullmatch(pid_key) or not isinstance(val, dict):
            continue
        result[pid_key] = _normalize_pending_login(pid_key, val)
    return result


def _save_pending_logins_locked(pending: Dict[str, Dict[str, Any]]) -> None:
    serialized = {
        k: _normalize_pending_login(k, v)
        for k, v in pending.items()
        if _PROFILE_ID_RE.fullmatch(str(k or "").strip()) and isinstance(v, dict)
    }
    _atomic_write_json(get_youtube_pending_logins_path(), {"pending": serialized})


def list_accounts() -> List[Dict[str, Any]]:
    """Return all connected YouTube accounts from ``youtube_accounts.json``."""
    with _ACCOUNTS_LOCK:
        return [dict(a) for a in _load_accounts_locked()]


def get_account(account_id: str) -> Optional[Dict[str, Any]]:
    """Return a single connected YouTube account by ``id``, or ``None``."""
    target_id = str(account_id or "").strip()
    if not target_id:
        return None
    with _ACCOUNTS_LOCK:
        for item in _load_accounts_locked():
            if item.get("id") == target_id:
                return dict(item)
    return None


def upsert_account(record: Dict[str, Any]) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    """Insert or update a YouTube channel account atomically, deduplicating by ``channelId``."""
    with _ACCOUNTS_LOCK:
        accounts = _load_accounts_locked()
        raw_id = str(record.get("id") or "").strip()
        validated_raw_id = _validate_profile_id(raw_id) if raw_id else ""
        channel_id = str(record.get("channelId") or "").strip()

        matched_indices = [
            idx
            for idx, item in enumerate(accounts)
            if (channel_id and item.get("channelId") == channel_id)
            or (validated_raw_id and item.get("id") == validated_raw_id)
        ]
        matched = [accounts[idx] for idx in matched_indices]
        if validated_raw_id:
            acc_id = validated_raw_id
        elif matched and str(matched[0].get("id") or "").strip():
            acc_id = str(matched[0]["id"]).strip()
        else:
            acc_id = f"yt_{uuid.uuid4().hex[:10]}"
        insert_at = matched_indices[0] if matched_indices else len(accounts)

        preserved_default = any(bool(item.get("isDefault")) for item in matched)
        remaining = [item for idx, item in enumerate(accounts) if idx not in matched_indices]

        if matched:
            is_default = bool(record.get("isDefault")) or preserved_default
        else:
            is_default = True if not remaining else bool(record.get("isDefault", False))

        if is_default:
            for item in remaining:
                item["isDefault"] = False
        elif remaining and not any(bool(item.get("isDefault")) for item in remaining):
            remaining[0]["isDefault"] = True

        connected_at = str(record.get("connectedAt") or "").strip() or _utc_now_iso()
        new_item = _normalize_account(
            {
                **record,
                "id": acc_id,
                "channelId": channel_id,
                "isDefault": is_default,
                "connectedAt": connected_at,
            }
        )

        remaining.insert(min(insert_at, len(remaining)), new_item)
        _save_accounts_locked(remaining)
        return dict(new_item), [dict(a) for a in remaining]


def set_default_account(account_id: str) -> List[Dict[str, Any]]:
    """Mark ``account_id`` as the single default YouTube account."""
    target_id = str(account_id or "").strip()
    if not target_id:
        raise ValueError("account_id is required.")
    with _ACCOUNTS_LOCK:
        accounts = _load_accounts_locked()
        if not any(item.get("id") == target_id for item in accounts):
            raise ValueError(f"YouTube account not found: {target_id}")
        for item in accounts:
            item["isDefault"] = item.get("id") == target_id
        _save_accounts_locked(accounts)
        return [dict(a) for a in accounts]


def _safe_resolve(path_str: str) -> Optional[Path]:
    raw = str(path_str or "").strip()
    if not raw:
        return None
    try:
        return Path(raw).resolve()
    except OSError:
        return None


def disconnect_account(account_id: str) -> Tuple[bool, List[Dict[str, Any]]]:
    """Remove an account from ``youtube_accounts.json`` and delete its contained profile dir."""
    target_id = str(account_id or "").strip()
    with _ACCOUNTS_LOCK:
        accounts = _load_accounts_locked()
        target = next((item for item in accounts if item.get("id") == target_id), None)
        if target is None:
            return False, [dict(a) for a in accounts]

        # Close any pending login bound to this account or its profile directory
        pending_ids: List[str] = []
        target_pdir_resolved = _safe_resolve(target.get("profileDir", ""))
        with _PENDING_LOCK:
            disk_pending = _load_pending_logins_locked()
            combined_pending: Dict[str, Dict[str, Any]] = {**disk_pending, **_PENDING_LOGINS}
            for pid, entry in combined_pending.items():
                entry_pdir = _safe_resolve(entry.get("profileDir", ""))
                if (
                    pid == target_id
                    or entry.get("accountId") == target_id
                    or (target_pdir_resolved is not None and entry_pdir == target_pdir_resolved)
                ):
                    pending_ids.append(pid)
        for pid in pending_ids:
            close_pending_login(pid)
        if _PROFILE_ID_RE.fullmatch(target_id) and target_id not in pending_ids:
            close_pending_login(target_id)

        remaining = [item for item in accounts if item.get("id") != target_id]
        if target.get("isDefault") and remaining and not any(a.get("isDefault") for a in remaining):
            remaining[0]["isDefault"] = True

        _save_accounts_locked(remaining)

        profiles_root = get_youtube_profiles_dir()
        raw_pdir = str(target.get("profileDir") or "").strip()
        if raw_pdir:
            pdir = Path(raw_pdir)
            if _is_within_root(pdir, profiles_root) and pdir.is_dir():
                resolved_pdir = _safe_resolve(raw_pdir)
                still_referenced = any(
                    resolved_pdir is not None and _safe_resolve(a.get("profileDir", "")) == resolved_pdir
                    for a in remaining
                )
                if not still_referenced:
                    shutil.rmtree(pdir, ignore_errors=True)

        return True, [dict(a) for a in remaining]


def begin_native_login(
    account_id: Optional[str] = None,
    browser_channel: Optional[str] = None,
) -> Dict[str, Any]:
    """Launch system Edge/Chrome without ``--enable-automation`` for clean Google Sign-In."""
    profiles_root = get_youtube_profiles_dir()
    preferred = str(browser_channel or "").strip().lower() or None

    if account_id:
        existing = get_account(account_id)
        if existing is None:
            raise ValueError(f"YouTube account not found: {account_id}")
        profile_id = _validate_profile_id(existing["id"])
        raw_pdir = str(existing.get("profileDir") or "").strip()
        pdir_candidate = Path(raw_pdir) if raw_pdir else (profiles_root / profile_id)
        if not _is_within_root(pdir_candidate, profiles_root):
            pdir_candidate = profiles_root / profile_id
        profile_dir = pdir_candidate
        if preferred is None:
            existing_ch = str(existing.get("browserChannel") or "").strip().lower()
            preferred = existing_ch or None
    else:
        profile_id = f"yt_{uuid.uuid4().hex[:10]}"
        profile_dir = profiles_root / profile_id

    if not _is_within_root(profile_dir, profiles_root):
        raise PermissionError("Refusing to create YouTube profile outside youtube_profiles directory.")

    browser_info = detect_system_browsers(preferred=preferred)
    if not browser_info["available"]:
        raise RuntimeError(
            "Neither Microsoft Edge nor Google Chrome was found on this system. "
            "Install Microsoft Edge or Google Chrome to connect a YouTube channel."
        )

    close_pending_login(profile_id)
    profile_dir.mkdir(parents=True, exist_ok=True)

    cmd = [
        browser_info["browserPath"],
        f"--user-data-dir={profile_dir}",
        "--no-first-run",
        "--no-default-browser-check",
        YOUTUBE_STUDIO_URL,
    ]
    proc = subprocess.Popen(
        cmd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    pid = int(getattr(proc, "pid", 0) or 0)

    created_at = _utc_now_iso()
    disk_record: Dict[str, Any] = {
        "profileId": profile_id,
        "profileDir": str(profile_dir),
        "pid": pid,
        "browserChannel": browser_info["browserChannel"],
        "browserPath": browser_info["browserPath"],
        "accountId": account_id,
        "createdAt": created_at,
    }
    with _ACCOUNTS_LOCK:
        with _PENDING_LOCK:
            _PENDING_LOGINS[profile_id] = {
                **disk_record,
                "proc": proc,
            }
            pending_map = _load_pending_logins_locked()
            pending_map[profile_id] = disk_record
            _save_pending_logins_locked(pending_map)

    return {
        "profileId": profile_id,
        "profileDir": str(profile_dir),
        "browserChannel": browser_info["browserChannel"],
        "browserPath": browser_info["browserPath"],
        "pid": pid,
        "accountId": account_id,
    }


def _run_taskkill(args: List[str]) -> bool:
    try:
        res = subprocess.run(
            ["taskkill", *args],
            capture_output=True,
            text=True,
            creationflags=SUBPROCESS_FLAGS,
            timeout=5,
        )
        return res.returncode == 0
    except Exception:
        return False


def _wait_for_pid_exit(pid: int, deadline: float, proc: Any = None) -> bool:
    while True:
        if proc is not None and proc.poll() is not None:
            return True
        if not _is_pid_alive(pid):
            return True
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return False
        time.sleep(min(0.05, max(0.01, remaining)))


def _get_process_image_name_win32(pid: int) -> str:
    from ctypes import wintypes

    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    k32 = _get_win32_kernel32()
    ctypes.set_last_error(0)
    handle = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
    if handle:
        try:
            buf_len = wintypes.DWORD(1024)
            buf = ctypes.create_unicode_buffer(buf_len.value)
            if k32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(buf_len)):
                name = Path(buf.value).name.strip().lower()
                if name:
                    return name
        finally:
            k32.CloseHandle(handle)

    try:
        res = subprocess.run(
            ["tasklist", "/FI", f"PID eq {int(pid)}", "/FO", "CSV", "/NH"],
            capture_output=True,
            text=True,
            creationflags=SUBPROCESS_FLAGS,
            timeout=5,
        )
        if res.returncode == 0 and res.stdout:
            for row in csv.reader(io.StringIO(res.stdout)):
                if len(row) >= 2 and row[1].strip() == str(int(pid)):
                    return row[0].strip().lower()
    except Exception:
        pass
    return ""


def _pid_matches_browser(pid: int, browser_channel: Optional[str] = None) -> bool:
    """Verify ``pid`` still belongs to Edge/Chrome to guard against Windows PID reuse."""
    if pid <= 0:
        return False
    channel = str(browser_channel or "").strip().lower()
    if sys.platform == "win32":
        if channel == "msedge":
            expected = {"msedge.exe"}
        elif channel == "chrome":
            expected = {"chrome.exe"}
        elif not channel:
            expected = {"msedge.exe", "chrome.exe"}
        else:
            return False
        return _get_process_image_name_win32(pid) in expected

    comm = ""
    proc_comm = Path(f"/proc/{int(pid)}/comm")
    if proc_comm.is_file():
        try:
            comm = proc_comm.read_text(encoding="utf-8", errors="ignore").strip().lower()
        except OSError:
            comm = ""
    if not comm:
        try:
            res = subprocess.run(
                ["ps", "-p", str(int(pid)), "-o", "comm="],
                capture_output=True,
                text=True,
                timeout=5,
            )
            if res.returncode == 0:
                comm = res.stdout.strip().lower()
        except Exception:
            comm = ""
    if not comm:
        return False
    if channel == "msedge":
        return "edge" in comm or "msedge" in comm
    if channel == "chrome":
        return "chrome" in comm or "chromium" in comm
    if not channel:
        return any(tok in comm for tok in ("edge", "msedge", "chrome", "chromium"))
    return False


def _wait_for_chromium_lock_release(profile_dir: Path, deadline: float) -> None:
    if not profile_dir.is_dir():
        return
    while time.monotonic() < deadline:
        has_lock = any((profile_dir / name).exists() for name in _CHROMIUM_LOCK_NAMES)
        if not has_lock:
            return
        time.sleep(0.1)


def close_pending_login(profile_id: str, wait_sec: float = 3.0) -> bool:
    """Gracefully terminate only the tracked login browser PID for ``profile_id``."""
    pid_str = _validate_profile_id(profile_id)
    with _ACCOUNTS_LOCK:
        with _PENDING_LOCK:
            mem_entry = _PENDING_LOGINS.pop(pid_str, None)
            pending_map = _load_pending_logins_locked()
            disk_entry = pending_map.pop(pid_str, None)
            if disk_entry is not None:
                _save_pending_logins_locked(pending_map)

    entry = mem_entry or disk_entry
    if entry is None:
        return False

    proc = entry.get("proc")
    pid = int(entry.get("pid") or 0)
    browser_channel = str(entry.get("browserChannel") or "").strip().lower()
    raw_profile_dir = str(entry.get("profileDir") or "").strip()
    profile_dir = Path(raw_profile_dir) if raw_profile_dir else None
    deadline = time.monotonic() + max(0.0, wait_sec)

    if proc is not None and proc.poll() is None:
        if (
            sys.platform == "win32"
            and pid > 0
            and _is_pid_alive(pid)
            and _pid_matches_browser(pid, browser_channel)
        ):
            _run_taskkill(["/PID", str(pid)])
            graceful_deadline = min(deadline, time.monotonic() + min(2.0, max(0.05, wait_sec)))
            _wait_for_pid_exit(pid, graceful_deadline, proc=proc)

        if proc.poll() is None and (pid <= 0 or _is_pid_alive(pid) or not isinstance(proc, subprocess.Popen)):
            try:
                proc.terminate()
                proc.wait(timeout=min(1.0, max(0.1, deadline - time.monotonic())))
            except Exception:
                pass

        if proc.poll() is None:
            if (
                sys.platform == "win32"
                and pid > 0
                and _is_pid_alive(pid)
                and _pid_matches_browser(pid, browser_channel)
            ):
                _run_taskkill(["/F", "/T", "/PID", str(pid)])
                _wait_for_pid_exit(pid, deadline, proc=proc)
            else:
                try:
                    proc.kill()
                    proc.wait(timeout=1.0)
                except Exception:
                    pass
    elif proc is None and pid > 0 and _is_pid_alive(pid):
        if sys.platform == "win32":
            if _pid_matches_browser(pid, browser_channel):
                _run_taskkill(["/PID", str(pid)])
                graceful_deadline = min(deadline, time.monotonic() + min(2.0, max(0.05, wait_sec)))
                if not _wait_for_pid_exit(pid, graceful_deadline):
                    _run_taskkill(["/F", "/T", "/PID", str(pid)])
                    _wait_for_pid_exit(pid, deadline)
        elif _pid_matches_browser(pid, browser_channel):
            try:
                os.kill(pid, signal.SIGTERM)
            except OSError:
                pass
            graceful_deadline = min(deadline, time.monotonic() + min(2.0, max(0.05, wait_sec)))
            if not _wait_for_pid_exit(pid, graceful_deadline):
                try:
                    os.kill(pid, signal.SIGKILL)
                except OSError:
                    pass
                _wait_for_pid_exit(pid, deadline)

    if profile_dir is not None:
        _wait_for_chromium_lock_release(profile_dir, deadline)
    return True


def cancel_native_login(profile_id: str) -> Dict[str, Any]:
    """Close tracked login browser and delete uncommitted profile directory if unreferenced."""
    pid_str = _validate_profile_id(profile_id)
    with _ACCOUNTS_LOCK:
        with _PENDING_LOCK:
            entry = _PENDING_LOGINS.get(pid_str)
            if entry is None:
                entry = _load_pending_logins_locked().get(pid_str)
            entry_profile_dir = str(entry.get("profileDir") or "").strip() if entry else ""
            entry_account_id = entry.get("accountId") if entry else None

    was_pending = close_pending_login(pid_str)
    profiles_root = get_youtube_profiles_dir()
    pdir = Path(entry_profile_dir) if entry_profile_dir else (profiles_root / pid_str)

    accounts = list_accounts()
    resolved_pdir = _safe_resolve(str(pdir))
    referenced_by_account = bool(entry_account_id) or any(
        resolved_pdir is not None and _safe_resolve(a.get("profileDir", "")) == resolved_pdir
        for a in accounts
    )

    deleted_dir = False
    if not referenced_by_account and _is_within_root(pdir, profiles_root) and pdir.is_dir():
        shutil.rmtree(pdir, ignore_errors=True)
        deleted_dir = not pdir.exists()

    return {
        "cancelled": bool(was_pending or deleted_dir),
        "accounts": accounts,
    }


def _get_profile_thread_lock(resolved_path: Path) -> threading.Lock:
    key = os.path.normcase(str(resolved_path))
    with _PROFILE_THREAD_LOCKS_GUARD:
        lock = _PROFILE_THREAD_LOCKS.get(key)
        if lock is None:
            lock = threading.Lock()
            _PROFILE_THREAD_LOCKS[key] = lock
        return lock


_WIN32_K32: Optional[Any] = None


def _get_win32_kernel32() -> Any:
    global _WIN32_K32
    if _WIN32_K32 is not None:
        return _WIN32_K32
    from ctypes import wintypes

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k32.OpenProcess.restype = wintypes.HANDLE

    k32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    k32.GetExitCodeProcess.restype = wintypes.BOOL

    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    k32.CloseHandle.restype = wintypes.BOOL

    k32.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.LPWSTR,
        ctypes.POINTER(wintypes.DWORD),
    ]
    k32.QueryFullProcessImageNameW.restype = wintypes.BOOL

    _WIN32_K32 = k32
    return k32


def _is_pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if sys.platform == "win32":
        from ctypes import wintypes

        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        STILL_ACTIVE = 259
        ERROR_ACCESS_DENIED = 5
        k32 = _get_win32_kernel32()
        ctypes.set_last_error(0)
        handle = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
        if not handle:
            return ctypes.get_last_error() == ERROR_ACCESS_DENIED
        try:
            exit_code = wintypes.DWORD()
            if k32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                return exit_code.value == STILL_ACTIVE
            return True
        finally:
            k32.CloseHandle(handle)

    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def _is_lockfile_stale(lock_path: Path) -> bool:
    try:
        raw = lock_path.read_text(encoding="utf-8").strip()
    except OSError:
        return False

    if raw:
        try:
            data = json.loads(raw)
            if isinstance(data, dict) and "pid" in data:
                return not _is_pid_alive(int(data["pid"]))
        except Exception:
            first_line = raw.splitlines()[0].strip()
            if first_line.isdigit():
                return not _is_pid_alive(int(first_line))

    # Empty or corrupt lockfile: only treat as stale after a brief grace window
    try:
        age = time.time() - lock_path.stat().st_mtime
        return age > 5.0
    except OSError:
        return False


@contextmanager
def profile_upload_lock(
    profile_dir: str | Path,
    timeout_sec: float = 600.0,
) -> Iterator[None]:
    """Serialize uploads on ``profile_dir`` across threads and processes."""
    pdir = Path(profile_dir)
    pdir.mkdir(parents=True, exist_ok=True)
    resolved = pdir.resolve()
    thread_lock = _get_profile_thread_lock(resolved)

    timeout = max(0.0, float(timeout_sec))
    deadline = time.monotonic() + timeout

    acquired = (
        thread_lock.acquire(timeout=timeout)
        if timeout > 0
        else thread_lock.acquire(blocking=False)
    )
    if not acquired:
        raise TimeoutError(f"Another YouTube upload is already active for profile {resolved}.")

    lock_path = resolved / _UPLOAD_LOCK_FILENAME
    lock_created = False
    try:
        while True:
            try:
                fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_RDWR)
            except FileExistsError:
                if _is_lockfile_stale(lock_path):
                    try:
                        lock_path.unlink(missing_ok=True)
                        continue
                    except OSError:
                        pass
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError(
                        f"Timed out waiting for YouTube profile upload lock at {lock_path}."
                    )
                time.sleep(min(0.1, max(0.01, remaining)))
            else:
                try:
                    payload = json.dumps({"pid": os.getpid(), "created_at": time.time()})
                    os.write(fd, payload.encode("utf-8"))
                finally:
                    os.close(fd)
                lock_created = True
                break

        yield
    finally:
        if lock_created:
            try:
                lock_path.unlink(missing_ok=True)
            except OSError:
                pass
        thread_lock.release()
