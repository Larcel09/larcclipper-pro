"""Integration tests for Task 4: JSON-Lines sidecar stdio IPC protocol."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from unittest import mock

import pytest

from larcclipper_core import constants, sidecar


def test_sidecar_subprocess_ping_probe_and_error(tmp_path: Path) -> None:
    """Spawn `python -m larcclipper_core.sidecar` and verify real JSON-Lines round-trip."""
    env = os.environ.copy()
    env["LARCCLIPPER_DATA_DIR"] = str(tmp_path / "appdata")
    env["PYTHONIOENCODING"] = "utf-8"

    requests_lines = "\n".join(
        [
            json.dumps({"id": "1", "command": "ping", "params": {}}),
            json.dumps({"id": "2", "command": "probe_dependencies", "params": {}}),
            json.dumps({"id": "3", "command": "detect_gpu", "params": {}}),
            json.dumps({"id": "4", "command": "unknown_cmd_xyz", "params": {}}),
            json.dumps({"id": "5", "command": "shutdown", "params": {}}),
        ]
    ) + "\n"

    proc = subprocess.run(
        [sys.executable, "-m", "larcclipper_core.sidecar"],
        input=requests_lines,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        timeout=30,
    )
    assert proc.returncode == 0, proc.stderr

    lines = [json.loads(ln) for ln in proc.stdout.splitlines() if ln.strip()]
    responses = {item["id"]: item for item in lines if item.get("type") == "response"}

    assert responses["1"]["ok"] is True
    assert responses["1"]["data"]["version"] == "0.5.5"
    assert responses["1"]["data"]["status"] == "ok"

    assert responses["2"]["ok"] is True
    assert responses["2"]["data"]["all_core_ready"] is False
    assert responses["2"]["data"]["yt_dlp"]["installed"] is False

    assert responses["3"]["ok"] is True
    assert "encoder" in responses["3"]["data"]
    assert "hardware_gpus" in responses["3"]["data"]

    assert responses["4"]["ok"] is False
    assert "Unknown sidecar command" in responses["4"]["error"]

    assert responses["5"]["ok"] is True


def test_sidecar_dispatch_cookies_lifecycle(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("LARCCLIPPER_DATA_DIR", str(tmp_path / "appdata"))
    res_empty = sidecar.dispatch_command("load_cookies_status")
    assert res_empty["configured"] is False

    saved = sidecar.dispatch_command(
        "save_cookies",
        {
            "content": "# Netscape HTTP Cookie File\n.youtube.com\tTRUE\t/\tTRUE\t2147483647\tSID\tok\n"
        },
    )
    assert saved["saved"] is True

    loaded = sidecar.dispatch_command("load_cookies_status")
    assert loaded["configured"] is True
    assert loaded["has_youtube"] is True

    sidecar.dispatch_command("clear_cookies")
    assert sidecar.dispatch_command("load_cookies_status")["configured"] is False


def test_sidecar_lazy_import_hygiene_and_legacy_repliz_s3_removed() -> None:
    repo_root = Path(__file__).resolve().parents[1]
    top_lines = "\n".join(
        (repo_root / "larcclipper_core" / "sidecar.py")
        .read_text(encoding="utf-8")
        .splitlines()[:60]
    )
    for forbidden in ("playwright", "youtube_studio", "youtube_profiles", "repliz", "s3_uploader"):
        assert forbidden not in top_lines

    assert not hasattr(constants, "DEFAULT_REPLIZ_BASE_URL")
    assert not (repo_root / "larcclipper_core" / "repliz.py").exists()
    assert not (repo_root / "larcclipper_core" / "s3_uploader.py").exists()

    for legacy_cmd in ("repliz_list_accounts", "s3_test_connection", "repliz_schedule_post"):
        with pytest.raises(ValueError, match="Unknown sidecar command"):
            sidecar.dispatch_command(legacy_cmd, {})


def test_sidecar_youtube_commands_dispatch_and_forward_progress() -> None:
    from larcclipper_core import youtube_profiles, youtube_studio

    with mock.patch.object(
        youtube_profiles,
        "detect_system_browsers",
        return_value={
            "available": True,
            "browserChannel": "chrome",
            "browserPath": "C:/Chrome/chrome.exe",
            "detectedBrowsers": ["chrome"],
        },
    ) as m_probe:
        probe = sidecar.dispatch_command("youtube_probe_browser", {"preferred": "chrome"})
        assert probe["available"] is True
        assert probe["browserChannel"] == "chrome"
        m_probe.assert_called_once_with(preferred="chrome")

    with mock.patch.object(
        youtube_profiles,
        "list_accounts",
        return_value=[{"id": "yt_1", "channelId": "UC123", "isDefault": True}],
    ) as m_list:
        listed = sidecar.dispatch_command("youtube_list_accounts", {})
        assert listed == {"accounts": [{"id": "yt_1", "channelId": "UC123", "isDefault": True}]}
        m_list.assert_called_once_with()

    with mock.patch.object(
        youtube_profiles,
        "begin_native_login",
        return_value={
            "profileId": "yt_new1",
            "profileDir": "C:/data/youtube_profiles/yt_new1",
            "browserChannel": "chrome",
            "browserPath": "C:/Chrome/chrome.exe",
            "pid": 1234,
            "accountId": None,
        },
    ) as m_begin:
        started = sidecar.dispatch_command(
            "youtube_begin_login", {"browser_channel": "chrome"}
        )
        assert started["profileId"] == "yt_new1"
        m_begin.assert_called_once_with(account_id=None, browser_channel="chrome")

    with mock.patch.object(
        youtube_studio,
        "confirm_youtube_channel",
        return_value={
            "account": {"id": "yt_new1", "channelId": "UC999"},
            "accounts": [{"id": "yt_new1", "channelId": "UC999"}],
        },
    ) as m_confirm:
        confirmed = sidecar.dispatch_command(
            "youtube_confirm_login",
            {"profile_id": "yt_new1", "account_id": "yt_1", "browser_channel": "chrome"},
        )
        assert confirmed["account"]["channelId"] == "UC999"
        assert m_confirm.call_args.args == ("yt_new1",)
        assert m_confirm.call_args.kwargs["account_id"] == "yt_1"
        assert m_confirm.call_args.kwargs["browser_channel"] == "chrome"

    with mock.patch.object(
        youtube_profiles,
        "cancel_native_login",
        return_value={"cancelled": True, "accounts": []},
    ) as m_cancel:
        cancelled = sidecar.dispatch_command(
            "youtube_cancel_login", {"profile_id": "yt_new1"}
        )
        assert cancelled["cancelled"] is True
        m_cancel.assert_called_once_with("yt_new1")

    with mock.patch.object(
        youtube_profiles,
        "set_default_account",
        return_value=[{"id": "yt_1", "isDefault": True}],
    ) as m_default:
        defaulted = sidecar.dispatch_command(
            "youtube_set_default_account", {"account_id": "yt_1"}
        )
        assert defaulted == {"accounts": [{"id": "yt_1", "isDefault": True}]}
        m_default.assert_called_once_with("yt_1")

    with mock.patch.object(
        youtube_profiles,
        "disconnect_account",
        return_value=(True, []),
    ) as m_disconnect:
        disconnected = sidecar.dispatch_command(
            "youtube_disconnect_account", {"account_id": "yt_1"}
        )
        assert disconnected == {"deleted": True, "accounts": []}
        m_disconnect.assert_called_once_with("yt_1")

    emitted: list[tuple[str, dict]] = []

    def fake_upload(**kwargs):
        kwargs["on_progress"](
            {"clipId": "clip_42", "stage": "uploading_file", "percent": 25.0, "message": "Uploading"}
        )
        return {
            "ok": True,
            "status": "scheduled",
            "youtubeUrl": "https://youtu.be/dQw4w9WgXcQ",
            "channelId": "UC123",
            "accountId": "yt_1",
            "scheduledAt": "2026-12-31T19:00:00+07:00",
            "visibility": "public",
        }

    with mock.patch.object(youtube_studio, "upload_clip_to_youtube", side_effect=fake_upload) as m_up:
        res = sidecar.dispatch_command(
            "youtube_upload_clip",
            {
                "account_id": "yt_1",
                "local_file_path": "C:/clips/master.mp4",
                "title": "My Short",
                "description": "Clip desc",
                "mode": "schedule",
                "visibility": "public",
                "schedule_at": "2026-12-31T19:00",
                "clip_dir": "C:/sessions/s1/clips/clip_42",
                "clip_id": "clip_42",
                "sessions_dir": "C:/sessions",
            },
            emit=lambda ev, data: emitted.append((ev, data)),
        )
        assert res["ok"] is True
        assert res["status"] == "scheduled"
        assert res["youtubeUrl"] == "https://youtu.be/dQw4w9WgXcQ"
        assert m_up.call_args.kwargs["account_id"] == "yt_1"
        assert m_up.call_args.kwargs["video_path"] == "C:/clips/master.mp4"
        assert m_up.call_args.kwargs["sessions_root"] == "C:/sessions"
        assert emitted == [
            (
                "youtube_progress",
                {"clipId": "clip_42", "stage": "uploading_file", "percent": 25.0, "message": "Uploading"},
            )
        ]


def test_sidecar_self_check_includes_playwright_and_driver(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    res = sidecar.dispatch_command("self_check", {})
    assert res["ok"] is True
    assert res["modules"]["playwright"] is True
    assert res["playwright_driver_ready"] is True
    assert "playwright_driver" not in res["errors"]

    import playwright._impl._driver as pw_driver

    missing_node = tmp_path / "missing_node.exe"
    missing_cli = tmp_path / "missing_cli.js"
    monkeypatch.setattr(pw_driver, "compute_driver_executable", lambda: (str(missing_node), str(missing_cli)))
    fail_res = sidecar.dispatch_command("self_check", {})
    assert fail_res["playwright_driver_ready"] is False
    assert fail_res["ok"] is False
    assert "playwright_driver" in fail_res["errors"]
