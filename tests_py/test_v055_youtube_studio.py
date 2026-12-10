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

    def nth(self, index: int) -> "_FakeLocator":
        return _FakeLocator(self._page, f"{self._selector}>>nth={index}")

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
        delay_create_polls: int = 0,
        delay_title_polls: int = 0,
        delay_fallback_file_polls: int = 0,
        no_create_icon: bool = False,
        delay_step_transition_polls: int = 0,
        delay_done_completion_polls: int = 0,
        presave_sidepanel_url: str = "",
        has_bare_close_button: bool = False,
        listbox_only_time_picker: bool = False,
        time_options: Optional[List[str]] = None,
        channel_meta_polls: Optional[List[Dict[str, Any]]] = None,
        close_after_auth_polls: int = 0,
        close_after_ypp_polls: int = 0,
        close_after_transfer_polls: int = 0,
        transfer_progress_text: str = "Uploading 45%",
        published_url: str = "",
        studio_target_url: str = "https://studio.youtube.com/channel/UClive01",
    ) -> None:
        self._factory = factory
        self._url = initial_url
        self._studio_target_url = studio_target_url
        self._channel_meta = dict(channel_meta or {})
        self._channel_meta_polls = [dict(m) for m in channel_meta_polls] if channel_meta_polls else None
        self._auth_polls_left = int(simulate_auth_polls)
        self._auth_stays_blocked = bool(auth_stays_blocked)
        self._close_after_auth_polls = int(close_after_auth_polls)
        self._ypp_polls_left = int(simulate_ypp_pause_polls)
        self._ypp_stays_blocked = bool(ypp_stays_blocked)
        self._close_after_ypp_polls = int(close_after_ypp_polls)
        self._ypp_wait_entered = False
        self._transfer_polls_left = int(simulate_transfer_polls)
        self._close_after_transfer_polls = int(close_after_transfer_polls)
        self._transfer_progress_text = str(transfer_progress_text)
        self._closed = False
        self._delay_create_polls = int(delay_create_polls)
        self._delay_title_polls = int(delay_title_polls)
        self._delay_fallback_file_polls = int(delay_fallback_file_polls)
        self._no_create_icon = bool(no_create_icon)
        self._delay_step_transition_polls = int(delay_step_transition_polls)
        self._step_transition_left = 0
        self._pending_step = ""
        self._delay_done_completion_polls = int(delay_done_completion_polls)
        self._done_pending_left = 0
        self._done_clicked = False
        self._presave_sidepanel_url = presave_sidepanel_url
        self._has_bare_close_button = bool(has_bare_close_button)
        self._listbox_only_time_picker = bool(listbox_only_time_picker)
        self._time_options = list(time_options) if time_options is not None else None
        self._published_url = published_url

        self.step = "dashboard"
        self.menu_open = False
        self.upload_dialog_open = False
        self.time_picker_open = False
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

    def is_closed(self) -> bool:
        return self._closed

    @property
    def url(self) -> str:
        if "accounts.google.com" in self._url:
            if self._close_after_auth_polls > 0:
                self._close_after_auth_polls -= 1
                if self._close_after_auth_polls == 0:
                    self._closed = True
                return self._url
            if self._auth_stays_blocked:
                return self._url
            if self._auth_polls_left > 0:
                self._auth_polls_left -= 1
                return self._url
            self._url = self._studio_target_url
        return self._url

    def goto(self, url: str, wait_until: str = "domcontentloaded", timeout: float = 30000) -> None:
        self._factory.visited_urls.append(url)
        if "/videos/upload" in url:
            self._url = url
            self.upload_dialog_open = True
            return
        if self._auth_stays_blocked or self._auth_polls_left > 0:
            self._url = "https://accounts.google.com/v3/signin/identifier"
        elif self._url.startswith("https://accounts.google.com"):
            pass
        elif "/channel/" not in self._url:
            self._url = self._studio_target_url

    def evaluate(self, script: str) -> Any:
        if "channelName" in script or "ytcfg" in script or "entity-name" in script:
            if self._channel_meta_polls is not None:
                if len(self._channel_meta_polls) > 1:
                    return self._channel_meta_polls.pop(0)
                return dict(self._channel_meta_polls[0])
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

    def _is_ypp_blocked(self, *, consume: bool = False) -> bool:
        if self.step != "ypp_ad_suitability":
            return False
        if self._close_after_ypp_polls > 0 and consume and self._ypp_wait_entered:
            self._close_after_ypp_polls -= 1
            if self._close_after_ypp_polls == 0:
                self._closed = True
            return True
        if self._ypp_stays_blocked:
            return True
        if self._ypp_polls_left > 0:
            if consume and self._ypp_wait_entered:
                self._ypp_polls_left -= 1
            return True
        return False

    def _match_time_option(self, selector: str) -> Optional[str]:
        if selector.startswith('tp-yt-paper-item:text-is("'):
            target = selector.split('tp-yt-paper-item:text-is("', 1)[1].rstrip('")')
            if self._time_options is None:
                return target
            for opt in self._time_options:
                if opt.strip() == target:
                    return opt
            return None
        if selector.startswith('tp-yt-paper-item:has-text("'):
            target = selector.split('tp-yt-paper-item:has-text("', 1)[1].rstrip('")')
            if self._time_options is None:
                return target
            for opt in self._time_options:
                if target in opt:
                    return opt
            return None
        return None

    def _count(self, selector: str) -> int:
        return 1 if self._is_visible(selector) else 0

    def _advance_pending_step_if_ready(self) -> None:
        if self._pending_step:
            if self._step_transition_left > 0:
                self._step_transition_left -= 1
            else:
                self.step = self._pending_step
                self._pending_step = ""

    def _is_visible(self, selector: str) -> bool:
        s = selector
        self._advance_pending_step_if_ready()

        if s in ("#create-icon", "ytcp-button#create-icon"):
            if self._no_create_icon or self.step != "dashboard" or self.upload_dialog_open:
                return False
            if s == "#create-icon" and self._delay_create_polls > 0:
                self._delay_create_polls -= 1
                return False
            return self._delay_create_polls <= 0
        if s in ("#text-item-0", "tp-yt-paper-item#text-item-0"):
            return self.menu_open and not self.upload_dialog_open
        if 'input[type="file"]' in s:
            if not self.upload_dialog_open or self.uploaded_files:
                return False
            if self._delay_fallback_file_polls > 0:
                self._delay_fallback_file_polls -= 1
                return False
            return True
        if "#title-textarea" in s:
            if self.step != "details":
                return False
            if s == "#title-textarea #textbox" and self._delay_title_polls > 0:
                self._delay_title_polls -= 1
                return False
            return self._delay_title_polls <= 0
        if "#description-textarea" in s:
            return self.step == "details" and self._delay_title_polls <= 0
        if "VIDEO_MADE_FOR_KIDS_NOT_MFK" in s:
            return self.step == "details"
        if s == "#next-button":
            return self.step in ("details", "ypp_ad_suitability", "checks")
        if s == "#close-button":
            return self._has_bare_close_button and self.upload_dialog_open
        if s in (
            "ytcp-video-share-dialog",
            "ytcp-video-share-dialog #close-button",
            "ytcp-uploads-still-processing-dialog",
            "ytcp-uploads-still-processing-dialog #close-button",
        ):
            if "still-processing" in s:
                return False
            return self.published and bool(self._published_url)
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
        if s == "#time-of-day-trigger":
            return self.step == "visibility" and (self.schedule_expanded or self.schedule_selected)
        if s.startswith("tp-yt-paper-item:text-is(") or s.startswith("tp-yt-paper-item:has-text("):
            if not (
                self.step == "visibility"
                and (self.schedule_expanded or self.schedule_selected)
                and (self.time_picker_open or not self._listbox_only_time_picker)
            ):
                return False
            return self._match_time_option(s) is not None
        if any(tok in s for tok in ("time-of-day", "ytcp-time-of-day", "Time")):
            if self._listbox_only_time_picker:
                return False
            return self.step == "visibility" and (self.schedule_expanded or self.schedule_selected)
        if s in ("#done-button", "ytcp-button#done-button"):
            if self.step != "visibility":
                return False
            if self._done_clicked and not self.published:
                if s == "#done-button" and self._done_pending_left > 0:
                    self._done_pending_left -= 1
                    return True
                self.published = True
                return False
            return not self.published
        if "progress-label" in s or "ytcp-video-upload-progress" in s:
            return self.upload_dialog_open
        if s.startswith("ytcp-video-share-dialog") or s == "#share-url":
            return self.published and bool(self._published_url)
        if any(tok in s for tok in ("youtu.be/", "youtube.com/shorts/", "youtube.com/watch")):
            if self.published and bool(self._published_url):
                return True
            return self.upload_dialog_open and bool(self._presave_sidepanel_url)
        return False

    def _is_enabled(self, selector: str) -> bool:
        if selector == "#next-button":
            if self.step == "ypp_ad_suitability":
                return not self._is_ypp_blocked(consume=False)
            return self.step in ("details", "checks")
        if selector == "#done-button":
            if self._transfer_polls_left > 0:
                self._transfer_polls_left -= 1
                return False
            return self.step == "visibility"
        return True

    def _get_attribute(self, selector: str, name: str) -> Optional[str]:
        if selector == "#next-button" and name in ("disabled", "aria-disabled"):
            if self.step == "ypp_ad_suitability":
                if self._is_ypp_blocked(consume=(name == "disabled")):
                    return "true" if name == "aria-disabled" else ""
                return None
            if not self._is_enabled("#next-button"):
                return "true" if name == "aria-disabled" else ""
            return None
        if selector == "#done-button" and name in ("disabled", "aria-disabled"):
            if not self._is_enabled("#done-button"):
                return "true" if name == "aria-disabled" else ""
            return None
        if selector.startswith("ytcp-video-share-dialog") or selector == "#share-url":
            if name == "href" and self.published:
                return self._published_url
            return None
        if any(tok in selector for tok in ("youtu.be/", "youtube.com/shorts/", "youtube.com/watch")):
            if name == "href":
                if self.published:
                    return self._published_url
                if self._presave_sidepanel_url:
                    return self._presave_sidepanel_url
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
            self._factory.next_clicks += 1
            if self.step == "details":
                next_step = (
                    "ypp_ad_suitability"
                    if (self._ypp_polls_left > 0 or self._ypp_stays_blocked)
                    else "checks"
                )
            elif self.step == "ypp_ad_suitability":
                next_step = "checks"
            elif self.step == "checks":
                next_step = "visibility"
            else:
                next_step = self.step

            if self._delay_step_transition_polls > 0:
                self._pending_step = next_step
                self._step_transition_left = self._delay_step_transition_polls
            else:
                self.step = next_step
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
        if selector == "#time-of-day-trigger":
            self.time_picker_open = True
            return
        if selector.startswith("tp-yt-paper-item:text-is(") or selector.startswith("tp-yt-paper-item:has-text("):
            matched = self._match_time_option(selector)
            if matched is None:
                raise AssertionError(f"Time option selector did not match any listbox option: {selector}")
            self.time_value = matched
            self.time_picker_open = False
            return
        if selector == "#done-button":
            self._done_clicked = True
            if self._delay_done_completion_polls > 0:
                self._done_pending_left = self._delay_done_completion_polls
            else:
                self.published = True
            return
        if selector == "#close-button":
            self._factory.clicked_bare_close_button = True
            raise AssertionError("Must NEVER click bare #close-button on upload modal!")
        if selector in ("ytcp-video-share-dialog #close-button", "ytcp-uploads-still-processing-dialog #close-button"):
            self._factory.clicked_share_dialog_close = True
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
                self._ypp_wait_entered = True
                return "Ad suitability / Monetization"
            if self.step == "visibility":
                return "Visibility"
            return self.step.title()
        if "progress-label" in selector or "ytcp-video-upload-progress" in selector:
            if self._close_after_transfer_polls > 0:
                self._close_after_transfer_polls -= 1
                if self._close_after_transfer_polls == 0:
                    self._closed = True
                return self._transfer_progress_text
            if self._transfer_polls_left > 0:
                return self._transfer_progress_text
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
        if self._factory.launch_errors:
            err = self._factory.launch_errors.pop(0)
            if err is not None:
                raise err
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
        self.launch_errors: List[Optional[Exception]] = []
        self.visited_urls: List[str] = []
        self.contexts: List[_FakeContext] = []
        self.contexts_closed = 0
        self.clicked_self_certification = False
        self.clicked_bare_close_button = False
        self.clicked_share_dialog_close = False
        self.next_clicks = 0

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
    delay_create_polls: int = 0,
    delay_title_polls: int = 0,
    delay_fallback_file_polls: int = 0,
    no_create_icon: bool = False,
    delay_step_transition_polls: int = 0,
    delay_done_completion_polls: int = 0,
    presave_sidepanel_url: str = "",
    has_bare_close_button: bool = False,
    listbox_only_time_picker: bool = False,
    time_options: Optional[List[str]] = None,
    channel_meta_polls: Optional[List[Dict[str, Any]]] = None,
    close_after_auth_polls: int = 0,
    close_after_ypp_polls: int = 0,
    close_after_transfer_polls: int = 0,
    transfer_progress_text: str = "Uploading 45%",
    published_url: str = "https://youtu.be/ytVid987654",
) -> _FakePlaywrightFactory:
    factory = _FakePlaywrightFactory.__new__(_FakePlaywrightFactory)
    initial_url = (
        "https://accounts.google.com/v3/signin/identifier"
        if (simulate_auth_polls > 0 or auth_stays_blocked or close_after_auth_polls > 0)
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
        delay_create_polls=delay_create_polls,
        delay_title_polls=delay_title_polls,
        delay_fallback_file_polls=delay_fallback_file_polls,
        no_create_icon=no_create_icon,
        delay_step_transition_polls=delay_step_transition_polls,
        delay_done_completion_polls=delay_done_completion_polls,
        presave_sidepanel_url=presave_sidepanel_url,
        has_bare_close_button=has_bare_close_button,
        listbox_only_time_picker=listbox_only_time_picker,
        time_options=time_options,
        channel_meta_polls=channel_meta_polls,
        close_after_auth_polls=close_after_auth_polls,
        close_after_ypp_polls=close_after_ypp_polls,
        close_after_transfer_polls=close_after_transfer_polls,
        transfer_progress_text=transfer_progress_text,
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


def test_upload_waits_for_delayed_polymer_hydration_title_mount_and_fallback_file_input(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LARCCLIPPER_DATA_DIR", str(tmp_path))
    prof = youtube_profiles.get_youtube_profiles_dir() / "yt_hydrate01"
    prof.mkdir(parents=True)
    youtube_profiles.upsert_account(
        {
            "id": "yt_hydrate01",
            "channelId": "UChydrate01",
            "channelName": "Hydrate Creator",
            "handle": "@hydrate",
            "avatarUrl": "",
            "profileDir": str(prof),
            "browserChannel": "msedge",
        }
    )

    mp4 = tmp_path / "hydrate.mp4"
    mp4.write_bytes(b"\x00\x00\x00\x18ftypmp42")

    # 1. Delays both #create-icon (2 polls) and #title-textarea #textbox (2 polls) while ytcp-uploads-dialog is already mounted
    factory = _make_fake_upload_playwright_factory(
        delay_create_polls=2,
        delay_title_polls=2,
        published_url="https://youtu.be/hydr1234567",
    )
    with mock.patch.object(
        youtube_profiles, "detect_system_browsers", return_value=_stub_browser_available()
    ):
        res = youtube_studio.upload_clip_to_youtube(
            account_id="yt_hydrate01",
            video_path=mp4,
            title="Delayed Hydration Clip",
            poll_interval_sec=0.01,
            _playwright_factory=factory,
        )
    assert res["ok"] is True
    assert res["youtubeUrl"] == "https://youtu.be/hydr1234567"
    assert factory.page.title_value == "Delayed Hydration Clip"

    # 2. Fallback upload URL waits for delayed input[type="file"] mount after page.goto(fallback_url)
    fallback_factory = _make_fake_upload_playwright_factory(
        no_create_icon=True,
        delay_fallback_file_polls=2,
        delay_title_polls=1,
        published_url="https://youtu.be/fall7654321",
    )
    orig_wait = youtube_studio._wait_for_file_input

    def fast_first_miss(page: Any, *, timeout_sec: float, poll_interval: float) -> Any:
        if timeout_sec == 5.0:
            return None
        return orig_wait(page, timeout_sec=timeout_sec, poll_interval=poll_interval)

    with mock.patch.object(
        youtube_profiles, "detect_system_browsers", return_value=_stub_browser_available()
    ), mock.patch.object(
        youtube_studio, "_wait_for_upload_trigger_ready", return_value=None
    ), mock.patch.object(
        youtube_studio, "_wait_for_file_input", side_effect=fast_first_miss
    ):
        res_fb = youtube_studio.upload_clip_to_youtube(
            account_id="yt_hydrate01",
            video_path=mp4,
            title="Fallback Mount Clip",
            poll_interval_sec=0.01,
            _playwright_factory=fallback_factory,
        )
    assert res_fb["ok"] is True
    assert any("/videos/upload?d=ud" in u for u in fallback_factory.visited_urls)
    assert fallback_factory.page.title_value == "Fallback Mount Clip"


def test_publish_waits_for_done_completion_and_never_clicks_bare_close_button(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LARCCLIPPER_DATA_DIR", str(tmp_path))
    prof = youtube_profiles.get_youtube_profiles_dir() / "yt_donewait01"
    prof.mkdir(parents=True)
    youtube_profiles.upsert_account(
        {
            "id": "yt_donewait01",
            "channelId": "UCdone01",
            "channelName": "Done Wait",
            "handle": "@donewait",
            "avatarUrl": "",
            "profileDir": str(prof),
            "browserChannel": "msedge",
        }
    )

    mp4 = tmp_path / "donewait.mp4"
    mp4.write_bytes(b"\x00\x00\x00\x18ftypmp42")

    factory = _make_fake_upload_playwright_factory(
        delay_done_completion_polls=2,
        presave_sidepanel_url="https://youtu.be/preSaveSide00",
        has_bare_close_button=True,
        published_url="https://youtu.be/finalRealId99",
    )
    with mock.patch.object(
        youtube_profiles, "detect_system_browsers", return_value=_stub_browser_available()
    ):
        res = youtube_studio.upload_clip_to_youtube(
            account_id="yt_donewait01",
            video_path=mp4,
            title="Done Wait Clip",
            poll_interval_sec=0.01,
            _playwright_factory=factory,
        )

    assert res["youtubeUrl"] == "https://youtu.be/finalRealId99"
    assert factory.clicked_bare_close_button is False
    assert factory.clicked_share_dialog_close is True


def test_advance_to_visibility_waits_between_async_step_transitions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LARCCLIPPER_DATA_DIR", str(tmp_path))
    prof = youtube_profiles.get_youtube_profiles_dir() / "yt_step01"
    prof.mkdir(parents=True)
    youtube_profiles.upsert_account(
        {
            "id": "yt_step01",
            "channelId": "UCstep01",
            "channelName": "Async Step",
            "handle": "@asyncstep",
            "avatarUrl": "",
            "profileDir": str(prof),
            "browserChannel": "msedge",
        }
    )

    mp4 = tmp_path / "asyncstep.mp4"
    mp4.write_bytes(b"\x00\x00\x00\x18ftypmp42")

    events: List[Dict[str, Any]] = []
    factory = _make_fake_upload_playwright_factory(
        simulate_ypp_pause_polls=1,
        delay_step_transition_polls=1,
        published_url="https://youtu.be/asyncStep123",
    )
    with mock.patch.object(
        youtube_profiles, "detect_system_browsers", return_value=_stub_browser_available()
    ):
        res = youtube_studio.upload_clip_to_youtube(
            account_id="yt_step01",
            video_path=mp4,
            title="Async Step Clip",
            poll_interval_sec=0.01,
            on_progress=events.append,
            _playwright_factory=factory,
        )

    assert res["ok"] is True
    assert any(e["stage"] == "waiting_user_action" for e in events)
    assert factory.next_clicks == 3


def test_schedule_listbox_only_time_picker_without_input(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LARCCLIPPER_DATA_DIR", str(tmp_path))
    prof = youtube_profiles.get_youtube_profiles_dir() / "yt_listbox01"
    prof.mkdir(parents=True)
    youtube_profiles.upsert_account(
        {
            "id": "yt_listbox01",
            "channelId": "UClist01",
            "channelName": "Listbox Creator",
            "handle": "@listbox",
            "avatarUrl": "",
            "profileDir": str(prof),
            "browserChannel": "msedge",
        }
    )

    mp4 = tmp_path / "listbox.mp4"
    mp4.write_bytes(b"\x00\x00\x00\x18ftypmp42")

    future_dt = (datetime.now().astimezone() + timedelta(days=2)).replace(
        hour=9, minute=15, second=0, microsecond=0
    )
    factory = _make_fake_upload_playwright_factory(
        listbox_only_time_picker=True,
        published_url="https://youtu.be/listboxVid01",
    )
    with mock.patch.object(
        youtube_profiles, "detect_system_browsers", return_value=_stub_browser_available()
    ):
        res = youtube_studio.upload_clip_to_youtube(
            account_id="yt_listbox01",
            video_path=mp4,
            title="Listbox Schedule Clip",
            mode="schedule",
            schedule_at=future_dt.strftime("%Y-%m-%dT%H:%M"),
            poll_interval_sec=0.01,
            _playwright_factory=factory,
        )

    assert res["ok"] is True
    assert res["status"] == "scheduled"
    assert factory.page.time_value == "9:15 AM"


def test_upload_rejects_tampered_profile_dir_outside_youtube_profiles(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LARCCLIPPER_DATA_DIR", str(tmp_path))
    outside_dir = tmp_path / "outside_evil_dir"
    outside_dir.mkdir(parents=True)
    youtube_profiles.upsert_account(
        {
            "id": "yt_evil01",
            "channelId": "UCevil01",
            "channelName": "Evil",
            "handle": "@evil",
            "avatarUrl": "",
            "profileDir": str(outside_dir),
            "browserChannel": "msedge",
        }
    )

    mp4 = tmp_path / "clip.mp4"
    mp4.write_bytes(b"\x00\x00\x00\x18ftypmp42")
    factory = _make_fake_upload_playwright_factory()

    with pytest.raises(PermissionError, match="youtube_profiles"):
        youtube_studio.upload_clip_to_youtube(
            account_id="yt_evil01",
            video_path=mp4,
            title="Blocked Upload",
            _playwright_factory=factory,
        )

    assert factory.launch_calls == []
    assert not (outside_dir / ".larc_upload.lock").exists()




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


def test_schedule_exact_time_picker_avoids_1215_prefix_collision_and_supports_indonesian_dot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LARCCLIPPER_DATA_DIR", str(tmp_path))
    prof = youtube_profiles.get_youtube_profiles_dir() / "yt_timeexact01"
    prof.mkdir(parents=True)
    youtube_profiles.upsert_account(
        {
            "id": "yt_timeexact01",
            "channelId": "UCexact01",
            "channelName": "Exact Time Creator",
            "handle": "@exacttime",
            "avatarUrl": "",
            "profileDir": str(prof),
            "browserChannel": "msedge",
        }
    )

    mp4 = tmp_path / "exact_time.mp4"
    mp4.write_bytes(b"\x00\x00\x00\x18ftypmp42")

    # 1. Explicit English month abbreviation + 24h dot format in parse_and_validate_schedule
    tz = timezone(timedelta(hours=7))
    dec_now = datetime(2026, 12, 10, 10, 0, tzinfo=tz)
    dec_parsed = youtube_studio.parse_and_validate_schedule("2026-12-12T14:15", now=dec_now)
    assert dec_parsed["date_us"] == "Dec 12, 2026"
    assert dec_parsed["time_12h"] == "2:15 PM"
    assert dec_parsed["time_24h"] == "14:15"
    assert dec_parsed["time_24h_dot"] == "14.15"

    future_215pm = (datetime.now().astimezone() + timedelta(days=2)).replace(
        hour=14, minute=15, second=0, microsecond=0
    )

    # 2. Listbox with "12:15 PM" preceding "2:15 PM" MUST select "2:15 PM" (never "12:15 PM")
    for listbox_only in (True, False):
        factory = _make_fake_upload_playwright_factory(
            listbox_only_time_picker=listbox_only,
            time_options=["12:00 PM", "12:15 PM", "2:00 PM", "2:15 PM"],
            published_url="https://youtu.be/exact215pm",
        )
        with mock.patch.object(
            youtube_profiles, "detect_system_browsers", return_value=_stub_browser_available()
        ):
            res = youtube_studio.upload_clip_to_youtube(
                account_id="yt_timeexact01",
                video_path=mp4,
                title="Exact 2:15 PM Clip",
                mode="schedule",
                schedule_at=future_215pm.strftime("%Y-%m-%dT%H:%M"),
                poll_interval_sec=0.01,
                _playwright_factory=factory,
            )
        assert res["ok"] is True
        assert factory.page.time_value == "2:15 PM"

    # 3. Indonesian 24h dot format listbox ("14.15" and "02.15")
    factory_id = _make_fake_upload_playwright_factory(
        listbox_only_time_picker=True,
        time_options=["02.15", "12.15", "14.00", "14.15"],
        published_url="https://youtu.be/exact1415id",
    )
    with mock.patch.object(
        youtube_profiles, "detect_system_browsers", return_value=_stub_browser_available()
    ):
        res_id = youtube_studio.upload_clip_to_youtube(
            account_id="yt_timeexact01",
            video_path=mp4,
            title="Exact 14.15 ID Clip",
            mode="schedule",
            schedule_at=future_215pm.strftime("%Y-%m-%dT%H:%M"),
            poll_interval_sec=0.01,
            _playwright_factory=factory_id,
        )
    assert res_id["ok"] is True
    assert factory_id.page.time_value == "14.15"


def test_confirm_youtube_channel_waits_for_delayed_polymer_metadata_hydration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LARCCLIPPER_DATA_DIR", str(tmp_path))
    prof = youtube_profiles.get_youtube_profiles_dir() / "yt_metahydrate01"
    prof.mkdir(parents=True)

    factory = _FakePlaywrightFactory.__new__(_FakePlaywrightFactory)
    page = _FakeStudioPage(
        factory,
        initial_url="https://studio.youtube.com/channel/UCHydrBrand/videos",
        studio_target_url="https://studio.youtube.com/channel/UCHydrBrand/videos",
        channel_meta_polls=[
            {},  # Poll 1: DOM not hydrated yet -> fallback "YouTube Channel (UCHydrBrand)"
            {"channelName": "Larc Hydrated"},  # Poll 2: name hydrated, waiting briefly for handle/avatar
            {
                "channelName": "Larc Hydrated",
                "handle": "@larchydrated",
                "avatarUrl": "https://yt3.ggpht.com/hydrated",
            },
        ],
    )
    _FakePlaywrightFactory.__init__(factory, page)

    with mock.patch.object(
        youtube_profiles, "detect_system_browsers", return_value=_stub_browser_available()
    ):
        res = youtube_studio.confirm_youtube_channel(
            "yt_metahydrate01",
            browser_channel="msedge",
            meta_timeout_sec=2.0,
            poll_interval_sec=0.01,
            _playwright_factory=factory,
        )

    assert res["account"]["channelId"] == "UCHydrBrand"
    assert res["account"]["channelName"] == "Larc Hydrated"
    assert res["account"]["handle"] == "@larchydrated"
    assert res["account"]["avatarUrl"] == "https://yt3.ggpht.com/hydrated"
    assert factory.contexts_closed == 1


def test_upload_aborts_immediately_when_browser_page_closed_mid_auth_ypp_or_transfer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LARCCLIPPER_DATA_DIR", str(tmp_path))
    prof = youtube_profiles.get_youtube_profiles_dir() / "yt_closed01"
    prof.mkdir(parents=True)
    youtube_profiles.upsert_account(
        {
            "id": "yt_closed01",
            "channelId": "UCclosed01",
            "channelName": "Closed Guard",
            "handle": "@closed",
            "avatarUrl": "",
            "profileDir": str(prof),
            "browserChannel": "msedge",
        }
    )

    mp4 = tmp_path / "closed.mp4"
    mp4.write_bytes(b"\x00\x00\x00\x18ftypmp42")

    # 1. Closed mid-auth with long 300s timeout aborts immediately
    auth_factory = _make_fake_upload_playwright_factory(close_after_auth_polls=2)
    with mock.patch.object(
        youtube_profiles, "detect_system_browsers", return_value=_stub_browser_available()
    ):
        with pytest.raises(RuntimeError, match="closed"):
            youtube_studio.upload_clip_to_youtube(
                account_id="yt_closed01",
                video_path=mp4,
                title="Closed Mid Auth",
                auth_timeout_sec=300.0,
                poll_interval_sec=0.01,
                _playwright_factory=auth_factory,
            )
    assert auth_factory.contexts_closed == 1

    # 2. Closed mid-YPP user action with long 300s timeout aborts immediately
    ypp_factory = _make_fake_upload_playwright_factory(
        simulate_ypp_pause_polls=5,
        close_after_ypp_polls=2,
    )
    with mock.patch.object(
        youtube_profiles, "detect_system_browsers", return_value=_stub_browser_available()
    ):
        with pytest.raises(RuntimeError, match="closed"):
            youtube_studio.upload_clip_to_youtube(
                account_id="yt_closed01",
                video_path=mp4,
                title="Closed Mid YPP",
                user_action_timeout_sec=300.0,
                poll_interval_sec=0.01,
                _playwright_factory=ypp_factory,
            )
    assert ypp_factory.contexts_closed == 1

    # 3. Closed mid-transfer with long 1800s timeout aborts immediately
    xfer_factory = _make_fake_upload_playwright_factory(
        simulate_transfer_polls=10,
        close_after_transfer_polls=2,
    )
    with mock.patch.object(
        youtube_profiles, "detect_system_browsers", return_value=_stub_browser_available()
    ):
        with pytest.raises(RuntimeError, match="closed"):
            youtube_studio.upload_clip_to_youtube(
                account_id="yt_closed01",
                video_path=mp4,
                title="Closed Mid Transfer",
                upload_timeout_sec=1800.0,
                poll_interval_sec=0.01,
                _playwright_factory=xfer_factory,
            )
    assert xfer_factory.contexts_closed == 1


def test_launch_existing_browser_lock_executable_fallback_and_indonesian_mengunggah(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LARCCLIPPER_DATA_DIR", str(tmp_path))
    prof = youtube_profiles.get_youtube_profiles_dir() / "yt_id01"
    prof.mkdir(parents=True)
    youtube_profiles.upsert_account(
        {
            "id": "yt_id01",
            "channelId": "UCid01",
            "channelName": "Indonesian Creator",
            "handle": "@idcreator",
            "avatarUrl": "",
            "profileDir": str(prof),
            "browserChannel": "msedge",
        }
    )

    mp4 = tmp_path / "id_clip.mp4"
    mp4.write_bytes(b"\x00\x00\x00\x18ftypmp42")

    # 1. "Opening in existing browser session" triggers user-friendly lock RuntimeError
    lock_factory = _make_fake_upload_playwright_factory()
    lock_factory.launch_errors.append(RuntimeError("Opening in existing browser session."))
    with mock.patch.object(
        youtube_profiles, "detect_system_browsers", return_value=_stub_browser_available()
    ):
        with pytest.raises(RuntimeError, match="another Edge/Chrome window"):
            youtube_studio.upload_clip_to_youtube(
                account_id="yt_id01",
                video_path=mp4,
                title="Lock Error",
                _playwright_factory=lock_factory,
            )

    # 2. channel= executable-not-found falls back to executable_path=browserPath AND waits on "Mengunggah 45%"
    fb_factory = _make_fake_upload_playwright_factory(
        simulate_transfer_polls=1,
        transfer_progress_text="Mengunggah 45%",
        published_url="https://youtu.be/idUpload99",
    )
    fb_factory.launch_errors.append(
        RuntimeError("Chromium distribution 'msedge' is not found at default location")
    )
    with mock.patch.object(
        youtube_profiles, "detect_system_browsers", return_value=_stub_browser_available()
    ):
        res = youtube_studio.upload_clip_to_youtube(
            account_id="yt_id01",
            video_path=mp4,
            title="Fallback Executable & Mengunggah",
            poll_interval_sec=0.01,
            _playwright_factory=fb_factory,
        )

    assert res["ok"] is True
    assert res["youtubeUrl"] == "https://youtu.be/idUpload99"
    assert len(fb_factory.launch_calls) == 2
    assert fb_factory.launch_calls[0]["channel"] == "msedge"
    assert (
        fb_factory.launch_calls[1]["executable_path"]
        == "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe"
    )
    assert "channel" not in fb_factory.launch_calls[1]
    assert fb_factory.launch_calls[1]["headless"] is False
