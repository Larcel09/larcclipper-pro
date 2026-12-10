"""Tests for v0.5.5 YouTube Studio Playwright automation engine."""

from __future__ import annotations

import ast
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
from unittest import mock

import pytest

from larcclipper_core import youtube_profiles, youtube_studio


class _FakeLocator:
    def __init__(self, page: "_FakeStudioPage", selector: str) -> None:
        self._page = page
        self._selector = selector

    @property
    def first(self) -> "_FakeLocator":
        return self

    def count(self) -> int:
        return self._page._count(self._selector)

    def is_visible(self, timeout: Optional[float] = None) -> bool:
        return self._page._is_visible(self._selector)

    def is_enabled(self) -> bool:
        return self._page._is_enabled(self._selector)

    def is_disabled(self) -> bool:
        return not self.is_enabled()

    def get_attribute(self, name: str) -> Optional[str]:
        return self._page._get_attribute(self._selector, name)

    def click(self, timeout: Optional[float] = None) -> None:
        self._page._click(self._selector)

    def fill(self, value: str, timeout: Optional[float] = None) -> None:
        self._page._fill(self._selector, value)

    def press(self, key: str) -> None:
        self._page._press(self._selector, key)

    def set_input_files(self, files: str | Path | List[str | Path]) -> None:
        self._page._set_input_files(self._selector, files)

    def text_content(self, timeout: Optional[float] = None) -> str:
        return self._page._text_content(self._selector)

    def inner_text(self, timeout: Optional[float] = None) -> str:
        return self._page._text_content(self._selector)

    def input_value(self, timeout: Optional[float] = None) -> str:
        return self._page._input_value(self._selector)

    def wait_for(self, state: str = "visible", timeout: Optional[float] = None) -> None:
        if state == "visible" and not self.is_visible():
            raise TimeoutError(f"Element not visible: {self._selector}")
        if state == "attached" and self.count() == 0:
            raise TimeoutError(f"Element not attached: {self._selector}")


class _FakeStudioPage:
    def __init__(
        self,
        factory: "_FakePlaywrightFactory",
        *,
        initial_url: str,
        channel_meta: Optional[Dict[str, Any]] = None,
        simulate_auth_polls: int = 0,
        auth_stays_blocked: bool = False,
        simulate_ypp_pause_polls: int = 0,
        ypp_stays_blocked: bool = False,
        simulate_transfer_polls: int = 0,
        published_url: str = "",
        studio_target_url: str = "https://studio.youtube.com/channel/UClive01",
    ) -> None:
        self._factory = factory
        self._url = initial_url
        self._studio_target_url = studio_target_url
        self._channel_meta = dict(channel_meta or {})
        self._auth_polls_left = int(simulate_auth_polls)
        self._auth_stays_blocked = bool(auth_stays_blocked)
        self._ypp_polls_left = int(simulate_ypp_pause_polls)
        self._ypp_stays_blocked = bool(ypp_stays_blocked)
        self._transfer_polls_left = int(simulate_transfer_polls)
        self._published_url = published_url

        self.step = "dashboard"
        self.menu_open = False
        self.upload_dialog_open = False
        self.uploaded_files: List[str] = []
        self.title_value = ""
        self.desc_value = ""
        self.not_for_kids_selected = False
        self.selected_visibility = ""
        self.schedule_expanded = False
        self.schedule_selected = False
        self.date_value = ""
        self.time_value = ""
        self.published = False

    @property
    def url(self) -> str:
        if "accounts.google.com" in self._url:
            if self._auth_stays_blocked:
                return self._url
            if self._auth_polls_left > 0:
                self._auth_polls_left -= 1
                return self._url
            self._url = self._studio_target_url
        return self._url

    def goto(self, url: str, wait_until: str = "domcontentloaded", timeout: float = 30000) -> None:
        self._factory.visited_urls.append(url)
        if self._auth_stays_blocked or self._auth_polls_left > 0:
            self._url = "https://accounts.google.com/v3/signin/identifier"
        elif self._url.startswith("https://accounts.google.com"):
            pass
        elif "/channel/" not in self._url:
            self._url = self._studio_target_url

    def evaluate(self, script: str) -> Any:
        if "channelName" in script or "ytcfg" in script or "entity-name" in script:
            return dict(self._channel_meta)
        return None

    def locator(self, selector: str) -> _FakeLocator:
        lower = selector.lower()
        if any(
            bad in lower
            for bad in ("none of the above", "ad-suitability", "submit rating", "self-certification")
        ):
            self._factory.clicked_self_certification = True
        return _FakeLocator(self, selector)

    def wait_for_timeout(self, ms: float) -> None:
        pass

    def _is_ypp_blocked(self) -> bool:
        if self.step != "ypp_ad_suitability":
            return False
        if self._ypp_stays_blocked:
            return True
        if self._ypp_polls_left > 0:
            self._ypp_polls_left -= 1
            return True
        return False

    def _count(self, selector: str) -> int:
        return 1 if self._is_visible(selector) else 0

    def _is_visible(self, selector: str) -> bool:
        s = selector
        if s in ("#create-icon", "ytcp-button#create-icon"):
            return self.step == "dashboard" and not self.upload_dialog_open
        if s in ("#text-item-0", "tp-yt-paper-item#text-item-0"):
            return self.menu_open and not self.upload_dialog_open
        if 'input[type="file"]' in s:
            return self.upload_dialog_open and not self.uploaded_files
        if "#title-textarea" in s:
            return self.step == "details"
        if "#description-textarea" in s:
            return self.step == "details"
        if "VIDEO_MADE_FOR_KIDS_NOT_MFK" in s:
            return self.step == "details"
        if s == "#next-button":
            return self.step in ("details", "ypp_ad_suitability", "checks")
        if any(tok in s for tok in ("step-badge", "dialog-title", "ytcp-uploads-dialog", "h1")):
            return self.upload_dialog_open
        if s in ("#privacy-radios", 'tp-yt-paper-radio-button[name="PUBLIC"]', '[name="PUBLIC"]'):
            return self.step == "visibility"
        if s in ('tp-yt-paper-radio-button[name="UNLISTED"]', '[name="UNLISTED"]'):
            return self.step == "visibility"
        if s in ('tp-yt-paper-radio-button[name="PRIVATE"]', '[name="PRIVATE"]'):
            return self.step == "visibility"
        if s == "#second-container-expand-button":
            return self.step == "visibility" and not self.schedule_expanded
        if s in ('tp-yt-paper-radio-button[name="SCHEDULE"]', '[name="SCHEDULE"]'):
            return self.step == "visibility"
        if any(tok in s for tok in ("datepicker", "ytcp-date-picker", "Date")):
            return self.step == "visibility" and (self.schedule_expanded or self.schedule_selected)
        if any(tok in s for tok in ("time-of-day", "ytcp-time-of-day", "Time")):
            return self.step == "visibility" and (self.schedule_expanded or self.schedule_selected)
        if s == "#done-button":
            return self.step == "visibility" and not self.published
        if "progress-label" in s or "ytcp-video-upload-progress" in s:
            return self.upload_dialog_open
        if any(tok in s for tok in ("youtu.be/", "youtube.com/shorts/", "youtube.com/watch", "#share-url")):
            return self.published and bool(self._published_url)
        return False

    def _is_enabled(self, selector: str) -> bool:
        if selector == "#next-button":
            if self.step == "ypp_ad_suitability":
                return not self._is_ypp_blocked()
            return self.step in ("details", "checks")
        if selector == "#done-button":
            if self._transfer_polls_left > 0:
                self._transfer_polls_left -= 1
                return False
            return self.step == "visibility"
        return True

    def _get_attribute(self, selector: str, name: str) -> Optional[str]:
        if selector == "#next-button" and name in ("disabled", "aria-disabled"):
            if not self._is_enabled("#next-button"):
                return "true" if name == "aria-disabled" else ""
            return None
        if selector == "#done-button" and name in ("disabled", "aria-disabled"):
            if not self._is_enabled("#done-button"):
                return "true" if name == "aria-disabled" else ""
            return None
        if any(tok in selector for tok in ("youtu.be/", "youtube.com/shorts/", "youtube.com/watch", "#share-url")):
            if name == "href" and self.published:
                return self._published_url
        return None

    def _click(self, selector: str) -> None:
        if any(
            bad in selector.lower()
            for bad in ("none of the above", "ad-suitability", "submit rating", "self-certification")
        ):
            self._factory.clicked_self_certification = True
            raise AssertionError("Automation must NEVER click YPP ad suitability self-certification!")

        if selector in ("#create-icon", "ytcp-button#create-icon"):
            self.menu_open = True
            return
        if selector in ("#text-item-0", "tp-yt-paper-item#text-item-0"):
            self.menu_open = False
            self.upload_dialog_open = True
            return
        if "VIDEO_MADE_FOR_KIDS_NOT_MFK" in selector:
            self.not_for_kids_selected = True
            return
        if selector == "#next-button":
            if self.step == "details":
                if self._ypp_polls_left > 0 or self._ypp_stays_blocked:
                    self.step = "ypp_ad_suitability"
                else:
                    self.step = "checks"
            elif self.step == "ypp_ad_suitability":
                self.step = "checks"
            elif self.step == "checks":
                self.step = "visibility"
            return
        if "PUBLIC" in selector:
            self.selected_visibility = "PUBLIC"
            return
        if "UNLISTED" in selector:
            self.selected_visibility = "UNLISTED"
            return
        if "PRIVATE" in selector:
            self.selected_visibility = "PRIVATE"
            return
        if selector == "#second-container-expand-button":
            self.schedule_expanded = True
            self.schedule_selected = True
            return
        if "SCHEDULE" in selector:
            self.schedule_selected = True
            self.schedule_expanded = True
            return
        if selector == "#done-button":
            self.published = True
            return

    def _fill(self, selector: str, value: str) -> None:
        if "#title-textarea" in selector:
            self.title_value = value
        elif "#description-textarea" in selector:
            self.desc_value = value
        elif any(tok in selector for tok in ("datepicker", "ytcp-date-picker", "Date")):
            self.date_value = value
        elif any(tok in selector for tok in ("time-of-day", "ytcp-time-of-day", "Time")):
            self.time_value = value

    def _press(self, selector: str, key: str) -> None:
        pass

    def _set_input_files(self, selector: str, files: str | Path | List[str | Path]) -> None:
        items = files if isinstance(files, list) else [files]
        self.uploaded_files = [str(f) for f in items]
        self.step = "details"

    def _text_content(self, selector: str) -> str:
        if any(tok in selector for tok in ("step-badge", "dialog-title", "ytcp-uploads-dialog", "h1")):
            if self.step == "ypp_ad_suitability":
                return "Ad suitability / Monetization"
            if self.step == "visibility":
                return "Visibility"
            return self.step.title()
        if "progress-label" in selector or "ytcp-video-upload-progress" in selector:
            if self._transfer_polls_left > 0:
                return "Uploading 45%"
            return "Checks complete. No issues found."
        if "#share-url" in selector and self.published:
            return self._published_url
        return ""

    def _input_value(self, selector: str) -> str:
        if "#share-url" in selector and self.published:
            return self._published_url
        return ""


class _FakeContext:
    def __init__(self, page: _FakeStudioPage, factory: "_FakePlaywrightFactory") -> None:
        self.pages = [page]
        self._page = page
        self._factory = factory
        self.closed = False

    def new_page(self) -> _FakeStudioPage:
        return self._page

    def close(self) -> None:
        self.closed = True
        self._factory.contexts_closed += 1


class _FakeChromium:
    def __init__(self, factory: "_FakePlaywrightFactory") -> None:
        self._factory = factory

    def launch_persistent_context(self, **kwargs: Any) -> _FakeContext:
        self._factory.launch_calls.append(kwargs)
        ctx = _FakeContext(self._factory.page, self._factory)
        self._factory.contexts.append(ctx)
        return ctx


class _FakePlaywright:
    def __init__(self, factory: "_FakePlaywrightFactory") -> None:
        self.chromium = _FakeChromium(factory)


class _FakePlaywrightFactory:
    def __init__(self, page: _FakeStudioPage) -> None:
        self.page = page
        self.launch_calls: List[Dict[str, Any]] = []
        self.visited_urls: List[str] = []
        self.contexts: List[_FakeContext] = []
        self.contexts_closed = 0
        self.clicked_self_certification = False

    def __call__(self) -> "_FakePlaywrightFactory":
        return self

    def __enter__(self) -> _FakePlaywright:
        return _FakePlaywright(self)

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        return None


def _make_fake_playwright_factory(
    *,
    url: str,
    channel_meta: Optional[Dict[str, Any]] = None,
) -> _FakePlaywrightFactory:
    factory = _FakePlaywrightFactory.__new__(_FakePlaywrightFactory)
    page = _FakeStudioPage(
        factory,
        initial_url=url,
        channel_meta=channel_meta,
        studio_target_url=url,
    )
    _FakePlaywrightFactory.__init__(factory, page)
    return factory


def _make_fake_upload_playwright_factory(
    *,
    simulate_auth_polls: int = 0,
    auth_stays_blocked: bool = False,
    simulate_ypp_pause_polls: int = 0,
    ypp_stays_blocked: bool = False,
    simulate_transfer_polls: int = 0,
    published_url: str = "https://youtu.be/ytVid987654",
) -> _FakePlaywrightFactory:
    factory = _FakePlaywrightFactory.__new__(_FakePlaywrightFactory)
    initial_url = (
        "https://accounts.google.com/v3/signin/identifier"
        if (simulate_auth_polls > 0 or auth_stays_blocked)
        else "https://studio.youtube.com/channel/UClive01"
    )
    page = _FakeStudioPage(
        factory,
        initial_url=initial_url,
        simulate_auth_polls=simulate_auth_polls,
        auth_stays_blocked=auth_stays_blocked,
        simulate_ypp_pause_polls=simulate_ypp_pause_polls,
        ypp_stays_blocked=ypp_stays_blocked,
        simulate_transfer_polls=simulate_transfer_polls,
        published_url=published_url,
        studio_target_url="https://studio.youtube.com/channel/UClive01",
    )
    _FakePlaywrightFactory.__init__(factory, page)
    return factory


def _stub_browser_available() -> Dict[str, Any]:
    return {
        "available": True,
        "browserChannel": "msedge",
        "browserPath": "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
        "detectedBrowsers": ["msedge"],
    }


def test_clamp_metadata_and_url_extractors() -> None:
    title, desc = youtube_studio.clamp_youtube_metadata("A" * 130, "B" * 5200)
    assert len(title) == 100
    assert len(desc) == 5000

    assert (
        youtube_studio.extract_channel_id_from_url(
            "https://studio.youtube.com/channel/UCabc123_XYZ/videos"
        )
        == "UCabc123_XYZ"
    )
    assert (
        youtube_studio.extract_channel_id_from_url("https://accounts.google.com/v3/signin")
        == ""
    )
    assert (
        youtube_studio.extract_channel_id_from_url("https://evil.example/channel/UCabc123_XYZ")
        == ""
    )

    assert (
        youtube_studio.extract_youtube_video_url(["", "https://youtu.be/dQw4w9WgXcQ"])
        == "https://youtu.be/dQw4w9WgXcQ"
    )
    assert (
        youtube_studio.extract_youtube_video_url(
            ["https://www.youtube.com/shorts/abc123DEF45?feature=share"]
        )
        == "https://www.youtube.com/shorts/abc123DEF45"
    )
    assert (
        youtube_studio.extract_youtube_video_url(
            ["https://youtube.com/watch?v=dQw4w9WgXcQ&t=5"]
        )
        == "https://youtube.com/watch?v=dQw4w9WgXcQ"
    )
    assert (
        youtube_studio.extract_youtube_video_url(["https://evil.example/watch?v=dQw4w9WgXcQ"])
        == ""
    )
    assert (
        youtube_studio.extract_youtube_video_url(
            ["https://youtube.com.evil.com/shorts/abc123DEF45"]
        )
        == ""
    )
    assert (
        youtube_studio.extract_youtube_video_url(
            ["https://evil.example/?next=https://youtu.be/dQw4w9WgXcQ"]
        )
        == ""
    )
    assert (
        youtube_studio.extract_youtube_video_url(["http://youtu.be/dQw4w9WgXcQ"])
        == ""
    )


def test_parse_and_validate_schedule_uses_local_time_and_rejects_past() -> None:
    tz = timezone(timedelta(hours=7))
    now = datetime(2026, 12, 31, 20, 0, tzinfo=tz)

    with pytest.raises(ValueError, match="future"):
        youtube_studio.parse_and_validate_schedule("2026-12-31T19:00", now=now)

    with pytest.raises(ValueError, match="future"):
        youtube_studio.parse_and_validate_schedule("2026-12-31T20:00", now=now)

    parsed = youtube_studio.parse_and_validate_schedule("2027-01-01T09:15", now=now)
    assert parsed["date_iso"] == "2027-01-01"
    assert parsed["date_us"] == "Jan 1, 2027"
    assert parsed["time_24h"] == "09:15"
    assert parsed["time_12h"] == "9:15 AM"

    # Non-15-min slot snaps cleanly without rolling into the past (including Dec 31 -> Jan 1 rollover)
    snapped = youtube_studio.parse_and_validate_schedule("2026-12-31T23:50", now=now)
    assert snapped["date_iso"] == "2027-01-01"
    assert snapped["time_24h"] == "00:00"
    assert snapped["time_12h"] == "12:00 AM"

    near_now = datetime(2026, 12, 31, 20, 4, tzinfo=tz)
    snapped_near = youtube_studio.parse_and_validate_schedule("2026-12-31T20:05", now=near_now)
    assert snapped_near["dt"] > near_now
    assert snapped_near["time_24h"] == "20:15"
    assert snapped_near["time_12h"] == "8:15 PM"


def test_confirm_youtube_channel_reads_studio_metadata_and_rejects_signed_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LARCCLIPPER_DATA_DIR", str(tmp_path))
    prof = youtube_profiles.get_youtube_profiles_dir() / "yt_test01"
    prof.mkdir(parents=True)

    # 1. Signed-out redirect to accounts.google.com raises actionable error and closes context
    signed_out_factory = _make_fake_playwright_factory(
        url="https://accounts.google.com/v3/signin/identifier",
        channel_meta={},
    )
    with mock.patch.object(
        youtube_profiles, "detect_system_browsers", return_value=_stub_browser_available()
    ):
        with pytest.raises(RuntimeError, match="Sign in"):
            youtube_studio.confirm_youtube_channel(
                "yt_test01", browser_channel="msedge", _playwright_factory=signed_out_factory
            )
    assert signed_out_factory.contexts_closed == 1

    # 2. Signed-in Studio dashboard saves account cleanly without anti-bot flags
    signed_in_factory = _make_fake_playwright_factory(
        url="https://studio.youtube.com/channel/UC999brand/videos",
        channel_meta={
            "channelName": "Larc Shorts",
            "handle": "@larcshorts",
            "avatarUrl": "https://yt3.ggpht.com/av",
        },
    )
    with mock.patch.object(
        youtube_profiles, "detect_system_browsers", return_value=_stub_browser_available()
    ):
        res = youtube_studio.confirm_youtube_channel(
            "yt_test01", browser_channel="msedge", _playwright_factory=signed_in_factory
        )

    assert res["account"]["channelId"] == "UC999brand"
    assert res["account"]["channelName"] == "Larc Shorts"
    assert res["account"]["handle"] == "@larcshorts"
    assert res["account"]["isDefault"] is True
    assert signed_in_factory.contexts_closed == 1
    assert signed_in_factory.launch_calls[0]["headless"] is False
    assert "disable-blink-features" not in json.dumps(signed_in_factory.launch_calls[0])


def test_upload_now_handles_auth_wait_ypp_pause_and_persists_data_json(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LARCCLIPPER_DATA_DIR", str(tmp_path))
    prof = youtube_profiles.get_youtube_profiles_dir() / "yt_live01"
    prof.mkdir(parents=True)
    youtube_profiles.upsert_account(
        {
            "id": "yt_live01",
            "channelId": "UClive01",
            "channelName": "Live Creator",
            "handle": "@live",
            "avatarUrl": "",
            "profileDir": str(prof),
            "browserChannel": "msedge",
        }
    )

    sessions_root = tmp_path / "sessions"
    clip_dir = sessions_root / "sess_1" / "clips" / "clip_1"
    clip_dir.mkdir(parents=True)
    mp4 = clip_dir / "master.mp4"
    mp4.write_bytes(b"\x00\x00\x00\x18ftypmp42")
    (clip_dir / "data.json").write_text(
        json.dumps({"id": "clip_1", "title": "Original"}), encoding="utf-8"
    )

    events: List[Dict[str, Any]] = []
    factory = _make_fake_upload_playwright_factory(
        simulate_auth_polls=1,
        simulate_ypp_pause_polls=1,
        simulate_transfer_polls=1,
        published_url="https://youtu.be/ytVid987654",
    )

    with mock.patch.object(
        youtube_profiles, "detect_system_browsers", return_value=_stub_browser_available()
    ):
        result = youtube_studio.upload_clip_to_youtube(
            account_id="yt_live01",
            video_path=mp4,
            title="Amazing Short Clip",
            description="Clip desc #shorts",
            mode="now",
            visibility="unlisted",
            clip_dir=clip_dir,
            clip_id="clip_1",
            sessions_root=sessions_root,
            auth_timeout_sec=5.0,
            user_action_timeout_sec=5.0,
            upload_timeout_sec=5.0,
            poll_interval_sec=0.01,
            on_progress=events.append,
            _playwright_factory=factory,
        )

    assert result["ok"] is True
    assert result["status"] == "posted"
    assert result["youtubeUrl"] == "https://youtu.be/ytVid987654"
    assert result["channelId"] == "UClive01"
    assert result["accountId"] == "yt_live01"
    assert result["scheduledAt"] is None
    assert result["visibility"] == "unlisted"

    stages = [e["stage"] for e in events]
    assert "launching" in stages
    assert "waiting_user_auth" in stages
    assert "waiting_user_action" in stages
    assert "waiting_transfer" in stages
    assert "done" in stages
    assert all(e["clipId"] == "clip_1" for e in events)

    assert not factory.clicked_self_certification
    assert factory.page.not_for_kids_selected is True
    assert factory.page.selected_visibility == "UNLISTED"
    assert factory.contexts_closed == 1
    assert factory.launch_calls[0]["headless"] is False

    saved = json.loads((clip_dir / "data.json").read_text(encoding="utf-8"))
    assert saved["publish_status"] == "posted"
    assert saved["youtube_url"] == "https://youtu.be/ytVid987654"
    assert saved["youtube_channel_id"] == "UClive01"
    assert saved["youtube_account_id"] == "yt_live01"
    assert saved["youtube_visibility"] == "unlisted"


def test_upload_schedule_flow_and_past_schedule_rejected_before_browser_launch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LARCCLIPPER_DATA_DIR", str(tmp_path))
    prof = youtube_profiles.get_youtube_profiles_dir() / "yt_sched01"
    prof.mkdir(parents=True)
    youtube_profiles.upsert_account(
        {
            "id": "yt_sched01",
            "channelId": "UCsched01",
            "channelName": "Sched Creator",
            "handle": "@sched",
            "avatarUrl": "",
            "profileDir": str(prof),
            "browserChannel": "msedge",
        }
    )

    sessions_root = tmp_path / "sessions"
    clip_dir = sessions_root / "sess_2" / "clips" / "clip_2"
    clip_dir.mkdir(parents=True)
    mp4 = clip_dir / "master.mp4"
    mp4.write_bytes(b"\x00\x00\x00\x18ftypmp42")
    (clip_dir / "data.json").write_text(
        json.dumps({"id": "clip_2", "title": "Original"}), encoding="utf-8"
    )

    past_factory = _make_fake_upload_playwright_factory()
    with mock.patch.object(
        youtube_profiles, "detect_system_browsers", return_value=_stub_browser_available()
    ):
        with pytest.raises(ValueError, match="future"):
            youtube_studio.upload_clip_to_youtube(
                account_id="yt_sched01",
                video_path=mp4,
                title="Past Schedule Clip",
                mode="schedule",
                schedule_at="2020-01-01T10:00",
                clip_dir=clip_dir,
                clip_id="clip_2",
                sessions_root=sessions_root,
                _playwright_factory=past_factory,
            )
    assert past_factory.launch_calls == []

    future_dt = (datetime.now().astimezone() + timedelta(days=2)).replace(
        hour=19, minute=30, second=0, microsecond=0
    )
    future_local_str = future_dt.strftime("%Y-%m-%dT%H:%M")

    sched_factory = _make_fake_upload_playwright_factory(
        published_url="https://www.youtube.com/shorts/schedVid123"
    )
    with mock.patch.object(
        youtube_profiles, "detect_system_browsers", return_value=_stub_browser_available()
    ):
        result = youtube_studio.upload_clip_to_youtube(
            account_id="yt_sched01",
            video_path=mp4,
            title="Scheduled Short Clip",
            mode="schedule",
            visibility="public",
            schedule_at=future_local_str,
            clip_dir=clip_dir,
            clip_id="clip_2",
            sessions_root=sessions_root,
            poll_interval_sec=0.01,
            _playwright_factory=sched_factory,
        )

    assert result["ok"] is True
    assert result["status"] == "scheduled"
    assert result["youtubeUrl"] == "https://www.youtube.com/shorts/schedVid123"
    assert result["scheduledAt"]
    assert sched_factory.page.schedule_expanded is True
    assert sched_factory.page.schedule_selected is True
    assert sched_factory.page.date_value
    assert sched_factory.page.time_value
    assert sched_factory.contexts_closed == 1

    saved = json.loads((clip_dir / "data.json").read_text(encoding="utf-8"))
    assert saved["publish_status"] == "scheduled"
    assert saved["scheduled_at"] == result["scheduledAt"]
    assert saved["youtube_url"] == "https://www.youtube.com/shorts/schedVid123"


def test_upload_auth_timeout_raises_clean_timeout_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LARCCLIPPER_DATA_DIR", str(tmp_path))
    prof = youtube_profiles.get_youtube_profiles_dir() / "yt_timeout01"
    prof.mkdir(parents=True)
    youtube_profiles.upsert_account(
        {
            "id": "yt_timeout01",
            "channelId": "UCtimeout01",
            "channelName": "Timeout Creator",
            "handle": "@timeout",
            "avatarUrl": "",
            "profileDir": str(prof),
            "browserChannel": "msedge",
        }
    )

    mp4 = tmp_path / "clip.mp4"
    mp4.write_bytes(b"\x00\x00\x00\x18ftypmp42")

    timeout_factory = _make_fake_upload_playwright_factory(auth_stays_blocked=True)
    events: List[Dict[str, Any]] = []
    with mock.patch.object(
        youtube_profiles, "detect_system_browsers", return_value=_stub_browser_available()
    ):
        with pytest.raises(TimeoutError, match="sign-in"):
            youtube_studio.upload_clip_to_youtube(
                account_id="yt_timeout01",
                video_path=mp4,
                title="Timeout Clip",
                clip_id="clip_timeout",
                auth_timeout_sec=0.05,
                poll_interval_sec=0.01,
                on_progress=events.append,
                _playwright_factory=timeout_factory,
            )

    assert any(e["stage"] == "waiting_user_auth" for e in events)
    assert timeout_factory.contexts_closed == 1


def test_upload_ypp_timeout_closes_context_without_self_certification(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LARCCLIPPER_DATA_DIR", str(tmp_path))
    prof = youtube_profiles.get_youtube_profiles_dir() / "yt_ypp_timeout"
    prof.mkdir(parents=True)
    youtube_profiles.upsert_account(
        {
            "id": "yt_ypp_timeout",
            "channelId": "UCypp01",
            "channelName": "YPP Creator",
            "handle": "@ypp",
            "avatarUrl": "",
            "profileDir": str(prof),
            "browserChannel": "msedge",
        }
    )

    mp4 = tmp_path / "ypp.mp4"
    mp4.write_bytes(b"\x00\x00\x00\x18ftypmp42")

    factory = _make_fake_upload_playwright_factory(ypp_stays_blocked=True)
    events: List[Dict[str, Any]] = []
    with mock.patch.object(
        youtube_profiles, "detect_system_browsers", return_value=_stub_browser_available()
    ):
        with pytest.raises(TimeoutError, match="Ad Suitability|Monetization|user action"):
            youtube_studio.upload_clip_to_youtube(
                account_id="yt_ypp_timeout",
                video_path=mp4,
                title="YPP Clip",
                clip_id="clip_ypp",
                user_action_timeout_sec=0.05,
                poll_interval_sec=0.01,
                on_progress=events.append,
                _playwright_factory=factory,
            )

    assert any(e["stage"] == "waiting_user_action" for e in events)
    assert not factory.clicked_self_certification
    assert factory.contexts_closed == 1


def test_missing_browser_raises_actionable_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LARCCLIPPER_DATA_DIR", str(tmp_path))
    prof = youtube_profiles.get_youtube_profiles_dir() / "yt_nobrowser"
    prof.mkdir(parents=True)

    with mock.patch.object(
        youtube_profiles,
        "detect_system_browsers",
        return_value={"available": False, "browserChannel": "", "browserPath": "", "detectedBrowsers": []},
    ):
        with pytest.raises(RuntimeError, match="Microsoft Edge.*Google Chrome"):
            youtube_studio.confirm_youtube_channel("yt_nobrowser")


def test_upload_preflight_validation_rejects_bad_inputs_before_browser_launch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LARCCLIPPER_DATA_DIR", str(tmp_path))
    prof = youtube_profiles.get_youtube_profiles_dir() / "yt_val01"
    prof.mkdir(parents=True)
    youtube_profiles.upsert_account(
        {
            "id": "yt_val01",
            "channelId": "UCval01",
            "channelName": "Validator",
            "handle": "@val",
            "avatarUrl": "",
            "profileDir": str(prof),
            "browserChannel": "msedge",
        }
    )

    mp4 = tmp_path / "valid.mp4"
    mp4.write_bytes(b"\x00\x00\x00\x18ftypmp42")
    factory = _make_fake_upload_playwright_factory()

    with pytest.raises(ValueError, match="account not found"):
        youtube_studio.upload_clip_to_youtube(
            account_id="yt_missing",
            video_path=mp4,
            title="Test",
            _playwright_factory=factory,
        )

    with pytest.raises(FileNotFoundError, match="Video file not found"):
        youtube_studio.upload_clip_to_youtube(
            account_id="yt_val01",
            video_path=tmp_path / "missing.mp4",
            title="Test",
            _playwright_factory=factory,
        )

    with pytest.raises(ValueError, match="Invalid upload mode"):
        youtube_studio.upload_clip_to_youtube(
            account_id="yt_val01",
            video_path=mp4,
            title="Test",
            mode="draft",
            _playwright_factory=factory,
        )

    with pytest.raises(ValueError, match="Invalid visibility"):
        youtube_studio.upload_clip_to_youtube(
            account_id="yt_val01",
            video_path=mp4,
            title="Test",
            visibility="friends",
            _playwright_factory=factory,
        )

    assert factory.launch_calls == []




def test_lazy_playwright_import_and_no_antibot_flags() -> None:
    src_path = Path(youtube_studio.__file__)
    source = src_path.read_text(encoding="utf-8")
    tree = ast.parse(source)

    playwright_import_parents: List[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef):
            for child in ast.walk(node):
                if isinstance(child, (ast.Import, ast.ImportFrom)):
                    names = (
                        [alias.name for alias in child.names]
                        if isinstance(child, ast.Import)
                        else [child.module or ""]
                    )
                    if any("playwright" in n for n in names):
                        playwright_import_parents.append(node.name)

    for node in tree.body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            names = (
                [alias.name for alias in node.names]
                if isinstance(node, ast.Import)
                else [node.module or ""]
            )
            assert not any("playwright" in n for n in names)

    assert playwright_import_parents == ["_default_playwright_factory"]
    assert "AutomationControlled" not in source
    assert "disable-blink-features" not in source
    assert "None of the above" not in source
