"""Tests for v0.5.5 YouTube profile store, browser discovery, native login & clip publish metadata."""

from __future__ import annotations

import json
import os
import sys
import threading
import time
from pathlib import Path
from unittest import mock

import pytest

from larcclipper_core import session, youtube_profiles


def test_detect_system_browsers_uses_google_chrome_only_and_ignores_edge(tmp_path: Path) -> None:
    edge = tmp_path / "msedge.exe"
    chrome = tmp_path / "chrome.exe"
    edge.write_bytes(b"MZ")

    # Even when msedge.exe is present, automation must NOT pick Edge when Chrome is missing
    with mock.patch.object(
        youtube_profiles,
        "_candidate_browser_paths",
        return_value={"msedge": [edge], "chrome": [chrome]},
    ):
        res_missing = youtube_profiles.detect_system_browsers()
        assert res_missing["available"] is False
        assert res_missing["browserChannel"] == ""
        assert res_missing["browserPath"] == ""
        assert res_missing["detectedBrowsers"] == []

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

        # Legacy preferred="msedge" still resolves Google Chrome
        res_legacy = youtube_profiles.detect_system_browsers(preferred="msedge")
        assert res_legacy["browserChannel"] == "chrome"
        assert res_legacy["browserPath"] == str(chrome)


def test_detect_system_browsers_reports_unavailable_when_chrome_missing(tmp_path: Path) -> None:
    missing = tmp_path / "nope.exe"
    with mock.patch.object(
        youtube_profiles,
        "_candidate_browser_paths",
        return_value={"chrome": [missing]},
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
            "browserChannel": "chrome",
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
            "browserChannel": "chrome",
        }
    )
    assert len(all_relogin) == 2
    assert acc1_relogin["isDefault"] is True
    assert acc1_relogin["channelName"] == "Channel One Renamed"

    # Re-upsert with empty id reuses matched[0]["id"] instead of generating a random id
    acc1_empty_id, all_empty_id = youtube_profiles.upsert_account(
        {
            "id": "",
            "channelId": "UC111",
            "channelName": "Channel One Reused ID",
            "handle": "@one_new",
            "avatarUrl": "https://yt3.ggpht.com/b",
            "profileDir": str(p1),
            "browserChannel": "chrome",
        }
    )
    assert len(all_empty_id) == 2
    assert acc1_empty_id["id"] == acc1_relogin["id"]
    assert acc1_empty_id["channelName"] == "Channel One Reused ID"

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
    fake_chrome = tmp_path / "chrome.exe"
    fake_chrome.write_bytes(b"MZ")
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
        with pytest.raises(RuntimeError, match="Google Chrome"):
            youtube_profiles.begin_native_login()

    # 2. Brand-new login launches without --enable-automation and deletes uncommitted profile dir on cancel
    with mock.patch.object(
        youtube_profiles,
        "detect_system_browsers",
        return_value={
            "available": True,
            "browserChannel": "chrome",
            "browserPath": str(fake_chrome),
            "detectedBrowsers": ["chrome"],
        },
    ), mock.patch.object(youtube_profiles.subprocess, "Popen", side_effect=fake_popen):
        started = youtube_profiles.begin_native_login()

    assert started["browserChannel"] == "chrome"
    assert started["browserPath"] == str(fake_chrome)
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
            "browserChannel": "chrome",
        }
    )

    with mock.patch.object(
        youtube_profiles,
        "detect_system_browsers",
        return_value={
            "available": True,
            "browserChannel": "chrome",
            "browserPath": str(fake_chrome),
            "detectedBrowsers": ["chrome"],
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


def test_cross_process_pending_login_persistence_and_graceful_close(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LARCCLIPPER_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(sys, "platform", "win32")
    youtube_profiles._PENDING_LOGINS.clear()

    fake_chrome = tmp_path / "chrome.exe"
    fake_chrome.write_bytes(b"MZ")
    spawned_pids = [55101, 55102, 55103, 55104]

    class FakeProc:
        def __init__(self, pid: int) -> None:
            self.pid = pid
            self._alive = True

        def poll(self) -> int | None:
            return None if self._alive else 0

        def terminate(self) -> None:
            self._alive = False

        def wait(self, timeout: float = 0) -> int:
            return 0

    def fake_popen(_cmd: list[str], **_kwargs: object) -> FakeProc:
        return FakeProc(pid=spawned_pids.pop(0))

    browser_stub = {
        "available": True,
        "browserChannel": "chrome",
        "browserPath": str(fake_chrome),
        "detectedBrowsers": ["chrome"],
    }

    # 1. Process #1 starts native login -> persisted atomically to youtube_pending_logins.json
    with mock.patch.object(
        youtube_profiles, "detect_system_browsers", return_value=browser_stub
    ), mock.patch.object(youtube_profiles.subprocess, "Popen", side_effect=fake_popen):
        started = youtube_profiles.begin_native_login()

    pending_file = youtube_profiles.get_youtube_pending_logins_path()
    assert pending_file.is_file()
    persisted = json.loads(pending_file.read_text(encoding="utf-8"))
    rec = persisted["pending"][started["profileId"]]
    assert rec["profileId"] == started["profileId"]
    assert rec["profileDir"] == started["profileDir"]
    assert rec["pid"] == 55101
    assert rec["browserChannel"] == "chrome"
    assert rec["browserPath"] == str(fake_chrome)
    assert rec["accountId"] is None
    assert rec["createdAt"]
    assert "proc" not in rec

    # Simulate Process #2: wipe in-memory _PENDING_LOGINS
    youtube_profiles._PENDING_LOGINS.clear()

    taskkill_calls: list[list[str]] = []
    alive_state = {"alive": True}

    def fake_is_alive(pid: int) -> bool:
        return pid == 55101 and alive_state["alive"]

    def fake_run(cmd: list[str], **_kwargs: object) -> mock.Mock:
        taskkill_calls.append(list(cmd))
        if cmd == ["taskkill", "/PID", "55101"]:
            alive_state["alive"] = False
        return mock.Mock(returncode=0, stdout="", stderr="")

    with mock.patch.object(
        youtube_profiles, "_is_pid_alive", side_effect=fake_is_alive
    ), mock.patch.object(
        youtube_profiles, "_pid_matches_browser", return_value=True
    ) as m_match, mock.patch.object(
        youtube_profiles.subprocess, "run", side_effect=fake_run
    ):
        closed = youtube_profiles.close_pending_login(started["profileId"], wait_sec=1.0)

    assert closed is True
    m_match.assert_called_once_with(55101, "chrome")
    # Graceful taskkill WITHOUT /F must be sent first, and /F must NOT run when process exits cleanly
    assert taskkill_calls == [["taskkill", "/PID", "55101"]]
    persisted_after = json.loads(pending_file.read_text(encoding="utf-8"))
    assert started["profileId"] not in persisted_after["pending"]

    # 2. Cross-process cancel_native_login recovers persisted record, closes browser gracefully, deletes dir
    with mock.patch.object(
        youtube_profiles, "detect_system_browsers", return_value=browser_stub
    ), mock.patch.object(youtube_profiles.subprocess, "Popen", side_effect=fake_popen):
        started2 = youtube_profiles.begin_native_login()
    assert Path(started2["profileDir"]).is_dir()
    youtube_profiles._PENDING_LOGINS.clear()

    cancel_calls: list[list[str]] = []
    cancel_alive = {"alive": True}

    def fake_run_cancel(cmd: list[str], **_kwargs: object) -> mock.Mock:
        cancel_calls.append(list(cmd))
        if cmd == ["taskkill", "/PID", "55102"]:
            cancel_alive["alive"] = False
        return mock.Mock(returncode=0, stdout="", stderr="")

    with mock.patch.object(
        youtube_profiles,
        "_is_pid_alive",
        side_effect=lambda pid: pid == 55102 and cancel_alive["alive"],
    ), mock.patch.object(
        youtube_profiles, "_pid_matches_browser", return_value=True
    ), mock.patch.object(
        youtube_profiles.subprocess, "run", side_effect=fake_run_cancel
    ):
        cancelled = youtube_profiles.cancel_native_login(started2["profileId"])

    assert cancelled["cancelled"] is True
    assert cancel_calls == [["taskkill", "/PID", "55102"]]
    assert not Path(started2["profileDir"]).exists()

    # 3. Cross-process fallback to /F /T when browser ignores WM_CLOSE, plus PID-reuse guard
    with mock.patch.object(
        youtube_profiles, "detect_system_browsers", return_value=browser_stub
    ), mock.patch.object(youtube_profiles.subprocess, "Popen", side_effect=fake_popen):
        started3 = youtube_profiles.begin_native_login()
    youtube_profiles._PENDING_LOGINS.clear()

    force_calls: list[list[str]] = []

    def fake_run_stuck(cmd: list[str], **_kwargs: object) -> mock.Mock:
        force_calls.append(list(cmd))
        return mock.Mock(returncode=0, stdout="", stderr="")

    with mock.patch.object(
        youtube_profiles, "_is_pid_alive", return_value=True
    ), mock.patch.object(
        youtube_profiles, "_pid_matches_browser", return_value=True
    ), mock.patch.object(
        youtube_profiles.subprocess, "run", side_effect=fake_run_stuck
    ):
        assert youtube_profiles.close_pending_login(started3["profileId"], wait_sec=0.05) is True

    assert force_calls == [
        ["taskkill", "/PID", "55103"],
        ["taskkill", "/F", "/T", "/PID", "55103"],
    ]

    # 4. Cross-process disconnect_account closes pending login from disk before removing profile dir
    acc_dir = youtube_profiles.get_youtube_profiles_dir() / "yt_crossdisc"
    acc_dir.mkdir(parents=True)
    youtube_profiles.upsert_account(
        {
            "id": "yt_crossdisc",
            "channelId": "UCCROSS",
            "channelName": "Cross Disc",
            "handle": "@cross",
            "avatarUrl": "",
            "profileDir": str(acc_dir),
            "browserChannel": "chrome",
        }
    )
    with mock.patch.object(
        youtube_profiles, "detect_system_browsers", return_value=browser_stub
    ), mock.patch.object(youtube_profiles.subprocess, "Popen", side_effect=fake_popen):
        youtube_profiles.begin_native_login(account_id="yt_crossdisc")
    youtube_profiles._PENDING_LOGINS.clear()

    disc_calls: list[list[str]] = []
    disc_alive = {"alive": True}

    def fake_run_disc(cmd: list[str], **_kwargs: object) -> mock.Mock:
        disc_calls.append(list(cmd))
        if cmd == ["taskkill", "/PID", "55104"]:
            disc_alive["alive"] = False
        return mock.Mock(returncode=0, stdout="", stderr="")

    with mock.patch.object(
        youtube_profiles,
        "_is_pid_alive",
        side_effect=lambda pid: pid == 55104 and disc_alive["alive"],
    ), mock.patch.object(
        youtube_profiles, "_pid_matches_browser", return_value=True
    ), mock.patch.object(
        youtube_profiles.subprocess, "run", side_effect=fake_run_disc
    ):
        deleted, remaining = youtube_profiles.disconnect_account("yt_crossdisc")

    assert deleted is True
    assert remaining == []
    assert disc_calls == [["taskkill", "/PID", "55104"]]
    assert not acc_dir.exists()


def test_is_pid_alive_win64_and_empty_profile_dir_guard(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LARCCLIPPER_DATA_DIR", str(tmp_path))
    assert youtube_profiles._is_pid_alive(os.getpid()) is True
    assert youtube_profiles._is_pid_alive(99999999) is False
    assert youtube_profiles._is_pid_alive(0) is False

    if sys.platform == "win32":
        # Current test process is python.exe, so browser PID-reuse guard must return False
        assert youtube_profiles._pid_matches_browser(os.getpid(), "msedge") is False
        assert youtube_profiles._pid_matches_browser(os.getpid(), "chrome") is False

    # Empty profileDir in persisted pending login must not call _wait_for_chromium_lock_release(Path("."))
    youtube_profiles._PENDING_LOGINS.clear()
    youtube_profiles.get_youtube_pending_logins_path().write_text(
        json.dumps(
            {
                "pending": {
                    "yt_emptydir": {
                        "profileId": "yt_emptydir",
                        "profileDir": "",
                        "pid": 0,
                        "browserChannel": "chrome",
                        "browserPath": "",
                        "accountId": None,
                        "createdAt": "2026-12-11T00:00:00Z",
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    with mock.patch.object(youtube_profiles, "_wait_for_chromium_lock_release") as m_wait_lock:
        assert youtube_profiles.close_pending_login("yt_emptydir") is True
        m_wait_lock.assert_not_called()
