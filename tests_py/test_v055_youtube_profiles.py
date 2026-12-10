"""Tests for v0.5.5 YouTube profile store, browser discovery, native login & clip publish metadata."""

from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from unittest import mock

import pytest

from larcclipper_core import session, youtube_profiles


def test_detect_system_browsers_prefers_msedge_and_falls_back_to_chrome(tmp_path: Path) -> None:
    edge = tmp_path / "msedge.exe"
    chrome = tmp_path / "chrome.exe"
    chrome.write_bytes(b"MZ")

    with mock.patch.object(
        youtube_profiles,
        "_candidate_browser_paths",
        return_value={"msedge": [edge], "chrome": [chrome]},
    ):
        res = youtube_profiles.detect_system_browsers()
        assert res["available"] is True
        assert res["browserChannel"] == "chrome"
        assert res["browserPath"] == str(chrome)
        assert res["detectedBrowsers"] == ["chrome"]

    edge.write_bytes(b"MZ")
    with mock.patch.object(
        youtube_profiles,
        "_candidate_browser_paths",
        return_value={"msedge": [edge], "chrome": [chrome]},
    ):
        res2 = youtube_profiles.detect_system_browsers()
        assert res2["available"] is True
        assert res2["browserChannel"] == "msedge"
        assert res2["browserPath"] == str(edge)
        assert res2["detectedBrowsers"] == ["msedge", "chrome"]

        res_chrome = youtube_profiles.detect_system_browsers(preferred="chrome")
        assert res_chrome["browserChannel"] == "chrome"
        assert res_chrome["browserPath"] == str(chrome)


def test_detect_system_browsers_reports_unavailable_when_none_installed(tmp_path: Path) -> None:
    missing = tmp_path / "nope.exe"
    with mock.patch.object(
        youtube_profiles,
        "_candidate_browser_paths",
        return_value={"msedge": [missing], "chrome": [missing]},
    ):
        res = youtube_profiles.detect_system_browsers()
        assert res["available"] is False
        assert res["browserChannel"] == ""
        assert res["browserPath"] == ""
        assert res["detectedBrowsers"] == []


def test_accounts_crud_default_promotion_and_path_traversal_guard(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LARCCLIPPER_DATA_DIR", str(tmp_path))
    p1 = youtube_profiles.get_youtube_profiles_dir() / "yt_chan01"
    p2 = youtube_profiles.get_youtube_profiles_dir() / "yt_chan02"
    p1.mkdir(parents=True)
    p2.mkdir(parents=True)

    acc1, all1 = youtube_profiles.upsert_account(
        {
            "id": "yt_chan01",
            "channelId": "UC111",
            "channelName": "Channel One",
            "handle": "@one",
            "avatarUrl": "https://yt3.ggpht.com/a",
            "profileDir": str(p1),
            "browserChannel": "msedge",
        }
    )
    assert acc1["isDefault"] is True
    assert acc1["connectedAt"]
    assert len(all1) == 1
    assert youtube_profiles.get_account("yt_chan01") == acc1

    acc2, all2 = youtube_profiles.upsert_account(
        {
            "id": "yt_chan02",
            "channelId": "UC222",
            "channelName": "Channel Two",
            "handle": "@two",
            "avatarUrl": "",
            "profileDir": str(p2),
            "browserChannel": "chrome",
        }
    )
    assert acc2["isDefault"] is False
    assert len(all2) == 2

    # Deduplicates by channelId and preserves existing isDefault on re-login
    acc1_relogin, all_relogin = youtube_profiles.upsert_account(
        {
            "id": "yt_chan01_relogin",
            "channelId": "UC111",
            "channelName": "Channel One Renamed",
            "handle": "@one_new",
            "avatarUrl": "https://yt3.ggpht.com/b",
            "profileDir": str(p1),
            "browserChannel": "msedge",
        }
    )
    assert len(all_relogin) == 2
    assert acc1_relogin["isDefault"] is True
    assert acc1_relogin["channelName"] == "Channel One Renamed"

    # Explicit set_default_account switches default cleanly
    switched = youtube_profiles.set_default_account("yt_chan02")
    by_id = {a["id"]: a for a in switched}
    assert by_id["yt_chan02"]["isDefault"] is True
    assert by_id[acc1_relogin["id"]]["isDefault"] is False

    # Switch back to acc1_relogin as default, then disconnect it -> promotes yt_chan02
    youtube_profiles.set_default_account(acc1_relogin["id"])
    deleted, remaining = youtube_profiles.disconnect_account(acc1_relogin["id"])
    assert deleted is True
    assert not p1.exists()
    assert len(remaining) == 1
    assert remaining[0]["id"] == "yt_chan02"
    assert remaining[0]["isDefault"] is True

    # Disconnecting unknown account returns False without touching accounts
    deleted_missing, still_there = youtube_profiles.disconnect_account("yt_does_not_exist")
    assert deleted_missing is False
    assert len(still_there) == 1

    # Path traversal guard: corrupt profileDir outside youtube_profiles MUST NOT be deleted
    victim = tmp_path / "outside_precious_dir"
    victim.mkdir()
    (victim / "keep.txt").write_text("safe", encoding="utf-8")
    raw = json.loads(youtube_profiles.get_youtube_accounts_path().read_text(encoding="utf-8"))
    raw["accounts"][0]["profileDir"] = str(victim)
    youtube_profiles.get_youtube_accounts_path().write_text(json.dumps(raw), encoding="utf-8")

    deleted2, remaining2 = youtube_profiles.disconnect_account("yt_chan02")
    assert deleted2 is True
    assert remaining2 == []
    assert victim.exists() and (victim / "keep.txt").is_file()


def test_begin_and_cancel_native_login_launches_without_automation_flag_and_cleans_uncommitted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LARCCLIPPER_DATA_DIR", str(tmp_path))
    fake_edge = tmp_path / "msedge.exe"
    fake_edge.write_bytes(b"MZ")
    spawned: list[list[str]] = []
    terminated: list[int] = []

    class FakeProc:
        def __init__(self, pid: int = 42424) -> None:
            self.pid = pid
            self._alive = True

        def poll(self) -> int | None:
            return None if self._alive else 0

        def terminate(self) -> None:
            terminated.append(self.pid)
            self._alive = False

        def wait(self, timeout: float = 0) -> int:
            return 0

    def fake_popen(cmd: list[str], **_kwargs: object) -> FakeProc:
        spawned.append(cmd)
        return FakeProc(pid=42420 + len(spawned))

    # 1. Missing browsers raises clear RuntimeError
    with mock.patch.object(
        youtube_profiles,
        "detect_system_browsers",
        return_value={"available": False, "browserChannel": "", "browserPath": "", "detectedBrowsers": []},
    ):
        with pytest.raises(RuntimeError, match="Edge|Chrome"):
            youtube_profiles.begin_native_login()

    # 2. Brand-new login launches without --enable-automation and deletes uncommitted profile dir on cancel
    with mock.patch.object(
        youtube_profiles,
        "detect_system_browsers",
        return_value={
            "available": True,
            "browserChannel": "msedge",
            "browserPath": str(fake_edge),
            "detectedBrowsers": ["msedge"],
        },
    ), mock.patch.object(youtube_profiles.subprocess, "Popen", side_effect=fake_popen):
        started = youtube_profiles.begin_native_login()

    assert started["browserChannel"] == "msedge"
    assert started["browserPath"] == str(fake_edge)
    assert started["accountId"] is None
    assert Path(started["profileDir"]).is_dir()
    assert any("--user-data-dir=" in arg for arg in spawned[0])
    assert "--no-first-run" in spawned[0]
    assert "--no-default-browser-check" in spawned[0]
    assert "https://studio.youtube.com" in spawned[0]
    assert not any("enable-automation" in arg for arg in spawned[0])

    cancelled = youtube_profiles.cancel_native_login(started["profileId"])
    assert cancelled["cancelled"] is True
    assert terminated == [42421]
    assert not Path(started["profileDir"]).exists()

    # 3. Re-login on an existing saved account MUST NOT delete its profile directory on cancel
    existing_dir = youtube_profiles.get_youtube_profiles_dir() / "yt_existing01"
    existing_dir.mkdir(parents=True)
    (existing_dir / "Cookies").write_text("session-data", encoding="utf-8")
    youtube_profiles.upsert_account(
        {
            "id": "yt_existing01",
            "channelId": "UCEXIST",
            "channelName": "Existing Channel",
            "handle": "@existing",
            "avatarUrl": "",
            "profileDir": str(existing_dir),
            "browserChannel": "msedge",
        }
    )

    with mock.patch.object(
        youtube_profiles,
        "detect_system_browsers",
        return_value={
            "available": True,
            "browserChannel": "msedge",
            "browserPath": str(fake_edge),
            "detectedBrowsers": ["msedge"],
        },
    ), mock.patch.object(youtube_profiles.subprocess, "Popen", side_effect=fake_popen):
        relogin = youtube_profiles.begin_native_login(account_id="yt_existing01")

    assert relogin["accountId"] == "yt_existing01"
    assert Path(relogin["profileDir"]).resolve() == existing_dir.resolve()

    relogin_cancelled = youtube_profiles.cancel_native_login(relogin["profileId"])
    assert relogin_cancelled["cancelled"] is True
    assert terminated == [42421, 42422]
    assert existing_dir.is_dir() and (existing_dir / "Cookies").is_file()


def test_profile_upload_lock_serializes_concurrent_uploads(tmp_path: Path) -> None:
    profile_dir = tmp_path / "yt_lock_test"
    profile_dir.mkdir()
    events: list[str] = []

    def worker(tag: str) -> None:
        with youtube_profiles.profile_upload_lock(profile_dir, timeout_sec=5.0):
            events.append(f"enter:{tag}")
            time.sleep(0.08)
            events.append(f"exit:{tag}")

    t1 = threading.Thread(target=worker, args=("a",))
    t2 = threading.Thread(target=worker, args=("b",))
    t1.start()
    time.sleep(0.02)
    t2.start()
    t1.join()
    t2.join()

    assert events in (
        ["enter:a", "exit:a", "enter:b", "exit:b"],
        ["enter:b", "exit:b", "enter:a", "exit:a"],
    )
    assert not (profile_dir / ".larc_upload.lock").exists()

    # Stale dead-PID lockfile is automatically cleaned and recovered
    lock_file = profile_dir / ".larc_upload.lock"
    lock_file.write_text(json.dumps({"pid": 99999999, "created_at": 1.0}), encoding="utf-8")
    with youtube_profiles.profile_upload_lock(profile_dir, timeout_sec=1.0):
        assert lock_file.is_file()
    assert not lock_file.exists()

    # Live lockfile causes timeout error without deleting the active lockfile
    lock_file.write_text(json.dumps({"pid": os.getpid(), "created_at": time.time()}), encoding="utf-8")
    with pytest.raises(TimeoutError):
        with youtube_profiles.profile_upload_lock(profile_dir, timeout_sec=0.15):
            pass
    assert lock_file.is_file()


def test_update_clip_publish_metadata_persists_and_blocks_outside_root(tmp_path: Path) -> None:
    sessions_root = tmp_path / "sessions"
    clip_dir = sessions_root / "20261211_demo" / "clips" / "clip_1"
    clip_dir.mkdir(parents=True)
    (clip_dir / "data.json").write_text(json.dumps({"id": "c1", "title": "Clip 1"}), encoding="utf-8")

    updated = session.update_clip_publish_metadata(
        clip_dir,
        status="scheduled",
        channel_id="UC123",
        account_id="yt_acc1",
        youtube_url="https://youtu.be/abc123XYZ",
        visibility="schedule",
        scheduled_at="2026-12-12T19:00:00+07:00",
        sessions_root=sessions_root,
    )
    assert updated["publish_status"] == "scheduled"
    assert updated["youtube_url"] == "https://youtu.be/abc123XYZ"
    assert updated["youtube_channel_id"] == "UC123"
    assert updated["youtube_account_id"] == "yt_acc1"
    assert updated["youtube_visibility"] == "schedule"
    assert updated["scheduled_at"] == "2026-12-12T19:00:00+07:00"
    assert isinstance(updated["published_at"], int)

    reloaded = json.loads((clip_dir / "data.json").read_text(encoding="utf-8"))
    assert reloaded["title"] == "Clip 1"
    assert reloaded["publish_status"] == "scheduled"
    assert not any(".tmp" in p.name for p in clip_dir.iterdir())

    # Invalid status is rejected
    with pytest.raises(ValueError, match="status"):
        session.update_clip_publish_metadata(
            clip_dir, status="unknown_status", sessions_root=sessions_root
        )

    # Path traversal outside sessions_root raises PermissionError
    outside = tmp_path / "evil_clip"
    outside.mkdir()
    (outside / "data.json").write_text("{}", encoding="utf-8")
    with pytest.raises(PermissionError):
        session.update_clip_publish_metadata(
            outside, status="posted", sessions_root=sessions_root
        )
