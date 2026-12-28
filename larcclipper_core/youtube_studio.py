"""Playwright sync API automation engine for YouTube Studio verification & upload."""

from __future__ import annotations

import re
import time
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, Iterator, List, Optional, Sequence, Tuple
from urllib.parse import parse_qs, urlparse

from . import session, youtube_profiles
from .session import _is_within_root

YOUTUBE_STUDIO_URL = youtube_profiles.YOUTUBE_STUDIO_URL
YOUTUBE_TITLE_MAX_LEN = 100
YOUTUBE_DESC_MAX_LEN = 5000

_ALLOWED_STUDIO_HOSTS = frozenset(
    {"studio.youtube.com", "www.youtube.com", "youtube.com", "m.youtube.com"}
)
_ALLOWED_VIDEO_HOSTS = frozenset({"youtu.be", "youtube.com", "www.youtube.com"})
_GOOGLE_AUTH_HOSTS = frozenset(
    {"accounts.google.com", "myaccount.google.com", "gds.google.com"}
)
_CHANNEL_ID_STRICT_RE = re.compile(r"/channel/(UC[a-zA-Z0-9_-]+)")
_CHANNEL_ID_FALLBACK_RE = re.compile(r"/channel/([^/?#]+)")
_CHANNEL_ID_SAFE_RE = re.compile(r"^[a-zA-Z0-9_-]{4,64}$")
_VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{3,64}$")
_TRUSTED_AVATAR_HOSTS = frozenset(
    {"yt3.ggpht.com", "yt3.googleusercontent.com", "lh3.googleusercontent.com"}
)


def _sanitize_avatar_url(raw_url: str) -> str:
    candidate = str(raw_url or "").strip()
    if not candidate:
        return ""
    parsed = urlparse(candidate)
    host = (parsed.hostname or "").lower()
    if (
        parsed.scheme == "https"
        and host in _TRUSTED_AVATAR_HOSTS
        and not parsed.username
        and not parsed.password
    ):
        return candidate
    return ""


def _validate_channel_id(channel_id: str) -> str:
    cid = str(channel_id or "").strip()
    if not _CHANNEL_ID_SAFE_RE.fullmatch(cid):
        raise ValueError(f"Invalid YouTube channelId {channel_id!r}.")
    return cid
_EN_MONTH_ABBR = (
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "May",
    "Jun",
    "Jul",
    "Aug",
    "Sep",
    "Oct",
    "Nov",
    "Dec",
)

_YPP_KEYWORDS = (
    "monetization",
    "monetisasi",
    "ad suitability",
    "kesesuaian iklan",
    "self-certification",
    "sertifikasi mandiri",
)
_CREATE_BUTTON_SELECTORS = (
    "#create-icon",
    "ytcp-button#create-icon",
    'button[aria-label*="Create" i]',
    'button[aria-label*="Buat" i]',
    'ytcp-button[aria-label*="Create" i]',
)
_UPLOAD_MENU_SELECTORS = (
    "#text-item-0",
    "tp-yt-paper-item#text-item-0",
    'tp-yt-paper-item:has-text("Upload videos")',
    'tp-yt-paper-item:has-text("Upload video")',
    '[role="menuitem"]:has-text("Upload videos")',
    '[role="menuitem"]:has-text("Upload video")',
)
_TITLE_TEXTBOX_SELECTORS = (
    "#title-textarea #textbox",
    "ytcp-social-suggestions-textbox#title-textarea #textbox",
    '[aria-label*="Add a title" i]',
    '[aria-label*="Tambahkan judul" i]',
)
_TIME_INPUT_SELECTORS = (
    "#time-of-day-trigger input",
    "ytcp-time-of-day-picker input",
    'input[aria-label*="Time" i]',
    'input[aria-label*="Waktu" i]',
)
_SHARE_DIALOG_CLOSE_SELECTORS = (
    "ytcp-video-share-dialog #close-button",
    "ytcp-uploads-still-processing-dialog #close-button",
)
_SHARE_DIALOG_READY_SELECTORS = (
    "ytcp-video-share-dialog",
    "ytcp-video-share-dialog #close-button",
    "ytcp-uploads-still-processing-dialog",
    "ytcp-uploads-still-processing-dialog #close-button",
)
_SCOPED_VIDEO_URL_SELECTORS = (
    'ytcp-video-share-dialog a[href*="youtu.be/"]',
    'ytcp-video-share-dialog a[href*="youtube.com/shorts/"]',
    'ytcp-video-share-dialog a[href*="youtube.com/watch"]',
    "ytcp-video-share-dialog #share-url",
    "ytcp-video-share-dialog a",
    "#share-url",
)
_UNSCOPED_VIDEO_URL_SELECTORS = (
    'a[href*="youtu.be/"]',
    'a[href*="youtube.com/shorts/"]',
    'a[href*="youtube.com/watch"]',
)

ProgressCallback = Callable[[Dict[str, Any]], None]
LogCallback = Callable[[str], None]


def _default_playwright_factory() -> Any:
    """Import Playwright lazily so sidecar startup never incurs Playwright import cost."""
    from playwright.sync_api import sync_playwright

    return sync_playwright()


@contextmanager
def _open_playwright(factory: Optional[Any] = None) -> Iterator[Any]:
    target = factory or _default_playwright_factory
    cm = target() if callable(target) else target
    if hasattr(cm, "__enter__") and hasattr(cm, "__exit__"):
        with cm as pw:
            yield pw
    else:
        yield cm


def clamp_youtube_metadata(title: str, description: str) -> Tuple[str, str]:
    """Clamp YouTube video title (100 chars) and description (5000 chars)."""
    clean_title = str(title or "").strip()[:YOUTUBE_TITLE_MAX_LEN]
    clean_desc = str(description or "").strip()[:YOUTUBE_DESC_MAX_LEN]
    return clean_title, clean_desc


def extract_channel_id_from_url(url: str) -> str:
    """Extract a YouTube channel ID from a YouTube Studio or YouTube channel URL."""
    raw = str(url or "").strip()
    if not raw:
        return ""
    parsed = urlparse(raw)
    host = (parsed.netloc or "").lower()
    if host and host not in _ALLOWED_STUDIO_HOSTS:
        return ""
    path = parsed.path or ""
    match = _CHANNEL_ID_STRICT_RE.search(path)
    if match:
        return match.group(1)
    fallback = _CHANNEL_ID_FALLBACK_RE.search(path)
    if fallback:
        return fallback.group(1)
    return ""


def _normalize_single_video_url(raw_url: str) -> str:
    raw = str(raw_url or "").strip()
    if not raw:
        return ""
    parsed = urlparse(raw)
    if parsed.scheme.lower() != "https":
        return ""
    if parsed.username is not None or parsed.password is not None or parsed.port is not None:
        return ""
    host = parsed.netloc.lower()
    if host not in _ALLOWED_VIDEO_HOSTS:
        return ""

    parts = [part for part in parsed.path.split("/") if part]
    if host == "youtu.be":
        if len(parts) == 1 and _VIDEO_ID_RE.fullmatch(parts[0]):
            return f"https://youtu.be/{parts[0]}"
        return ""

    if len(parts) == 2 and parts[0] == "shorts" and _VIDEO_ID_RE.fullmatch(parts[1]):
        return f"https://{host}/shorts/{parts[1]}"

    if parsed.path == "/watch":
        qs = parse_qs(parsed.query)
        video_ids = qs.get("v") or []
        if video_ids and _VIDEO_ID_RE.fullmatch(video_ids[0]):
            return f"https://{host}/watch?v={video_ids[0]}"

    return ""


def extract_youtube_video_url(candidates: Iterable[str]) -> str:
    """Return the first canonical HTTPS YouTube video URL from ``candidates``, rejecting spoofed hosts."""
    for candidate in candidates:
        normalized = _normalize_single_video_url(candidate)
        if normalized:
            return normalized
    return ""


def parse_and_validate_schedule(
    schedule_iso: str,
    *,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Parse a local or ISO schedule timestamp, reject past times, and snap to 15-min slots."""
    raw = str(schedule_iso or "").strip()
    if not raw:
        raise ValueError("Schedule date and time is required.")

    if now is None:
        ref_now = datetime.now().astimezone()
    elif now.tzinfo is None:
        ref_now = now.replace(tzinfo=datetime.now().astimezone().tzinfo)
    else:
        ref_now = now
    local_tz = ref_now.tzinfo

    iso_input = f"{raw[:-1]}+00:00" if raw.endswith("Z") else raw
    try:
        parsed_dt = datetime.fromisoformat(iso_input)
    except ValueError as exc:
        raise ValueError(f"Invalid schedule timestamp: {schedule_iso!r}") from exc

    if parsed_dt.tzinfo is None:
        local_dt = parsed_dt.replace(tzinfo=local_tz)
    else:
        local_dt = parsed_dt.astimezone(local_tz)

    if local_dt <= ref_now:
        raise ValueError("Schedule time must be in the future.")

    snapped = local_dt.replace(second=0, microsecond=0)
    remainder = snapped.minute % 15
    if remainder != 0:
        snapped = snapped + timedelta(minutes=(15 - remainder))
    if snapped <= ref_now:
        snapped = snapped + timedelta(minutes=15)

    hour_24 = snapped.hour
    hour_12 = hour_24 % 12 or 12
    ampm = "AM" if hour_24 < 12 else "PM"

    return {
        "dt": snapped,
        "iso": snapped.isoformat(timespec="seconds"),
        "date_iso": snapped.strftime("%Y-%m-%d"),
        "date_us": f"{_EN_MONTH_ABBR[snapped.month - 1]} {snapped.day}, {snapped.year}",
        "time_24h": snapped.strftime("%H:%M"),
        "time_24h_dot": f"{snapped.hour:02d}.{snapped.minute:02d}",
        "time_12h": f"{hour_12}:{snapped.minute:02d} {ampm}",
    }


def _is_google_auth_url(url: str) -> bool:
    raw = str(url or "").strip()
    if not raw:
        return False
    parsed = urlparse(raw)
    host = (parsed.hostname or "").lower()
    if host in _GOOGLE_AUTH_HOSTS:
        return True
    path_lower = (parsed.path or "").lower()
    if host.endswith(".google.com") and any(
        marker in path_lower for marker in ("/signin", "/servicelogin", "/challenge")
    ):
        return True
    return False


def _is_profile_lock_error(exc: Exception) -> bool:
    lower = str(exc).lower()
    return any(
        tok in lower
        for tok in (
            "in use",
            "lock",
            "processsingleton",
            "singletonlock",
            "already running",
            "user data directory",
            "existing browser",
        )
    )


def _is_executable_not_found_error(exc: Exception) -> bool:
    lower = str(exc).lower()
    return any(
        tok in lower
        for tok in (
            "is not found",
            "doesn't exist",
            "does not exist",
            "not installed",
            "cannot find",
            "no such file",
            "executable doesn't exist",
            "chromium distribution",
        )
    )


def _launch_persistent_browser(
    pw: Any,
    profile_dir: Path,
    browser_channel: str,
    browser_path: str = "",
) -> Any:
    """Launch visible persistent Google Chrome context without anti-bot evasion flags."""
    common_kwargs: Dict[str, Any] = {
        "user_data_dir": str(profile_dir),
        "headless": False,
        "viewport": {"width": 1280, "height": 860},
    }
    try:
        return pw.chromium.launch_persistent_context(
            channel=browser_channel,
            **common_kwargs,
        )
    except Exception as exc:
        if _is_profile_lock_error(exc):
            raise RuntimeError(
                "Could not open the YouTube browser profile because another Google Chrome window is still using it. "
                "Please close the YouTube login browser window and try again."
            ) from exc

        clean_path = str(browser_path or "").strip()
        if clean_path and _is_executable_not_found_error(exc):
            try:
                return pw.chromium.launch_persistent_context(
                    executable_path=clean_path,
                    **common_kwargs,
                )
            except Exception as fallback_exc:
                if _is_profile_lock_error(fallback_exc):
                    raise RuntimeError(
                        "Could not open the YouTube browser profile because another Google Chrome window is still using it. "
                        "Please close the YouTube login browser window and try again."
                    ) from fallback_exc
                raise
        raise


def _ensure_page_open(page: Any) -> None:
    is_closed_fn = getattr(page, "is_closed", None)
    if callable(is_closed_fn):
        try:
            closed = bool(is_closed_fn())
        except Exception:
            closed = True
        if closed:
            raise RuntimeError(
                "YouTube Studio browser window was closed before upload completed."
            )


def _first_visible(page: Any, selectors: Sequence[str]) -> Optional[Any]:
    _ensure_page_open(page)
    for selector in selectors:
        try:
            loc = page.locator(selector).first
            if loc.count() > 0 and loc.is_visible():
                return loc
        except Exception:
            continue
    return None


def _click_first_visible(page: Any, selectors: Sequence[str]) -> bool:
    loc = _first_visible(page, selectors)
    if loc is None:
        return False
    loc.click()
    return True


def _is_locator_disabled(loc: Any) -> bool:
    try:
        disabled_attr = loc.get_attribute("disabled")
        if disabled_attr is not None and str(disabled_attr).lower() != "false":
            return True
    except Exception:
        pass
    try:
        aria_disabled = loc.get_attribute("aria-disabled")
        if aria_disabled is not None and str(aria_disabled).lower() == "true":
            return True
    except Exception:
        pass
    try:
        if hasattr(loc, "is_disabled") and loc.is_disabled():
            return True
    except Exception:
        pass
    try:
        if hasattr(loc, "is_enabled") and not loc.is_enabled():
            return True
    except Exception:
        pass
    return False


def _is_visibility_step_visible(page: Any) -> bool:
    return (
        _first_visible(
            page,
            (
                "#privacy-radios",
                'tp-yt-paper-radio-button[name="PUBLIC"]',
                '[name="PUBLIC"]',
                'tp-yt-paper-radio-button[name="SCHEDULE"]',
                "#second-container-expand-button",
                "#done-button",
            ),
        )
        is not None
    )


def _read_step_context_text(page: Any) -> str:
    snippets: List[str] = []
    for selector in (
        "ytcp-uploads-dialog h1",
        "#step-title",
        ".step-badge",
        "ytcp-uploads-dialog #dialog-title",
    ):
        try:
            loc = page.locator(selector).first
            if loc.count() > 0 and loc.is_visible():
                txt = str(loc.text_content() or "").strip()
                if txt:
                    snippets.append(txt)
        except Exception:
            continue
    return " ".join(snippets)


def _is_ypp_step_text(text: str) -> bool:
    lower = str(text or "").lower()
    return any(keyword in lower for keyword in _YPP_KEYWORDS)


def _extract_channel_metadata(page: Any, channel_id: str) -> Dict[str, str]:
    js = """(() => {
        const readText = (selectors) => {
            for (const sel of selectors) {
                try {
                    const el = document.querySelector(sel);
                    const val = el && (el.textContent || el.innerText || '').trim();
                    if (val) return val;
                } catch (e) {}
            }
            return '';
        };
        const readAttr = (selectors, attr) => {
            for (const sel of selectors) {
                try {
                    const el = document.querySelector(sel);
                    const val = el && el.getAttribute(attr);
                    if (val) return String(val).trim();
                } catch (e) {}
            }
            return '';
        };
        let channelName = readText([
            'ytcp-entity-page #entity-name',
            '#entity-name',
            '#channel-title',
            'ytcp-home-header #entity-name'
        ]);
        let handle = readText([
            '#channel-handle',
            'ytcp-entity-page #entity-subtitle'
        ]);
        if (handle && !handle.startsWith('@')) {
            const match = handle.match(/@[\\w.-]+/);
            handle = match ? match[0] : '';
        }
        let avatarUrl = readAttr([
            'ytcp-topbar-menu-button-renderer img',
            '#avatar-btn img',
            'ytcp-entity-page img[src*="ggpht"]',
            'img[src*="yt3.ggpht.com"]'
        ], 'src');
        let resolvedId = '';
        try {
            const cfg = window.ytcfg && (window.ytcfg.data_ || (window.ytcfg.get && window.ytcfg.get('CHANNEL_ID')));
            if (typeof cfg === 'string') resolvedId = cfg;
            else if (cfg && cfg.CHANNEL_ID) resolvedId = String(cfg.CHANNEL_ID);
        } catch (e) {}
        return { channelName, handle, avatarUrl, channelId: resolvedId };
    })()"""
    raw_meta: Dict[str, Any] = {}
    try:
        evaluated = page.evaluate(js)
        if isinstance(evaluated, dict):
            raw_meta = evaluated
    except Exception:
        raw_meta = {}

    name = str(raw_meta.get("channelName") or "").strip()
    handle = str(raw_meta.get("handle") or "").strip()
    avatar = _sanitize_avatar_url(str(raw_meta.get("avatarUrl") or ""))
    raw_resolved_id = str(raw_meta.get("channelId") or "").strip()
    resolved_id = (
        raw_resolved_id
        if _CHANNEL_ID_SAFE_RE.fullmatch(raw_resolved_id)
        else (channel_id if _CHANNEL_ID_SAFE_RE.fullmatch(channel_id) else "")
    )

    return {
        "channelId": resolved_id,
        "channelName": name or (f"YouTube Channel ({resolved_id})" if resolved_id else "YouTube Channel"),
        "handle": handle,
        "avatarUrl": avatar,
    }


def _resolve_profile_dir_for_confirm(
    profile_id: str,
    account_id: Optional[str],
    browser_channel: Optional[str],
) -> Tuple[str, Path, Optional[str]]:
    pid = youtube_profiles._validate_profile_id(profile_id)
    profiles_root = youtube_profiles.get_youtube_profiles_dir()
    preferred = str(browser_channel or "").strip().lower() or None

    if account_id:
        existing = youtube_profiles.get_account(account_id)
        if existing is None:
            raise ValueError(f"YouTube account not found: {account_id}")
        raw_pdir = str(existing.get("profileDir") or "").strip()
        pdir = Path(raw_pdir) if raw_pdir else (profiles_root / pid)
        if not _is_within_root(pdir, profiles_root):
            pdir = profiles_root / pid
        if preferred is None:
            existing_ch = str(existing.get("browserChannel") or "").strip().lower()
            preferred = existing_ch or None
    else:
        pdir = profiles_root / pid

    if not _is_within_root(pdir, profiles_root):
        raise PermissionError("Refusing to access YouTube profile outside youtube_profiles directory.")
    pdir.mkdir(parents=True, exist_ok=True)
    return pid, pdir, preferred


def _is_channel_name_hydrated(meta: Dict[str, str]) -> bool:
    name = str(meta.get("channelName") or "").strip()
    return bool(name) and name != "YouTube Channel" and not name.startswith("YouTube Channel (")


def confirm_youtube_channel(
    profile_id: str,
    *,
    account_id: Optional[str] = None,
    browser_channel: Optional[str] = None,
    meta_timeout_sec: float = 7.0,
    poll_interval_sec: float = 0.25,
    on_log: Optional[LogCallback] = None,
    _playwright_factory: Optional[Any] = None,
) -> Dict[str, Any]:
    """Verify signed-in Studio dashboard for ``profile_id`` and persist channel account metadata."""
    pid, profile_dir, preferred = _resolve_profile_dir_for_confirm(
        profile_id, account_id, browser_channel
    )

    browser_info = youtube_profiles.detect_system_browsers(preferred="chrome")
    if not browser_info["available"]:
        raise RuntimeError(
            "Google Chrome was not found on this system. "
            "Install Google Chrome to connect a YouTube channel."
        )
    resolved_channel = str(browser_info["browserChannel"])
    resolved_path = str(browser_info.get("browserPath") or "")

    youtube_profiles.close_pending_login(pid, wait_sec=3.0)
    if on_log:
        on_log(f"Verifying YouTube Studio channel session in {resolved_channel}...")

    poll_step = max(0.01, float(poll_interval_sec))
    with youtube_profiles.profile_upload_lock(profile_dir, timeout_sec=30.0):
        with _open_playwright(_playwright_factory) as pw:
            context = _launch_persistent_browser(
                pw, profile_dir, resolved_channel, browser_path=resolved_path
            )
            try:
                page = context.pages[0] if getattr(context, "pages", None) else context.new_page()
                page.goto(YOUTUBE_STUDIO_URL, wait_until="domcontentloaded", timeout=30_000)

                settle_deadline = time.monotonic() + 15.0
                _ensure_page_open(page)
                current_url = str(getattr(page, "url", "") or "")
                channel_id = extract_channel_id_from_url(current_url)

                while not channel_id and not _is_google_auth_url(current_url):
                    if time.monotonic() >= settle_deadline:
                        break
                    time.sleep(min(0.25, poll_step) if poll_step < 0.25 else 0.25)
                    _ensure_page_open(page)
                    current_url = str(getattr(page, "url", "") or "")
                    channel_id = extract_channel_id_from_url(current_url)

                if _is_google_auth_url(current_url):
                    raise RuntimeError(
                        "Sign in to your Google account in the opened browser window and switch to your "
                        "YouTube channel before confirming."
                    )

                meta_deadline = time.monotonic() + max(0.0, float(meta_timeout_sec))
                best_meta = {
                    "channelId": channel_id,
                    "channelName": f"YouTube Channel ({channel_id})" if channel_id else "YouTube Channel",
                    "handle": "",
                    "avatarUrl": "",
                }
                while True:
                    _ensure_page_open(page)
                    current_url = str(getattr(page, "url", "") or "")
                    if _is_google_auth_url(current_url):
                        raise RuntimeError(
                            "Sign in to your Google account in the opened browser window and switch to your "
                            "YouTube channel before confirming."
                        )
                    channel_id = extract_channel_id_from_url(current_url) or channel_id
                    candidate = _extract_channel_metadata(page, channel_id)
                    if candidate["channelId"]:
                        best_meta["channelId"] = candidate["channelId"]
                    if _is_channel_name_hydrated(candidate):
                        best_meta["channelName"] = candidate["channelName"]
                    elif not _is_channel_name_hydrated(best_meta):
                        best_meta["channelName"] = candidate["channelName"]
                    if candidate["handle"]:
                        best_meta["handle"] = candidate["handle"]
                    if candidate["avatarUrl"]:
                        best_meta["avatarUrl"] = candidate["avatarUrl"]

                    if _is_channel_name_hydrated(best_meta) and (
                        best_meta["handle"] or best_meta["avatarUrl"]
                    ):
                        break
                    if time.monotonic() >= meta_deadline:
                        break
                    time.sleep(poll_step)

                meta = best_meta
                final_channel_id = channel_id or meta["channelId"]
                if not final_channel_id:
                    raise RuntimeError(
                        "Sign in to YouTube Studio and open your target YouTube channel dashboard before confirming."
                    )

                record: Dict[str, Any] = {
                    "id": account_id or pid,
                    "channelId": final_channel_id,
                    "channelName": meta["channelName"],
                    "handle": meta["handle"],
                    "avatarUrl": meta["avatarUrl"],
                    "profileDir": str(profile_dir),
                    "browserChannel": resolved_channel,
                }
                saved_account, all_accounts = youtube_profiles.upsert_account(record)
                return {"account": saved_account, "accounts": all_accounts}
            finally:
                try:
                    context.close()
                except Exception:
                    pass


def _wait_for_studio_after_auth(
    page: Any,
    *,
    expected_channel_id: str,
    auth_timeout_sec: float,
    poll_interval: float,
    emit_progress: Callable[[str, float, str], None],
    log: Callable[[str], None],
) -> str:
    deadline = time.monotonic() + max(0.0, float(auth_timeout_sec))
    emitted_auth = False

    while True:
        _ensure_page_open(page)
        current_url = str(getattr(page, "url", "") or "")
        if _is_google_auth_url(current_url):
            if not emitted_auth:
                emitted_auth = True
                msg = (
                    "Google sign-in or verification required. Complete sign-in in the opened browser window."
                )
                emit_progress("waiting_user_auth", 10.0, msg)
                log(msg)
            if time.monotonic() >= deadline:
                raise TimeoutError(
                    "Timed out waiting for Google sign-in in the YouTube Studio browser window."
                )
            time.sleep(poll_interval)
            continue

        parsed = urlparse(current_url)
        if parsed.netloc.lower() == "studio.youtube.com":
            return extract_channel_id_from_url(current_url) or expected_channel_id

        if time.monotonic() >= deadline:
            raise TimeoutError(
                "Timed out waiting for YouTube Studio to finish loading."
            )
        time.sleep(poll_interval)


def _wait_for_upload_trigger_ready(page: Any, poll_interval: float) -> Optional[Any]:
    """Wait up to 15s for Polymer Create button or file input after domcontentloaded."""
    deadline = time.monotonic() + 15.0
    wait_step = min(0.25, poll_interval)
    while True:
        _ensure_page_open(page)
        if _first_visible(page, ('input[type="file"]',)) is not None:
            return None
        create_btn = _first_visible(page, _CREATE_BUTTON_SELECTORS)
        if create_btn is not None:
            return create_btn
        if time.monotonic() >= deadline:
            return None
        time.sleep(wait_step)


def _wait_for_file_input(page: Any, *, timeout_sec: float, poll_interval: float) -> Optional[Any]:
    deadline = time.monotonic() + timeout_sec
    wait_step = min(0.25, poll_interval)
    while True:
        _ensure_page_open(page)
        loc = page.locator('input[type="file"]').first
        if loc.count() > 0:
            return loc
        if time.monotonic() >= deadline:
            return None
        time.sleep(wait_step)


def _open_upload_and_attach(
    page: Any,
    *,
    channel_id: str,
    video_path: Path,
    poll_interval: float,
    emit_progress: Callable[[str, float, str], None],
) -> None:
    emit_progress("opening_upload", 15.0, "Opening YouTube Studio upload dialog...")
    create_btn = _wait_for_upload_trigger_ready(page, poll_interval)
    if _first_visible(page, ('input[type="file"]',)) is None and create_btn is not None:
        create_btn.click()
        menu_deadline = time.monotonic() + 5.0
        while time.monotonic() < menu_deadline:
            _ensure_page_open(page)
            if _click_first_visible(page, _UPLOAD_MENU_SELECTORS):
                break
            time.sleep(min(0.1, poll_interval))

    file_input = _wait_for_file_input(page, timeout_sec=5.0, poll_interval=poll_interval)
    if file_input is None:
        fallback_url = f"{YOUTUBE_STUDIO_URL}/channel/{channel_id}/videos/upload?d=ud"
        page.goto(fallback_url, wait_until="domcontentloaded", timeout=30_000)
        file_input = _wait_for_file_input(page, timeout_sec=15.0, poll_interval=poll_interval)
        if file_input is None:
            raise RuntimeError("Could not locate YouTube Studio file upload input.")

    emit_progress("uploading_file", 25.0, f"Attaching video {video_path.name}...")
    file_input.set_input_files(str(video_path))

    details_deadline = time.monotonic() + 15.0
    wait_step = min(0.25, poll_interval)
    while True:
        _ensure_page_open(page)
        if _first_visible(page, _TITLE_TEXTBOX_SELECTORS) is not None:
            return
        if time.monotonic() >= details_deadline:
            raise RuntimeError("Timed out waiting for YouTube Studio upload details form to mount.")
        time.sleep(wait_step)


def _fill_upload_details(page: Any, title: str, description: str) -> None:
    title_loc = _first_visible(page, _TITLE_TEXTBOX_SELECTORS)
    if title_loc is None:
        raise RuntimeError("Could not locate YouTube Studio title input.")
    title_loc.click()
    title_loc.fill(title)

    if description:
        desc_loc = _first_visible(
            page,
            (
                "#description-textarea #textbox",
                "ytcp-social-suggestions-textbox#description-textarea #textbox",
                '[aria-label*="Tell viewers about your video" i]',
                '[aria-label*="Jelaskan video" i]',
            ),
        )
        if desc_loc is not None:
            desc_loc.click()
            desc_loc.fill(description)

    kids_clicked = _click_first_visible(
        page,
        (
            'tp-yt-paper-radio-button[name="VIDEO_MADE_FOR_KIDS_NOT_MFK"]',
            '[name="VIDEO_MADE_FOR_KIDS_NOT_MFK"]',
            'tp-yt-paper-radio-button:has-text("not made for kids")',
            'tp-yt-paper-radio-button:has-text("tidak dibuat untuk anak")',
        ),
    )
    if not kids_clicked:
        raise RuntimeError("Could not select 'Not made for kids' option in YouTube Studio.")


def _advance_to_visibility(
    page: Any,
    *,
    user_action_timeout_sec: float,
    poll_interval: float,
    emit_progress: Callable[[str, float, str], None],
    log: Callable[[str], None],
) -> None:
    for step_idx in range(12):
        _ensure_page_open(page)
        if _is_visibility_step_visible(page):
            return

        emit_progress(
            "advancing_steps",
            55.0 + min(step_idx * 4.0, 15.0),
            "Advancing through YouTube Studio upload steps...",
        )

        next_btn = _first_visible(page, ("#next-button", "ytcp-button#next-button"))
        if next_btn is None:
            if _is_visibility_step_visible(page):
                return
            time.sleep(poll_interval)
            continue

        if _is_locator_disabled(next_btn):
            step_text = _read_step_context_text(page)
            action_msg = (
                "Creator action required in browser: complete Monetization / Ad Suitability in the "
                "YouTube Studio window so Next becomes enabled."
                if _is_ypp_step_text(step_text)
                else "Waiting for user action in YouTube Studio window before advancing to Visibility..."
            )
            emit_progress("waiting_user_action", 65.0, action_msg)
            log(action_msg)

            action_deadline = time.monotonic() + max(0.0, float(user_action_timeout_sec))
            while True:
                _ensure_page_open(page)
                if _is_visibility_step_visible(page):
                    return
                next_btn = _first_visible(page, ("#next-button", "ytcp-button#next-button"))
                if next_btn is not None and not _is_locator_disabled(next_btn):
                    break
                if time.monotonic() >= action_deadline:
                    raise TimeoutError(
                        "Timed out waiting for user action on YouTube Studio Monetization / Ad Suitability step."
                    )
                time.sleep(poll_interval)

        if _is_visibility_step_visible(page):
            return
        prev_step_text = _read_step_context_text(page)
        next_btn.click()

        transition_deadline = time.monotonic() + min(1.0, max(0.05, poll_interval))
        while time.monotonic() < transition_deadline:
            _ensure_page_open(page)
            if _is_visibility_step_visible(page):
                return
            cur_btn = _first_visible(page, ("#next-button", "ytcp-button#next-button"))
            if cur_btn is not None and _is_locator_disabled(cur_btn):
                break
            if _read_step_context_text(page) != prev_step_text:
                break
            time.sleep(min(0.05, poll_interval))
        time.sleep(min(0.4, max(0.05, poll_interval)))

    if not _is_visibility_step_visible(page):
        raise RuntimeError("Could not reach the YouTube Studio Visibility step.")


def _normalize_time_text(value: str) -> str:
    cleaned = str(value or "").replace("\xa0", " ").replace("\u202f", " ")
    return re.sub(r"\s+", " ", cleaned).strip()


def _select_exact_time_option(page: Any, candidates: Sequence[str]) -> bool:
    unique_candidates = [c for c in dict.fromkeys(_normalize_time_text(x) for x in candidates) if c]
    if not unique_candidates:
        return False

    exact_selectors = tuple(f'tp-yt-paper-item:text-is("{val}")' for val in unique_candidates)
    if _click_first_visible(page, exact_selectors):
        return True

    target_set = set(unique_candidates)
    try:
        items = page.locator("tp-yt-paper-item")
        count = int(items.count()) if hasattr(items, "count") else 0
        if count > 0 and hasattr(items, "nth"):
            for idx in range(min(count, 200)):
                item = items.nth(idx)
                try:
                    if not item.is_visible():
                        continue
                    txt = _normalize_time_text(item.text_content() or "")
                    if txt in target_set:
                        item.click()
                        return True
                except Exception:
                    continue
    except Exception:
        pass
    return False


def _apply_visibility_or_schedule(
    page: Any,
    *,
    mode: str,
    visibility: str,
    schedule_info: Optional[Dict[str, Any]],
) -> None:
    if mode == "now":
        vis_selectors = {
            "public": (
                'tp-yt-paper-radio-button[name="PUBLIC"]',
                '[name="PUBLIC"]',
                'tp-yt-paper-radio-button:has-text("Public")',
                'tp-yt-paper-radio-button:has-text("Publik")',
            ),
            "unlisted": (
                'tp-yt-paper-radio-button[name="UNLISTED"]',
                '[name="UNLISTED"]',
                'tp-yt-paper-radio-button:has-text("Unlisted")',
                'tp-yt-paper-radio-button:has-text("Tidak publik")',
            ),
            "private": (
                'tp-yt-paper-radio-button[name="PRIVATE"]',
                '[name="PRIVATE"]',
                'tp-yt-paper-radio-button:has-text("Private")',
                'tp-yt-paper-radio-button:has-text("Pribadi")',
            ),
        }[visibility]
        if not _click_first_visible(page, vis_selectors):
            raise RuntimeError(f"Could not select {visibility!r} visibility in YouTube Studio.")
        return

    assert schedule_info is not None
    expanded = _click_first_visible(page, ("#second-container-expand-button",))
    schedule_radio = _first_visible(
        page,
        (
            'tp-yt-paper-radio-button[name="SCHEDULE"]',
            '[name="SCHEDULE"]',
            'tp-yt-paper-radio-button:has-text("Schedule")',
            'tp-yt-paper-radio-button:has-text("Jadwalkan")',
        ),
    )
    selected = False
    if schedule_radio is not None:
        aria_checked = str(schedule_radio.get_attribute("aria-checked") or "").lower()
        if aria_checked != "true":
            schedule_radio.click()
        selected = True
    if not expanded and not selected:
        raise RuntimeError("Could not expand or select Schedule in YouTube Studio.")

    date_input = _first_visible(
        page,
        (
            "ytcp-date-picker input",
            "#datepicker-trigger input",
            'input[aria-label*="Date" i]',
            'input[aria-label*="Tanggal" i]',
        ),
    )
    if date_input is None:
        _click_first_visible(page, ("#datepicker-trigger",))
        date_input = _first_visible(
            page,
            (
                "ytcp-date-picker input",
                "tp-yt-paper-dialog input",
                'input[aria-label*="Date" i]',
                'input[aria-label*="Tanggal" i]',
            ),
        )
    if date_input is None:
        raise RuntimeError("Could not locate YouTube Studio schedule date input.")
    date_input.click()
    date_input.fill(schedule_info["date_us"])
    date_input.press("Enter")

    time_candidates = (
        schedule_info["time_12h"],
        schedule_info["time_24h"],
        schedule_info.get("time_24h_dot") or schedule_info["time_24h"].replace(":", "."),
    )
    time_input = _first_visible(page, _TIME_INPUT_SELECTORS)
    if time_input is None:
        _click_first_visible(page, ("#time-of-day-trigger",))
        time_input = _first_visible(page, _TIME_INPUT_SELECTORS)

    if time_input is None:
        if not _select_exact_time_option(page, time_candidates):
            raise RuntimeError("Could not locate YouTube Studio schedule time input.")
        return

    time_input.click()
    try:
        time_input.fill(schedule_info["time_12h"])
        if not _select_exact_time_option(page, time_candidates):
            time_input.press("Enter")
    except Exception:
        if not _select_exact_time_option(page, time_candidates):
            raise


def _wait_for_upload_transfer(
    page: Any,
    *,
    upload_timeout_sec: float,
    poll_interval: float,
) -> None:
    deadline = time.monotonic() + max(1.0, float(upload_timeout_sec))
    while True:
        _ensure_page_open(page)
        progress_text = ""
        prog_loc = _first_visible(
            page,
            (
                "ytcp-video-upload-progress .progress-label",
                ".progress-label",
                "ytcp-video-upload-progress",
            ),
        )
        if prog_loc is not None:
            try:
                progress_text = str(prog_loc.text_content() or "").strip()
            except Exception:
                progress_text = ""

        lower_prog = progress_text.lower()
        still_uploading = any(
            tok in lower_prog for tok in ("uploading", "mengupload", "mengunggah")
        )
        done_btn = _first_visible(page, ("#done-button", "ytcp-button#done-button"))
        done_ready = done_btn is not None and not _is_locator_disabled(done_btn)

        if not still_uploading and done_ready:
            return
        if time.monotonic() >= deadline:
            raise TimeoutError("Timed out waiting for video upload transfer to finish in YouTube Studio.")
        time.sleep(poll_interval)


def _collect_video_url_candidates(
    page: Any, *, include_unscoped: bool = False
) -> List[str]:
    selectors: Sequence[str] = (
        (*_SCOPED_VIDEO_URL_SELECTORS, *_UNSCOPED_VIDEO_URL_SELECTORS)
        if include_unscoped
        else _SCOPED_VIDEO_URL_SELECTORS
    )
    candidates: List[str] = []
    for selector in selectors:
        try:
            loc = page.locator(selector).first
            if loc.count() == 0:
                continue
            href = loc.get_attribute("href")
            if href:
                candidates.append(str(href))
            if hasattr(loc, "input_value"):
                try:
                    val = loc.input_value()
                    if val:
                        candidates.append(str(val))
                except Exception:
                    pass
            txt = loc.text_content()
            if txt:
                candidates.append(str(txt))
        except Exception:
            continue
    return candidates


def _publish_and_capture_url(page: Any, *, poll_interval: float) -> str:
    if not _click_first_visible(page, ("#done-button", "ytcp-button#done-button")):
        raise RuntimeError("Could not click Save / Publish button in YouTube Studio.")

    captured_url = ""
    deadline = time.monotonic() + 15.0
    wait_step = min(0.25, poll_interval)
    while True:
        _ensure_page_open(page)
        share_dialog_open = _first_visible(page, _SHARE_DIALOG_READY_SELECTORS) is not None
        done_still_visible = _first_visible(page, ("#done-button", "ytcp-button#done-button")) is not None

        if share_dialog_open or not done_still_visible:
            captured_url = extract_youtube_video_url(
                _collect_video_url_candidates(page, include_unscoped=True)
            )
            if captured_url or share_dialog_open:
                break

        if time.monotonic() >= deadline:
            captured_url = extract_youtube_video_url(
                _collect_video_url_candidates(page, include_unscoped=not done_still_visible)
            )
            break
        time.sleep(wait_step)

    _click_first_visible(page, _SHARE_DIALOG_CLOSE_SELECTORS)
    return captured_url


def upload_clip_to_youtube(
    *,
    account_id: str,
    video_path: str | Path,
    title: str,
    description: str = "",
    mode: str = "now",
    visibility: str = "public",
    schedule_at: str = "",
    clip_dir: Optional[str | Path] = None,
    clip_id: str = "",
    sessions_root: Optional[str | Path] = None,
    auth_timeout_sec: float = 300.0,
    user_action_timeout_sec: float = 300.0,
    upload_timeout_sec: float = 1800.0,
    poll_interval_sec: float = 1.0,
    on_log: Optional[LogCallback] = None,
    on_progress: Optional[ProgressCallback] = None,
    _playwright_factory: Optional[Any] = None,
) -> Dict[str, Any]:
    """Upload or schedule a local video clip to YouTube Studio in a visible browser window."""
    account = youtube_profiles.get_account(account_id)
    if account is None:
        raise ValueError(f"YouTube account not found: {account_id}")

    profile_dir_str = str(account.get("profileDir") or "").strip()
    if not profile_dir_str:
        raise ValueError(f"YouTube account {account_id} is missing profileDir.")
    profile_dir = Path(profile_dir_str)
    profiles_root = youtube_profiles.get_youtube_profiles_dir()
    if not _is_within_root(profile_dir, profiles_root):
        raise PermissionError(
            "Access denied: profileDir resolves outside configured youtube_profiles directory."
        )
    channel_id = _validate_channel_id(str(account.get("channelId") or ""))

    vpath = Path(video_path)
    if not vpath.is_file():
        raise FileNotFoundError(f"Video file not found: {video_path}")

    norm_mode = str(mode or "now").strip().lower()
    if norm_mode not in ("now", "schedule"):
        raise ValueError(f"Invalid upload mode {mode!r}: expected 'now' or 'schedule'.")

    norm_vis = str(visibility or "public").strip().lower()
    if norm_vis not in ("public", "unlisted", "private"):
        raise ValueError(
            f"Invalid visibility {visibility!r}: expected 'public', 'unlisted', or 'private'."
        )

    schedule_info = parse_and_validate_schedule(schedule_at) if norm_mode == "schedule" else None

    if clip_dir is not None:
        cdir = Path(clip_dir)
        if not _is_within_root(cdir, sessions_root):
            raise PermissionError(
                "Access denied: clip_dir resolves outside configured sessions directory."
            )
        if not cdir.is_dir() or not (cdir / "data.json").is_file():
            raise FileNotFoundError(f"Clip metadata not found: {clip_dir}")

    browser_info = youtube_profiles.detect_system_browsers(preferred="chrome")
    if not browser_info["available"]:
        raise RuntimeError(
            "Google Chrome was not found on this system. "
            "Install Google Chrome to upload to YouTube."
        )
    resolved_channel = str(browser_info["browserChannel"])
    resolved_path = str(browser_info.get("browserPath") or "")

    clamped_title, clamped_desc = clamp_youtube_metadata(title, description)
    if not clamped_title:
        clamped_title = vpath.stem[:YOUTUBE_TITLE_MAX_LEN] or "Untitled Video"

    poll_interval = max(0.01, float(poll_interval_sec))
    cid_str = str(clip_id or "")

    def emit_progress(stage: str, percent: float, message: str) -> None:
        if on_progress:
            on_progress(
                {
                    "clipId": cid_str,
                    "stage": stage,
                    "percent": float(percent),
                    "message": str(message),
                }
            )

    def log(msg: str) -> None:
        if on_log:
            on_log(str(msg))

    emit_progress("launching", 5.0, f"Launching {resolved_channel} for YouTube Studio...")
    log(f"Launching {resolved_channel} for channel {channel_id}...")

    with youtube_profiles.profile_upload_lock(profile_dir, timeout_sec=600.0):
        with _open_playwright(_playwright_factory) as pw:
            context = _launch_persistent_browser(
                pw, profile_dir, resolved_channel, browser_path=resolved_path
            )
            try:
                page = context.pages[0] if getattr(context, "pages", None) else context.new_page()
                studio_url = f"{YOUTUBE_STUDIO_URL}/channel/{channel_id}"
                page.goto(studio_url, wait_until="domcontentloaded", timeout=30_000)

                active_channel_id = _wait_for_studio_after_auth(
                    page,
                    expected_channel_id=channel_id,
                    auth_timeout_sec=auth_timeout_sec,
                    poll_interval=poll_interval,
                    emit_progress=emit_progress,
                    log=log,
                )

                _open_upload_and_attach(
                    page,
                    channel_id=active_channel_id,
                    video_path=vpath,
                    poll_interval=poll_interval,
                    emit_progress=emit_progress,
                )

                emit_progress("filling_metadata", 40.0, "Filling title, description, and audience...")
                _fill_upload_details(page, clamped_title, clamped_desc)

                _advance_to_visibility(
                    page,
                    user_action_timeout_sec=user_action_timeout_sec,
                    poll_interval=poll_interval,
                    emit_progress=emit_progress,
                    log=log,
                )

                emit_progress("applying_visibility", 75.0, "Applying visibility / schedule settings...")
                _apply_visibility_or_schedule(
                    page,
                    mode=norm_mode,
                    visibility=norm_vis,
                    schedule_info=schedule_info,
                )

                emit_progress("waiting_transfer", 85.0, "Waiting for upload transfer to complete...")
                _wait_for_upload_transfer(
                    page,
                    upload_timeout_sec=upload_timeout_sec,
                    poll_interval=poll_interval,
                )

                emit_progress("publishing", 95.0, "Finalizing publish in YouTube Studio...")
                youtube_url = _publish_and_capture_url(page, poll_interval=poll_interval)
            finally:
                try:
                    context.close()
                except Exception:
                    pass

    result_status = "scheduled" if norm_mode == "schedule" else "posted"
    scheduled_iso = schedule_info["iso"] if schedule_info else None

    if clip_dir is not None:
        session.update_clip_publish_metadata(
            clip_dir,
            status=result_status,
            channel_id=active_channel_id,
            account_id=account["id"],
            youtube_url=youtube_url,
            visibility=norm_vis,
            scheduled_at=scheduled_iso,
            sessions_root=sessions_root,
        )

    done_msg = (
        f"Scheduled on YouTube for {schedule_info['date_us']} at {schedule_info['time_12h']}."
        if schedule_info
        else "Published to YouTube Studio."
    )
    emit_progress("done", 100.0, done_msg)
    log(done_msg)

    return {
        "ok": True,
        "status": result_status,
        "youtubeUrl": youtube_url,
        "channelId": active_channel_id,
        "accountId": account["id"],
        "scheduledAt": scheduled_iso,
        "visibility": norm_vis,
    }
