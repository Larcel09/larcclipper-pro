"""Optional offline speech-to-text via managed whisper.cpp (whisper-cli + ggml-base.bin).

Runs strictly on-demand when the user installs the optional Whisper CLI & model in
Settings -> Dependencies. Extracts 16kHz mono PCM WAV via managed FFmpeg, executes
``whisper-cli`` with ``cwd=whisper_dir`` so Windows resolves sibling DLLs, parses
``-ojf`` token timestamps into clean word timings, and writes SRT + JSON3 files for
full compatibility with AI highlight analysis, session reload, and ASS captions.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from .helpers import (
    format_srt_timestamp,
    parse_timestamp_to_seconds,
    resolve_managed_binary,
    resolve_whisper_cli,
    resolve_whisper_model,
    run_hidden,
)
from .json3_parser import clean_non_speech_words, words_from_srt_segments
from .srt_parser import parse_srt_file

LogFn = Callable[[str], None]
ProgressFn = Callable[[float, str], None]

_WHISPER_SPECIAL_TOKEN_RE = re.compile(r"^\s*(?:\[_[A-Z0-9_]+\]|<\|[^|]+\|>)\s*$")
_WHISPER_SPECIAL_INLINE_RE = re.compile(r"\[_[A-Z0-9_]+\]|<\|[^|]+\|>")

_WHISPER_NON_SPEECH_TERMS = (
    r"blank[\s_]*audio|no[\s_]*speech|silence|music|musik|applause|"
    r"tepuk\s*tangan|laughter|laughing|tertawa|cheering|singing|"
    r"inaudible|unintelligible|noise|sound|audio|sigh|sighing|"
    r"cough|coughing|gasp|groan|bell|beep|static|crosstalk|"
    r"background\s*music|upbeat\s*music|music\s*playing|foreign|"
    r"speaking\s+foreign\s+language"
)
_WHISPER_NON_SPEECH_RE = re.compile(
    rf"^\s*(?:\[|\()\s*(?:{_WHISPER_NON_SPEECH_TERMS})"
    rf"(?:[\s\-/,&+:]+(?:{_WHISPER_NON_SPEECH_TERMS}))*\s*(?:\]|\))\s*[.,!?;:]*\s*$",
    re.IGNORECASE,
)
_WHISPER_NON_SPEECH_INLINE_RE = re.compile(
    rf"(?:\[|\()\s*(?:{_WHISPER_NON_SPEECH_TERMS})"
    rf"(?:[\s\-/,&+:]+(?:{_WHISPER_NON_SPEECH_TERMS}))*\s*(?:\]|\))",
    re.IGNORECASE,
)
_NOTE_ONLY_RE = re.compile(r"^[\s♪♫♬♩♭♯]+$")
_NOTE_STRIP_RE = re.compile(r"[♪♫♬♩♭♯]+")
_TRAILING_PUNCT = {",", ".", "!", "?", ";", ":"}


def _extract_span_seconds(
    obj: Dict[str, Any],
    fallback_start: float = 0.0,
    fallback_end: float = 0.0,
) -> Tuple[float, float]:
    """Extract (start_sec, end_sec) from whisper.cpp offsets (ms) or timestamps (HH:MM:SS,mmm)."""
    offsets = obj.get("offsets")
    if isinstance(offsets, dict) and "from" in offsets and "to" in offsets:
        try:
            s = max(0.0, float(offsets["from"]) / 1000.0)
            e = max(s, float(offsets["to"]) / 1000.0)
            return s, e
        except (TypeError, ValueError):
            pass

    timestamps = obj.get("timestamps")
    if isinstance(timestamps, dict) and "from" in timestamps and "to" in timestamps:
        s = parse_timestamp_to_seconds(timestamps["from"])
        e = max(s, parse_timestamp_to_seconds(timestamps["to"]))
        return s, e

    if "start" in obj and "end" in obj:
        try:
            s = max(0.0, float(obj["start"]))
            e = max(s, float(obj["end"]))
            return s, e
        except (TypeError, ValueError):
            pass

    return max(0.0, fallback_start), max(fallback_start, fallback_end)


def _clean_segment_text(raw: str) -> str:
    """Strip Whisper control tokens, bracketed non-speech markers, and musical notes."""
    text = _WHISPER_SPECIAL_INLINE_RE.sub(" ", raw or "")
    text = _WHISPER_NON_SPEECH_INLINE_RE.sub(" ", text)
    text = _NOTE_STRIP_RE.sub(" ", text)
    return re.sub(r"\s+", " ", text).strip()


def _filter_whisper_words(words: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Strip Whisper special/non-speech tokens (including multi-word bracketed cues)."""
    if not words:
        return []

    filtered: List[Dict[str, Any]] = []
    n = len(words)
    i = 0
    while i < n:
        item = words[i]
        raw = str(item.get("word") or "").strip()
        if not raw or _WHISPER_SPECIAL_TOKEN_RE.match(raw) or _NOTE_ONLY_RE.match(raw):
            i += 1
            continue

        opener = raw[0] if raw[0] in "[(" else ""
        closer = "]" if opener == "[" else ")" if opener == "(" else ""
        if opener and closer not in raw:
            matched_span = False
            parts = [raw]
            for j in range(i + 1, min(n, i + 6)):
                nxt = str(words[j].get("word") or "").strip()
                parts.append(nxt)
                if closer in nxt:
                    if _WHISPER_NON_SPEECH_RE.match(" ".join(parts)):
                        i = j + 1
                        matched_span = True
                    break
            if matched_span:
                continue

        if _WHISPER_NON_SPEECH_RE.match(raw):
            i += 1
            continue

        cleaned = _WHISPER_SPECIAL_INLINE_RE.sub("", raw)
        cleaned = _NOTE_STRIP_RE.sub("", cleaned).strip()
        if not cleaned or _WHISPER_NON_SPEECH_RE.match(cleaned):
            i += 1
            continue

        filtered.append(
            {
                "word": cleaned,
                "start": float(item["start"]),
                "end": float(item["end"]),
            }
        )
        i += 1

    return clean_non_speech_words(filtered)


def _merge_segment_tokens(
    tokens: List[Any],
    seg_start: float,
    seg_end: float,
) -> List[Dict[str, Any]]:
    """Merge BPE sub-word tokens from whisper.cpp ``-ojf`` into whole timed words."""
    merged: List[Dict[str, Any]] = []
    current: Optional[Dict[str, Any]] = None

    for tok in tokens:
        if not isinstance(tok, dict):
            continue
        raw_text = str(tok.get("text") or "")
        if not raw_text or _WHISPER_SPECIAL_TOKEN_RE.match(raw_text):
            continue

        cleaned_raw = _WHISPER_SPECIAL_INLINE_RE.sub("", raw_text)
        stripped = cleaned_raw.strip()
        if not stripped or _NOTE_ONLY_RE.match(stripped) or _WHISPER_NON_SPEECH_RE.match(stripped):
            continue

        tok_start, tok_end = _extract_span_seconds(tok, seg_start, seg_start)
        norm_raw = cleaned_raw.replace("\r", " ").replace("\n", " ").replace("\t", " ")
        starts_new_word = norm_raw[0].isspace()
        pieces = stripped.split()
        if not pieces:
            continue

        first = pieces[0]
        if (
            current is not None
            and (not starts_new_word or (len(pieces) == 1 and first in _TRAILING_PUNCT))
        ):
            current["word"] = f"{current['word']}{first}"
            current["end"] = max(current["end"], tok_end)
        else:
            if current is not None:
                merged.append(current)
            current = {"word": first, "start": tok_start, "end": tok_end}

        if len(pieces) > 1:
            span = max(0.06 * len(pieces), tok_end - tok_start)
            step = span / len(pieces)
            current["end"] = max(current["start"] + 0.06, tok_start + step)
            for idx, piece in enumerate(pieces[1:], start=1):
                merged.append(current)
                ps = tok_start + idx * step
                pe = tok_start + (idx + 1) * step
                current = {"word": piece, "start": ps, "end": pe}

    if current is not None:
        merged.append(current)

    return _filter_whisper_words(merged)


def parse_whisper_json(
    payload: Dict[str, Any],
    *,
    max_word_duration: float = 1.5,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Parse ``whisper-cli -ojf`` JSON payload into clean ``(segments, words)``.

    Strips Whisper special tokens (``[_BEG_]``, ``[_TT_*]``, ``[_EOT_]``) and
    non-speech cues (``[BLANK_AUDIO]``, ``[MUSIC]``, ``[APPLAUSE]``, etc.), merges
    BPE sub-word tokens into whole words, and clamps overlapping/zero-length timings.
    """
    transcription = payload.get("transcription") or []
    if not isinstance(transcription, list):
        return [], []

    segments: List[Dict[str, Any]] = []
    raw_words: List[Dict[str, Any]] = []

    for item in transcription:
        if not isinstance(item, dict):
            continue

        seg_start, seg_end = _extract_span_seconds(item, 0.0, 0.0)
        tokens = item.get("tokens")
        seg_words = (
            _merge_segment_tokens(tokens, seg_start, seg_end)
            if isinstance(tokens, list) and tokens
            else []
        )

        clean_text = _clean_segment_text(str(item.get("text") or ""))
        if not clean_text and seg_words:
            clean_text = " ".join(w["word"] for w in seg_words)
        if not clean_text:
            continue

        if seg_end <= seg_start:
            if seg_words and seg_words[-1]["end"] > seg_start:
                seg_end = seg_words[-1]["end"]
            else:
                seg_end = seg_start + 0.25

        seg_dict = {
            "index": len(segments) + 1,
            "start": round(seg_start, 3),
            "end": round(seg_end, 3),
            "start_time": format_srt_timestamp(seg_start),
            "end_time": format_srt_timestamp(seg_end),
            "text": clean_text,
        }
        segments.append(seg_dict)

        # Fallback to proportional word timings if token timestamps are absent or degenerate
        all_zero_dur = bool(seg_words) and all(
            abs(w["end"] - w["start"]) < 1e-4 and abs(w["start"] - seg_words[0]["start"]) < 1e-4
            for w in seg_words
        )
        if not seg_words or (len(seg_words) > 1 and all_zero_dur):
            seg_words = words_from_srt_segments([seg_dict])

        raw_words.extend(seg_words)

    raw_words.sort(key=lambda w: (w["start"], w["end"]))

    cleaned_words: List[Dict[str, Any]] = []
    for idx, item in enumerate(raw_words):
        s = max(0.0, float(item["start"]))
        e = min(float(item["end"]), s + max_word_duration)
        if idx + 1 < len(raw_words):
            next_s = float(raw_words[idx + 1]["start"])
            if next_s > s and e > next_s:
                e = next_s
        if e <= s:
            e = s + 0.08
        cleaned_words.append(
            {
                "word": item["word"],
                "start": round(s, 3),
                "end": round(e, 3),
            }
        )

    return segments, _filter_whisper_words(cleaned_words)


def write_srt_file(segments: List[Dict[str, Any]], dest: Path) -> Path:
    """Write cleaned subtitle segments to a standard UTF-8 SRT file."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    blocks: List[str] = []
    for idx, seg in enumerate(segments, start=1):
        start_ts = seg.get("start_time") or format_srt_timestamp(float(seg.get("start") or 0.0))
        end_ts = seg.get("end_time") or format_srt_timestamp(float(seg.get("end") or 0.0))
        text = str(seg.get("text") or "").strip()
        if not text:
            continue
        blocks.append(f"{idx}\n{start_ts} --> {end_ts}\n{text}")
    dest.write_text("\n\n".join(blocks) + ("\n" if blocks else ""), encoding="utf-8")
    return dest


def write_json3_file(words: List[Dict[str, Any]], dest: Path) -> Path:
    """Serialize clean word timings into YouTube JSON3 event format for fast session reload."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    events = [
        {
            "tStartMs": int(round(max(0.0, float(w["start"])) * 1000)),
            "dDurationMs": max(
                60, int(round(max(0.06, float(w["end"]) - float(w["start"])) * 1000))
            ),
            "segs": [{"utf8": str(w["word"]), "tOffsetMs": 0}],
        }
        for w in words
        if str(w.get("word") or "").strip()
    ]
    dest.write_text(
        json.dumps({"events": events}, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    return dest


def transcribe_media(
    media_path: str | Path,
    session_dir: str | Path,
    *,
    language: str = "auto",
    bin_dir: Optional[str | Path] = None,
    on_log: Optional[LogFn] = None,
    on_progress: Optional[ProgressFn] = None,
) -> Dict[str, Any]:
    """Extract 16kHz mono WAV via managed FFmpeg and transcribe offline via ``whisper-cli``."""
    src = Path(str(media_path)).resolve()
    if not src.is_file():
        raise FileNotFoundError(f"Media file not found for Whisper transcription: {src}")

    ffmpeg = resolve_managed_binary("ffmpeg", bin_dir)
    if ffmpeg is None:
        raise RuntimeError(
            "FFmpeg is required for offline Whisper transcription. "
            "Install FFmpeg in Settings -> Dependencies."
        )

    whisper_cli = resolve_whisper_cli(bin_dir)
    whisper_model = resolve_whisper_model(bin_dir)
    if whisper_cli is None or whisper_model is None:
        missing = []
        if whisper_cli is None:
            missing.append("Whisper CLI (whisper-cli)")
        if whisper_model is None:
            missing.append("Whisper Model (ggml-base.bin)")
        raise RuntimeError(
            f"Offline Whisper transcription requires {' and '.join(missing)}. "
            "Download them in Settings -> Dependencies."
        )

    sdir = Path(session_dir)
    subs_dir = sdir / "subtitles"
    subs_dir.mkdir(parents=True, exist_ok=True)
    wav_path = sdir / "whisper_audio.wav"
    out_prefix = subs_dir / "whisper"

    lang_raw = (language or "auto").strip().lower()
    if lang_raw in ("", "all", "auto"):
        whisper_lang = "auto"
    else:
        whisper_lang = lang_raw.split("-")[0].split("_")[0]

    try:
        if on_log:
            on_log(f"[whisper] Extracting 16kHz mono WAV audio from '{src.name}'...")
        if on_progress:
            on_progress(10.0, "Extracting 16kHz mono audio for Whisper...")

        ff_cmd = [
            str(ffmpeg),
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-i",
            str(src),
            "-vn",
            "-ar",
            "16000",
            "-ac",
            "1",
            "-c:a",
            "pcm_s16le",
            str(wav_path),
        ]
        ff_proc = run_hidden(ff_cmd, timeout=600.0)
        if ff_proc.returncode != 0 or not wav_path.is_file() or wav_path.stat().st_size == 0:
            err = (ff_proc.stderr or ff_proc.stdout or f"exit {ff_proc.returncode}").strip()
            raise RuntimeError(f"FFmpeg audio extraction for Whisper failed: {err[:300]}")

        whisper_dir = whisper_cli.parent
        whisper_env = os.environ.copy()
        existing_path = whisper_env.get("PATH", "")
        whisper_env["PATH"] = (
            f"{whisper_dir}{os.pathsep}{existing_path}" if existing_path else str(whisper_dir)
        )

        whisper_threads = str(min(max(2, os.cpu_count() or 4), 8))
        whisper_cmd = [
            str(whisper_cli),
            "-t",
            whisper_threads,
            "-m",
            str(whisper_model),
            "-f",
            str(wav_path),
            "-l",
            whisper_lang,
            "-ojf",
            "-osrt",
            "-of",
            str(out_prefix),
        ]
        if on_log:
            on_log(
                f"[whisper] Transcribing offline with {whisper_model.name} (language={whisper_lang})..."
            )
        if on_progress:
            on_progress(35.0, "Transcribing audio offline with Whisper...")

        wh_proc = run_hidden(
            whisper_cmd,
            cwd=whisper_dir,
            env=whisper_env,
            timeout=3600.0,
        )
        if wh_proc.returncode != 0:
            err = (wh_proc.stderr or wh_proc.stdout or f"exit {wh_proc.returncode}").strip()
            raise RuntimeError(f"whisper-cli failed (exit {wh_proc.returncode}): {err[:300]}")

        json_path = Path(f"{out_prefix}.json")
        raw_srt_path = Path(f"{out_prefix}.srt")
        segments: List[Dict[str, Any]] = []
        words: List[Dict[str, Any]] = []
        detected_lang = whisper_lang

        if json_path.is_file():
            payload = json.loads(json_path.read_text(encoding="utf-8", errors="replace"))
            segments, words = parse_whisper_json(payload)
            res_block = payload.get("result")
            if isinstance(res_block, dict) and str(res_block.get("language") or "").strip():
                detected_lang = str(res_block["language"]).strip().lower()

        if not segments and raw_srt_path.is_file():
            segments = parse_srt_file(raw_srt_path)
            words = words_from_srt_segments(segments)

        if not segments:
            raise RuntimeError(
                "Whisper completed but detected no audible speech segments in this media."
            )

        clean_srt_path = write_srt_file(segments, subs_dir / "transcript.srt")
        json3_path = write_json3_file(words, subs_dir / "whisper.json3")

        if on_progress:
            on_progress(
                100.0,
                f"Offline transcription ready ({len(segments)} lines, {len(words)} words)",
            )
        if on_log:
            on_log(
                f"[whisper] Transcription ready: {len(segments)} lines, "
                f"{len(words)} word-level timestamps (language={detected_lang})."
            )

        return {
            "srt_path": str(clean_srt_path),
            "json3_path": str(json3_path),
            "whisper_json_path": str(json_path) if json_path.is_file() else None,
            "segments": segments,
            "words": words,
            "language": detected_lang,
            "transcript_source": "whisper",
        }
    finally:
        try:
            if wav_path.exists():
                wav_path.unlink()
        except OSError:
            pass
