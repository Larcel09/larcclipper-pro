"""TDD tests for Task 4: Hook TTS Engine (Edge Neural TTS & ElevenLabs)."""

from __future__ import annotations

import asyncio
from pathlib import Path
from unittest import mock

import pytest
import requests

from larcclipper_core import sidecar, tts_generator


def test_edge_voice_list_contains_indonesian_and_english_presets() -> None:
    voices = tts_generator.list_tts_voices("edge")
    ids = {v["id"] for v in voices}
    assert {
        "id-ID-GadisNeural",
        "id-ID-ArdiNeural",
        "en-US-AndrewNeural",
        "en-US-AriaNeural",
        "en-US-GuyNeural",
        "en-GB-SoniaNeural",
    } <= ids
    for v in voices:
        assert v["provider"] == "edge"
        assert v["name"].strip()
        assert v["locale"].strip()
        assert v["gender"].strip()


def test_synthesize_rejects_unsupported_provider_and_empty_text(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="Unsupported TTS provider"):
        tts_generator.synthesize_hook_tts("Hello", tmp_path / "a.mp3", provider="gemini")
    with pytest.raises(ValueError, match="Unsupported TTS provider"):
        tts_generator.synthesize_hook_tts("Hello", tmp_path / "a.mp3", provider="openai")
    with pytest.raises(ValueError, match="empty"):
        tts_generator.synthesize_hook_tts("   \n\t  ", tmp_path / "a.mp3", provider="edge")
    with pytest.raises(ValueError, match="Unsupported TTS provider"):
        tts_generator.list_tts_voices("piper")


def test_synthesize_edge_formats_rate_and_writes_mp3(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    recorded: list[dict[str, str]] = []

    class FakeCommunicate:
        def __init__(self, text: str, voice: str = "", *, rate: str = "+0%") -> None:
            recorded.append({"text": text, "voice": voice, "rate": rate})

        async def save(self, audio_fname: str) -> None:
            Path(audio_fname).write_bytes(b"ID3" + b"\x00" * 512)

    monkeypatch.setattr(tts_generator.edge_tts, "Communicate", FakeCommunicate)

    out_path = tmp_path / "nested" / "hook_tts.mp3"
    res = tts_generator.synthesize_hook_tts(
        "  Wait   until the end!  ",
        out_path,
        provider="edge",
        voice="id-ID-GadisNeural",
        rate_pct=115,
    )
    assert res == out_path
    assert out_path.is_file()
    assert out_path.stat().st_size > 256
    assert recorded == [
        {"text": "Wait until the end!", "voice": "id-ID-GadisNeural", "rate": "+15%"}
    ]

    # Verify clamping and negative/zero deltas + execution inside an already-running loop
    async def run_inside_loop() -> None:
        tts_generator.synthesize_hook_tts(
            "Slow test", tmp_path / "slow.mp3", provider="edge", rate_pct=50
        )
        tts_generator.synthesize_hook_tts(
            "Normal test", tmp_path / "norm.mp3", provider="edge", rate_pct=100
        )
        tts_generator.synthesize_hook_tts(
            "Fast test", tmp_path / "fast.mp3", provider="edge", rate_pct=200
        )

    asyncio.run(run_inside_loop())
    assert [r["rate"] for r in recorded[1:]] == ["-25%", "+0%", "+35%"]

    # Reject empty/corrupt tiny output without leaving an invalid file at target path
    class TinyCommunicate:
        def __init__(self, text: str, voice: str = "", *, rate: str = "+0%") -> None:
            pass

        async def save(self, audio_fname: str) -> None:
            Path(audio_fname).write_bytes(b"tiny")

    monkeypatch.setattr(tts_generator.edge_tts, "Communicate", TinyCommunicate)
    bad_out = tmp_path / "corrupt.mp3"
    with pytest.raises(RuntimeError, match="empty|invalid"):
        tts_generator.synthesize_hook_tts("Bad audio", bad_out, provider="edge")
    assert not bad_out.exists()


def test_synthesize_elevenlabs_calls_official_endpoint_and_errors_without_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert tts_generator.ELEVENLABS_BASE_URL == "https://api.elevenlabs.io/v1"

    with pytest.raises(ValueError, match="ElevenLabs API key is required"):
        tts_generator.synthesize_hook_tts(
            "Hello world",
            tmp_path / "el.mp3",
            provider="elevenlabs",
            voice="voice_abc",
            elevenlabs_api_key="",
        )

    secret_key = "xi_super_secret_key_9988"
    captured: dict = {}

    def fake_post(url: str, *, headers=None, json=None, timeout=None):
        captured["url"] = url
        captured["headers"] = headers
        captured["json"] = json
        captured["timeout"] = timeout
        resp = mock.MagicMock()
        resp.status_code = 200
        resp.content = b"ID3" + b"\xaa" * 1024
        resp.text = ""
        return resp

    monkeypatch.setattr(tts_generator.requests, "post", fake_post)

    out_path = tmp_path / "el_ok.mp3"
    res = tts_generator.synthesize_hook_tts(
        "Breaking update!",
        out_path,
        provider="elevenlabs",
        voice="voice_abc",
        rate_pct=130,
        elevenlabs_api_key=secret_key,
        elevenlabs_model="eleven_multilingual_v2",
    )
    assert res == out_path
    assert out_path.is_file() and out_path.stat().st_size > 256
    assert captured["url"] == "https://api.elevenlabs.io/v1/text-to-speech/voice_abc"
    assert captured["headers"]["xi-api-key"] == secret_key
    assert captured["headers"]["Accept"] == "audio/mpeg"
    assert captured["json"]["text"] == "Breaking update!"
    assert captured["json"]["model_id"] == "eleven_multilingual_v2"
    # rate_pct 130 -> 1.30 clamped to ElevenLabs max speed 1.2
    assert captured["json"]["voice_settings"]["speed"] == 1.2
    assert captured["timeout"] == 45.0

    # HTTP 401 and 429 must raise actionable RuntimeError without leaking the API key
    for status in (401, 429):
        err_resp = mock.MagicMock()
        err_resp.status_code = status
        err_resp.content = b""
        err_resp.text = f"Unauthorized token {secret_key}"
        monkeypatch.setattr(tts_generator.requests, "post", lambda *a, **kw: err_resp)
        with pytest.raises(RuntimeError) as exc_info:
            tts_generator.synthesize_hook_tts(
                "Fail test",
                tmp_path / f"err_{status}.mp3",
                provider="elevenlabs",
                voice="voice_abc",
                elevenlabs_api_key=secret_key,
            )
        assert secret_key not in str(exc_info.value)

    # Network failure containing key in exception text must also redact secret
    def fail_post(*args, **kwargs):
        raise requests.ConnectionError(f"dial failed for key={secret_key}")

    monkeypatch.setattr(tts_generator.requests, "post", fail_post)
    with pytest.raises(RuntimeError) as net_exc:
        tts_generator.synthesize_hook_tts(
            "Net fail",
            tmp_path / "net.mp3",
            provider="elevenlabs",
            voice="voice_abc",
            elevenlabs_api_key=secret_key,
        )
    assert secret_key not in str(net_exc.value)


def test_elevenlabs_http_500_redacts_api_key_straddling_slice_boundary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    secret_key = "sk_straddle_secret_9876543210"
    err_resp = mock.MagicMock()
    err_resp.status_code = 500
    err_resp.content = b""
    err_resp.text = ("A" * 232) + secret_key + " trailing error details"
    monkeypatch.setattr(tts_generator.requests, "post", lambda *a, **kw: err_resp)

    with pytest.raises(RuntimeError) as exc_info:
        tts_generator.synthesize_hook_tts(
            "Boundary redaction test",
            tmp_path / "err_500.mp3",
            provider="elevenlabs",
            voice="voice_abc",
            elevenlabs_api_key=secret_key,
        )

    msg = str(exc_info.value)
    assert "HTTP 500" in msg
    assert secret_key not in msg
    for prefix_len in range(4, len(secret_key) + 1):
        assert secret_key[:prefix_len] not in msg


def test_list_tts_voices_elevenlabs_and_error_sanitization(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with pytest.raises(ValueError, match="ElevenLabs API key is required"):
        tts_generator.list_tts_voices("elevenlabs", elevenlabs_api_key="  ")

    secret_key = "xi_list_secret_4455"
    captured: dict = {}

    def fake_get(url: str, *, headers=None, timeout=None):
        captured["url"] = url
        captured["headers"] = headers
        resp = mock.MagicMock()
        resp.status_code = 200
        resp.json.return_value = {
            "voices": [
                {
                    "voice_id": "v_rachel",
                    "name": "Rachel",
                    "labels": {"language": "en", "gender": "female"},
                },
                {
                    "voice_id": "v_adam",
                    "name": "Adam",
                    "labels": {"accent": "american", "gender": "male"},
                },
            ]
        }
        return resp

    monkeypatch.setattr(tts_generator.requests, "get", fake_get)
    voices = tts_generator.list_tts_voices("elevenlabs", elevenlabs_api_key=secret_key)
    assert captured["url"] == "https://api.elevenlabs.io/v1/voices"
    assert captured["headers"]["xi-api-key"] == secret_key
    assert voices == [
        {
            "id": "v_rachel",
            "name": "Rachel",
            "locale": "en",
            "gender": "female",
            "provider": "elevenlabs",
        },
        {
            "id": "v_adam",
            "name": "Adam",
            "locale": "american",
            "gender": "male",
            "provider": "elevenlabs",
        },
    ]

    err_resp = mock.MagicMock()
    err_resp.status_code = 401
    err_resp.text = f"Invalid {secret_key}"
    monkeypatch.setattr(tts_generator.requests, "get", lambda *a, **kw: err_resp)
    with pytest.raises(RuntimeError) as exc_info:
        tts_generator.list_tts_voices("elevenlabs", elevenlabs_api_key=secret_key)
    assert secret_key not in str(exc_info.value)


def test_preview_hook_tts_caches_by_content_hash(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LARCCLIPPER_DATA_DIR", str(tmp_path / "appdata"))

    synth_calls: list[dict] = []

    def fake_synth(
        text: str,
        output_path: str | Path,
        *,
        provider: str = "edge",
        voice: str = "id-ID-GadisNeural",
        rate_pct: int = 105,
        elevenlabs_api_key: str | None = None,
        elevenlabs_model: str = "eleven_multilingual_v2",
    ) -> Path:
        synth_calls.append(
            {"text": text, "provider": provider, "voice": voice, "rate_pct": rate_pct}
        )
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"ID3" + b"\x11" * 512)
        return out

    monkeypatch.setattr(tts_generator, "synthesize_hook_tts", fake_synth)

    first = tts_generator.preview_hook_tts(
        "Watch this trick!", provider="edge", voice="id-ID-GadisNeural", rate_pct=105
    )
    assert first["cached"] is False
    assert first["provider"] == "edge"
    assert first["voice"] == "id-ID-GadisNeural"
    assert Path(first["audio_path"]).is_file()
    assert len(synth_calls) == 1

    # Same inputs hit cache without invoking synthesize_hook_tts again
    second = tts_generator.preview_hook_tts(
        "Watch this trick!", provider="edge", voice="id-ID-GadisNeural", rate_pct=105
    )
    assert second["cached"] is True
    assert second["audio_path"] == first["audio_path"]
    assert len(synth_calls) == 1

    # Changing rate_pct or voice produces a fresh cached file
    third = tts_generator.preview_hook_tts(
        "Watch this trick!", provider="edge", voice="id-ID-GadisNeural", rate_pct=120
    )
    assert third["cached"] is False
    assert third["audio_path"] != first["audio_path"]
    assert len(synth_calls) == 2

    fourth = tts_generator.preview_hook_tts(
        "Watch this trick!", provider="edge", voice="id-ID-ArdiNeural", rate_pct=120
    )
    assert fourth["cached"] is False
    assert fourth["audio_path"] != third["audio_path"]
    assert len(synth_calls) == 3


def test_sidecar_tts_commands_and_self_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LARCCLIPPER_DATA_DIR", str(tmp_path / "appdata"))

    voices_res = sidecar.dispatch_command("tts_list_voices", {"provider": "edge"})
    assert voices_res["provider"] == "edge"
    assert any(v["id"] == "id-ID-GadisNeural" for v in voices_res["voices"])

    class FakeCommunicate:
        def __init__(self, text: str, voice: str = "", *, rate: str = "+0%") -> None:
            pass

        async def save(self, audio_fname: str) -> None:
            Path(audio_fname).write_bytes(b"ID3" + b"\x00" * 512)

    monkeypatch.setattr(tts_generator.edge_tts, "Communicate", FakeCommunicate)
    prev_res = sidecar.dispatch_command(
        "tts_preview",
        {
            "text": "Halo semua!",
            "provider": "edge",
            "voice": "id-ID-ArdiNeural",
            "rate_pct": 110,
        },
    )
    assert prev_res["cached"] is False
    assert prev_res["provider"] == "edge"
    assert prev_res["voice"] == "id-ID-ArdiNeural"
    assert Path(prev_res["audio_path"]).is_file()

    # Empty voice with provider="elevenlabs" must resolve to ElevenLabs default, not Edge voice
    el_resp = mock.MagicMock()
    el_resp.status_code = 200
    el_resp.content = b"ID3" + b"\xbb" * 512
    el_resp.text = ""
    with mock.patch.object(tts_generator.requests, "post", return_value=el_resp) as m_post:
        el_prev = sidecar.dispatch_command(
            "tts_preview",
            {
                "text": "ElevenLabs fallback check",
                "provider": "elevenlabs",
                "voice": "",
                "elevenlabs_api_key": "el_test_key_99",
            },
        )
    assert el_prev["provider"] == "elevenlabs"
    assert el_prev["voice"] == tts_generator.DEFAULT_ELEVENLABS_VOICE
    assert m_post.call_args.args[0].endswith(f"/{tts_generator.DEFAULT_ELEVENLABS_VOICE}")

    chk = sidecar.dispatch_command("self_check", {})
    assert chk["modules"]["edge_tts"] is True
    assert chk["ok"] is True

    spec_text = (
        Path(__file__).resolve().parent.parent / "packaging" / "sidecar.spec"
    ).read_text(encoding="utf-8")
    assert "larcclipper_core.tts_generator" in spec_text
    assert "edge_tts" in spec_text
    assert "aiohttp" in spec_text
