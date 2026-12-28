"""Hook intro Text-to-Speech synthesis engine (Edge Neural TTS & ElevenLabs)."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import threading
import uuid
from pathlib import Path
from typing import Any, Callable, Coroutine, Dict, List, Optional, Tuple, TypeVar
from urllib.parse import quote

import edge_tts
import requests

from . import constants

T = TypeVar("T")

SUPPORTED_TTS_PROVIDERS: Tuple[str, ...] = ("edge", "elevenlabs")
ELEVENLABS_BASE_URL = "https://api.elevenlabs.io/v1"
DEFAULT_EDGE_VOICE = "id-ID-GadisNeural"
DEFAULT_ELEVENLABS_VOICE = "21m00Tcm4TlvDq8ikWAM"
DEFAULT_ELEVENLABS_MODEL = "eleven_multilingual_v2"
MIN_VALID_AUDIO_BYTES = 256

EDGE_CURATED_VOICES: Tuple[Dict[str, str], ...] = (
    {
        "id": "id-ID-GadisNeural",
        "name": "Gadis (Indonesian Female)",
        "locale": "id-ID",
        "gender": "female",
        "provider": "edge",
    },
    {
        "id": "id-ID-ArdiNeural",
        "name": "Ardi (Indonesian Male)",
        "locale": "id-ID",
        "gender": "male",
        "provider": "edge",
    },
    {
        "id": "en-US-AndrewNeural",
        "name": "Andrew (English US Male)",
        "locale": "en-US",
        "gender": "male",
        "provider": "edge",
    },
    {
        "id": "en-US-AriaNeural",
        "name": "Aria (English US Female)",
        "locale": "en-US",
        "gender": "female",
        "provider": "edge",
    },
    {
        "id": "en-US-GuyNeural",
        "name": "Guy (English US Male)",
        "locale": "en-US",
        "gender": "male",
        "provider": "edge",
    },
    {
        "id": "en-GB-SoniaNeural",
        "name": "Sonia (English UK Female)",
        "locale": "en-GB",
        "gender": "female",
        "provider": "edge",
    },
)


def _normalize_provider(provider: str) -> str:
    clean = str(provider or "").strip().lower()
    if clean not in SUPPORTED_TTS_PROVIDERS:
        raise ValueError(
            f"Unsupported TTS provider: {provider!r}. Supported providers: 'edge', 'elevenlabs'."
        )
    return clean


MAX_TTS_TEXT_CHARS = 600


def _clean_tts_text(text: str) -> str:
    cleaned = re.sub(r"\s+", " ", str(text or "").strip())
    if not cleaned:
        raise ValueError("Hook TTS text cannot be empty.")
    return cleaned[:MAX_TTS_TEXT_CHARS].strip()


def _clamp_rate_pct(rate_pct: Optional[int | float]) -> int:
    if rate_pct is None:
        return 105
    return max(75, min(135, int(round(float(rate_pct)))))


def format_edge_rate(rate_pct: int | float) -> str:
    """Convert percentage rate (75..135) into Edge TTS relative delta string."""
    delta = _clamp_rate_pct(rate_pct) - 100
    return f"{delta:+d}%"


def format_elevenlabs_speed(rate_pct: int | float) -> float:
    """Convert percentage rate (75..135) into ElevenLabs voice_settings.speed (0.7..1.2)."""
    return round(max(0.7, min(1.2, _clamp_rate_pct(rate_pct) / 100.0)), 2)


def _redact_secret(message: str, secret: Optional[str]) -> str:
    text = str(message or "")
    key = str(secret or "").strip()
    if key and len(key) >= 4:
        text = text.replace(key, "[REDACTED]")
        encoded = quote(key, safe="")
        if encoded != key:
            text = text.replace(encoded, "[REDACTED]")
    return text


def _require_elevenlabs_key(api_key: Optional[str]) -> str:
    key = str(api_key or "").strip()
    if not key:
        raise ValueError(
            "ElevenLabs API key is required. Save your key in Settings -> AI."
        )
    return key


def _resolve_voice(provider: str, voice: Optional[str]) -> str:
    clean = str(voice or "").strip()
    if clean:
        return clean
    return DEFAULT_EDGE_VOICE if provider == "edge" else DEFAULT_ELEVENLABS_VOICE


def _run_async(coro_factory: Callable[[], Coroutine[Any, Any, T]]) -> T:
    """Execute an async coroutine safely whether or not an event loop is already running."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro_factory())

    result_box: Dict[str, Any] = {}
    error_box: Dict[str, BaseException] = {}

    def _worker() -> None:
        try:
            result_box["value"] = asyncio.run(coro_factory())
        except BaseException as exc:  # noqa: BLE001
            error_box["error"] = exc

    thread = threading.Thread(target=_worker, daemon=True)
    thread.start()
    thread.join()
    if "error" in error_box:
        raise error_box["error"]
    return result_box.get("value")  # type: ignore[return-value]


def _format_elevenlabs_http_error(status_code: int, body: str, api_key: str) -> str:
    if status_code in (401, 403):
        return (
            f"ElevenLabs authentication failed (HTTP {status_code}). "
            "Please verify your ElevenLabs API key in Settings."
        )
    if status_code == 429:
        return (
            "ElevenLabs quota or rate limit exceeded (HTTP 429). "
            "Please try again later or check your ElevenLabs usage limits."
        )
    safe_body = _redact_secret((body or "").strip(), api_key)[:240]
    if safe_body:
        return f"ElevenLabs TTS request failed (HTTP {status_code}): {safe_body}"
    return f"ElevenLabs TTS request failed (HTTP {status_code})."


def list_tts_voices(
    provider: str, *, elevenlabs_api_key: Optional[str] = None
) -> List[Dict[str, str]]:
    """Return normalized voice metadata for the selected TTS provider."""
    clean_provider = _normalize_provider(provider)
    if clean_provider == "edge":
        return [dict(v) for v in EDGE_CURATED_VOICES]

    api_key = _require_elevenlabs_key(elevenlabs_api_key)
    url = f"{ELEVENLABS_BASE_URL}/voices"
    try:
        resp = requests.get(
            url,
            headers={"Accept": "application/json", "xi-api-key": api_key},
            timeout=25.0,
        )
    except requests.RequestException as exc:
        safe_err = _redact_secret(str(exc), api_key)
        raise RuntimeError(f"Failed to reach ElevenLabs API: {safe_err}") from exc

    if resp.status_code >= 400:
        raise RuntimeError(
            _format_elevenlabs_http_error(
                resp.status_code, getattr(resp, "text", ""), api_key
            )
        )

    try:
        payload = resp.json()
    except ValueError as exc:
        raise RuntimeError("ElevenLabs returned an invalid JSON voice list.") from exc

    raw_voices = payload.get("voices") if isinstance(payload, dict) else []
    voices: List[Dict[str, str]] = []
    for item in raw_voices or []:
        if not isinstance(item, dict):
            continue
        voice_id = str(item.get("voice_id") or item.get("id") or "").strip()
        if not voice_id:
            continue
        labels = item.get("labels") if isinstance(item.get("labels"), dict) else {}
        locale = str(
            labels.get("language")
            or labels.get("accent")
            or item.get("locale")
            or "multilingual"
        ).strip()
        gender = str(labels.get("gender") or item.get("gender") or "").strip()
        voices.append(
            {
                "id": voice_id,
                "name": str(item.get("name") or voice_id).strip(),
                "locale": locale,
                "gender": gender,
                "provider": "elevenlabs",
            }
        )
    return voices


def synthesize_hook_tts(
    text: str,
    output_path: str | Path,
    *,
    provider: str = "edge",
    voice: str = DEFAULT_EDGE_VOICE,
    rate_pct: int = 105,
    elevenlabs_api_key: Optional[str] = None,
    elevenlabs_model: str = DEFAULT_ELEVENLABS_MODEL,
) -> Path:
    """Synthesize hook intro voiceover audio to ``output_path`` atomically."""
    clean_provider = _normalize_provider(provider)
    clean_text = _clean_tts_text(text)
    clamped_rate = _clamp_rate_pct(rate_pct)
    resolved_voice = _resolve_voice(clean_provider, voice)
    api_key = (
        _require_elevenlabs_key(elevenlabs_api_key)
        if clean_provider == "elevenlabs"
        else ""
    )

    out_path = Path(output_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = out_path.parent / f".{out_path.name}.tmp.{os.getpid()}.{uuid.uuid4().hex}"

    try:
        if clean_provider == "edge":
            rate_str = format_edge_rate(clamped_rate)
            try:
                _run_async(
                    lambda: edge_tts.Communicate(
                        clean_text, voice=resolved_voice, rate=rate_str
                    ).save(str(tmp_path))
                )
            except Exception as exc:
                raise RuntimeError(f"Edge Neural TTS synthesis failed: {exc}") from exc
        else:
            model_id = str(elevenlabs_model or "").strip() or DEFAULT_ELEVENLABS_MODEL
            speed = format_elevenlabs_speed(clamped_rate)
            url = f"{ELEVENLABS_BASE_URL}/text-to-speech/{quote(resolved_voice, safe='')}"
            try:
                resp = requests.post(
                    url,
                    headers={
                        "Accept": "audio/mpeg",
                        "Content-Type": "application/json",
                        "xi-api-key": api_key,
                    },
                    json={
                        "text": clean_text,
                        "model_id": model_id,
                        "voice_settings": {
                            "stability": 0.5,
                            "similarity_boost": 0.75,
                            "speed": speed,
                        },
                    },
                    timeout=45.0,
                )
            except requests.RequestException as exc:
                safe_err = _redact_secret(str(exc), api_key)
                raise RuntimeError(f"ElevenLabs TTS network error: {safe_err}") from exc

            if resp.status_code >= 400:
                raise RuntimeError(
                    _format_elevenlabs_http_error(
                        resp.status_code, getattr(resp, "text", ""), api_key
                    )
                )

            tmp_path.write_bytes(bytes(resp.content or b""))

        size = tmp_path.stat().st_size if tmp_path.is_file() else 0
        if size <= MIN_VALID_AUDIO_BYTES:
            raise RuntimeError(
                f"TTS generated an empty or invalid audio file ({size} bytes)."
            )

        os.replace(tmp_path, out_path)
        return out_path
    finally:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass


def preview_hook_tts(
    text: str,
    *,
    provider: str = "edge",
    voice: str = DEFAULT_EDGE_VOICE,
    rate_pct: int = 105,
    elevenlabs_api_key: Optional[str] = None,
) -> Dict[str, Any]:
    """Generate or reuse a cached MP3 preview for the given hook text and voice settings."""
    clean_provider = _normalize_provider(provider)
    clean_text = _clean_tts_text(text)
    clamped_rate = _clamp_rate_pct(rate_pct)
    resolved_voice = _resolve_voice(clean_provider, voice)
    if clean_provider == "elevenlabs":
        _require_elevenlabs_key(elevenlabs_api_key)

    payload_key = json.dumps(
        [clean_provider, resolved_voice, clamped_rate, clean_text],
        ensure_ascii=False,
    ).encode("utf-8")
    digest = hashlib.sha256(payload_key).hexdigest()

    temp_dir = constants.get_app_data_dir() / "temp"
    temp_dir.mkdir(parents=True, exist_ok=True)
    cache_path = temp_dir / f"tts_preview_{digest[:16]}.mp3"

    if cache_path.is_file() and cache_path.stat().st_size > MIN_VALID_AUDIO_BYTES:
        return {
            "audio_path": str(cache_path),
            "cached": True,
            "provider": clean_provider,
            "voice": resolved_voice,
        }

    synthesized = synthesize_hook_tts(
        clean_text,
        cache_path,
        provider=clean_provider,
        voice=resolved_voice,
        rate_pct=clamped_rate,
        elevenlabs_api_key=elevenlabs_api_key,
    )
    return {
        "audio_path": str(synthesized),
        "cached": False,
        "provider": clean_provider,
        "voice": resolved_voice,
    }
