"""TDD tests for Task 3: Bundled Hook Intro SFX Library & Sidecar Resolver."""

from __future__ import annotations

import hashlib
import struct
import wave
from pathlib import Path

import pytest

from larcclipper_core import sfx
from larcclipper_core.sidecar import dispatch_command

EXPECTED_IDS = ("whoosh", "pop", "ding", "boom", "swoosh", "shutter", "sparkle")


def _read_pcm16_samples(wav_path: Path) -> tuple[int, int, list[int]]:
    with wave.open(str(wav_path), "rb") as wf:
        channels = wf.getnchannels()
        rate = wf.getframerate()
        sampwidth = wf.getsampwidth()
        assert sampwidth == 2, f"{wav_path.name} must be 16-bit PCM"
        raw = wf.readframes(wf.getnframes())
    samples = list(struct.unpack(f"<{len(raw) // 2}h", raw))
    return channels, rate, samples


def test_all_seven_bundled_sfx_exist_valid_stereo_48k_wavs() -> None:
    items = sfx.list_bundled_sfx()
    assert [i["id"] for i in items] == list(EXPECTED_IDS)
    repo_root = Path(__file__).resolve().parent.parent

    hashes: set[str] = set()
    rms_values: list[float] = []

    for item in items:
        p = Path(item["path"])
        assert p.is_file() and p.stat().st_size > 2000
        assert item["filename"] == f"{item['id']}.wav"
        assert isinstance(item["label"], str) and item["label"].strip()
        assert isinstance(item["duration_ms"], int) and 150 <= item["duration_ms"] <= 1000

        with wave.open(str(p), "rb") as wf:
            assert wf.getnchannels() == 2
            assert wf.getframerate() == 48000
            dur = wf.getnframes() / wf.getframerate()
            assert 0.15 <= dur <= 1.0

        _, _, samples = _read_pcm16_samples(p)
        assert samples, f"{p.name} has no samples"
        max_abs = max(abs(s) for s in samples)
        assert 1000 < max_abs < 32767, f"{p.name} max_abs={max_abs} out of safe non-clipping range"
        rms = (sum(s * s for s in samples) / len(samples)) ** 0.5
        assert rms > 100.0, f"{p.name} appears silent (rms={rms})"
        rms_values.append(rms)
        hashes.add(hashlib.sha256(p.read_bytes()).hexdigest())

        # Also verify matching public/sfx preview file exists and is identical valid WAV
        pub = repo_root / "public" / "sfx" / f"{item['id']}.wav"
        assert pub.is_file() and pub.stat().st_size > 2000
        assert pub.read_bytes() == p.read_bytes()

    assert len(hashes) == len(EXPECTED_IDS), "All 7 WAV files must be distinct"


def test_resolve_sfx_path_handles_none_presets_and_custom(tmp_path: Path) -> None:
    assert sfx.resolve_sfx_path("none") is None
    assert sfx.resolve_sfx_path("off") is None
    assert sfx.resolve_sfx_path("NONE") is None
    assert sfx.resolve_sfx_path("") is None
    assert sfx.resolve_sfx_path(None) is None

    for preset_id in EXPECTED_IDS:
        resolved = sfx.resolve_sfx_path(preset_id)
        assert resolved is not None and resolved.name == f"{preset_id}.wav" and resolved.is_file()

    assert sfx.resolve_sfx_path("WHOOSH").name == "whoosh.wav"

    custom = tmp_path / "my_hit.wav"
    custom.write_bytes(b"RIFF")
    assert sfx.resolve_sfx_path("custom", str(custom)) == custom
    assert sfx.resolve_sfx_path("custom", str(tmp_path / "missing.wav")) is None
    assert sfx.resolve_sfx_path("custom", None) is None
    # "none"/"off" ignores stale custom_path
    assert sfx.resolve_sfx_path("none", str(custom)) is None
    assert sfx.resolve_sfx_path("off", str(custom)) is None
    # Legacy fallback: when preset_id is None/empty but custom_path is a valid existing file
    assert sfx.resolve_sfx_path(None, str(custom)) == custom
    assert sfx.resolve_sfx_path("", str(custom)) == custom
    assert sfx.resolve_sfx_path("unknown_preset_xyz", str(custom)) is None


def test_bundled_sfx_dir_honors_pyinstaller_meipass(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    meipass = tmp_path / "frozen_bundle"
    sdir = meipass / "assets" / "sfx"
    sdir.mkdir(parents=True)
    (sdir / "whoosh.wav").write_bytes(b"RIFF" + b"\x00" * 64)
    monkeypatch.setattr(sfx.sys, "_MEIPASS", str(meipass), raising=False)
    assert sfx.get_bundled_sfx_dir() == sdir
    assert sfx.resolve_sfx_path("whoosh") == sdir / "whoosh.wav"


def test_sidecar_spec_includes_assets_sfx_and_module() -> None:
    spec_text = (
        Path(__file__).resolve().parent.parent / "packaging" / "sidecar.spec"
    ).read_text(encoding="utf-8")
    assert "assets/sfx" in spec_text or 'assets" / "sfx"' in spec_text
    assert "larcclipper_core.sfx" in spec_text


def test_sidecar_list_sfx_and_self_check_report_bundled_sfx(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    res = dispatch_command("list_sfx", {})
    assert len(res["sfx"]) == 7
    assert [entry["id"] for entry in res["sfx"]] == list(EXPECTED_IDS)

    chk = dispatch_command("self_check", {})
    assert chk["bundled_sfx_count"] >= 7
    assert len(chk["bundled_sfx"]) >= 7
    assert chk["ok"] is True

    monkeypatch.setattr(sfx, "list_bundled_sfx", lambda: [])
    fail_chk = dispatch_command("self_check", {})
    assert fail_chk["ok"] is False
    assert fail_chk["bundled_sfx_count"] == 0
    assert "bundled_sfx" in fail_chk["errors"]
