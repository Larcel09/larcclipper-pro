"""Unit tests for Task 1: constants, managed binaries, cookies, dependencies & GPU probe."""

from __future__ import annotations

import os
from pathlib import Path
from unittest import mock

import pytest

from larcclipper_core import constants, cookies, gpu, helpers


def test_app_data_dir_honors_env_override(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target = tmp_path / "custom_appdata"
    monkeypatch.delenv("LARCCLIPPER_BIN_DIR", raising=False)
    monkeypatch.delenv("LARCCLIPPER_LAUNCHER_DIR", raising=False)
    monkeypatch.setenv("LARCCLIPPER_DATA_DIR", str(target))
    assert constants.get_app_data_dir() == target
    assert constants.get_default_binaries_dir() == target / "bin"
    assert constants.get_default_sessions_dir() == target / "sessions"
    assert constants.get_default_binaries_dir().is_dir()


def test_managed_binary_resolver_ignores_system_path(tmp_path: Path) -> None:
    """Empty managed bin_dir must report ALL binaries missing even if PATH has yt-dlp."""
    empty_bin = tmp_path / "empty_bin"
    status = helpers.probe_all_dependencies(empty_bin)
    assert status["binaries_dir"] == str(empty_bin)
    assert status["yt_dlp"]["installed"] is False
    assert status["yt_dlp"]["source"] == "missing"
    assert status["ffmpeg"]["installed"] is False
    assert status["ffprobe"]["installed"] is False
    assert status["deno"]["installed"] is False
    assert status["face_landmarker"]["installed"] is False
    assert status["all_core_ready"] is False
    assert status["all_ready"] is False


def test_broken_managed_binary_reports_not_installed(tmp_path: Path) -> None:
    """A dummy/corrupt .exe file in bin_dir must NOT be marked Ready."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake = bin_dir / helpers.exe_name("yt-dlp")
    fake.write_bytes(b"not a valid executable")
    res = helpers.probe_binary_version("yt-dlp", fake, ["--version"])
    assert res["installed"] is False
    assert res["source"] == "broken"


def test_face_landmarker_size_validation(tmp_path: Path) -> None:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    model = bin_dir / constants.FACE_LANDMARKER_FILENAME
    model.write_bytes(b"too small")
    assert helpers.probe_face_landmarker(bin_dir)["installed"] is False

    model.write_bytes(b"\x00" * (constants.MIN_FACE_LANDMARKER_BYTES + 1024))
    ok = helpers.probe_face_landmarker(bin_dir)
    assert ok["installed"] is True
    assert ok["source"] == "managed"


def test_timestamp_helpers_round_trip() -> None:
    assert helpers.parse_timestamp_to_seconds("00:01:23,500") == pytest.approx(83.5)
    assert helpers.parse_timestamp_to_seconds("02:15") == pytest.approx(135.0)
    assert helpers.format_srt_timestamp(83.5) == "00:01:23,500"
    assert helpers.format_ass_timestamp(83.5) == "0:01:23.50"
    assert helpers.sanitize_filename('Bad:/Name*?"<>|') == "Bad Name"


def test_cookies_validation_and_persistence(tmp_path: Path) -> None:
    bad = cookies.validate_cookies_text("just plain text without tabs")
    assert bad["valid"] is False

    good_text = (
        "# Netscape HTTP Cookie File\n"
        ".youtube.com\tTRUE\t/\tTRUE\t2147483647\tSID\tabc123\n"
        "#HttpOnly_.google.com\tTRUE\t/\tTRUE\t2147483647\tHSID\txyz789\n"
    )
    cookie_file = tmp_path / "cookies.txt"
    saved = cookies.save_cookies(good_text, cookie_file)
    assert saved["saved"] is True
    assert saved["cookie_count"] == 2
    assert saved["has_youtube"] is True
    assert saved["has_google"] is True

    loaded = cookies.load_cookies_status(cookie_file)
    assert loaded["configured"] is True
    assert loaded["cookie_count"] == 2

    cleared = cookies.clear_cookies(cookie_file)
    assert cleared["removed"] is True
    assert cookies.load_cookies_status(cookie_file)["configured"] is False


def test_gpu_virtual_filtering_and_normalization() -> None:
    assert gpu.is_virtual_adapter("MuMuPlayer Virtual Display Adapter") is True
    assert gpu.is_virtual_adapter("Microsoft Basic Display Adapter") is True
    assert gpu.is_virtual_adapter("NVIDIA GeForce GTX 1050") is False
    assert gpu.normalize_gpu_name("AMD Radeon(TM) Vega 8 Graphics") == "AMD Radeon Vega 8 Graphics"
    assert gpu.classify_gpu_vendor("NVIDIA GeForce GTX 1050") == "nvidia"
    assert gpu.classify_gpu_vendor("AMD Radeon(TM) Vega 8 Graphics") == "amd"
    assert gpu.classify_gpu_vendor("Intel(R) UHD Graphics 630") == "intel"


def test_gpu_detect_without_ffmpeg_preserves_hardware_info(tmp_path: Path) -> None:
    fake_gpus = [
        {"name": "NVIDIA GeForce GTX 1050", "vendor": "nvidia", "driver_version": "582.78", "source": "nvidia-smi"},
        {"name": "AMD Radeon Vega 8 Graphics", "vendor": "amd", "driver_version": "31.0", "source": "wmi"},
    ]
    with mock.patch.object(gpu, "detect_hardware_gpus", return_value=fake_gpus):
        res = gpu.detect_gpu(tmp_path / "empty_bin")
    assert res["hardware_detected"] is True
    assert res["ffmpeg_installed"] is False
    assert res["available"] is False
    assert res["encoder"] == "libx264"
    assert res["gpu_name"] == "NVIDIA GeForce GTX 1050"
    assert len(res["hardware_gpus"]) == 2


def test_gpu_encode_args_fallback() -> None:
    nv = gpu.get_video_encode_args("h264_nvenc", quality="high", use_gpu=True)
    assert "h264_nvenc" in nv
    cpu = gpu.get_video_encode_args("h264_nvenc", quality="balanced", use_gpu=False)
    assert "libx264" in cpu
