"""YouTube JSON3 word-level timestamp parser with silence clamping & SRT fallback."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List


_NON_SPEECH_CUE_WORDS = (
    r"musik|music|applause|tepuk\s*tangan|laughter|tertawa|cheering|sorak(?:\s*sorai)?|"
    r"silence|hening|singing|bernyanyi|nyanyi|humming|clapping|gasp|sigh|groan|"
    r"cough|snicker|chuckle|bell|noise|suara|audio|sound|sfx|bgm|intro|outro|"
    r"background\s*music|musik\s*latar|instrumental|foreign|inaudible|unintelligible|"
    r"crosstalk|cheering\s*and\s*applause|music\s*playing|upbeat\s*music"
)
_BRACKETED_CUE_RE = re.compile(
    rf"^(?:\[|\()\s*(?:{_NON_SPEECH_CUE_WORDS})(?:\s*[^\w\s]*\s*(?:{_NON_SPEECH_CUE_WORDS}))*\s*(?:\]|\))$",
    re.IGNORECASE,
)
_NOTE_ONLY_RE = re.compile(r"^[\s♪♫♬♩♭♯]+$")
_NOTE_STRIP_RE = re.compile(r"[♪♫♬♩♭♯]+")


def _is_non_speech_phrase(text: str) -> bool:
    cleaned = _NOTE_STRIP_RE.sub("", text).strip()
    if not cleaned:
        return True
    cleaned_trimmed = re.sub(r"([\]\)]+)\s*[.,!?;:]*$", r"\1", cleaned)
    return bool(_BRACKETED_CUE_RE.match(cleaned_trimmed))


def clean_non_speech_words(words: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Strip standalone non-speech audio cues ([Musik], [Music], [Applause], [Tepuk tangan], [Laughter], ♪)."""
    if not words:
        return []

    out: List[Dict[str, Any]] = []
    n = len(words)
    i = 0
    while i < n:
        item = words[i]
        raw = str(item.get("word") or "").strip()
        if not raw or _NOTE_ONLY_RE.match(raw):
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
                    if _is_non_speech_phrase(" ".join(parts)):
                        i = j + 1
                        matched_span = True
                    break
            if matched_span:
                continue

        if _is_non_speech_phrase(raw):
            i += 1
            continue

        stripped = _NOTE_STRIP_RE.sub("", raw).strip()
        if not stripped or _is_non_speech_phrase(stripped):
            i += 1
            continue

        out.append(
            {
                "word": stripped,
                "start": float(item["start"]),
                "end": float(item["end"]),
            }
        )
        i += 1

    return out


def parse_json3_data(
    payload: Dict[str, Any],
    *,
    max_word_duration: float = 0.85,
) -> List[Dict[str, Any]]:
    """Extract word-level ``[{word, start, end}]`` timings from YouTube json3 JSON."""
    events = payload.get("events") or []
    raw_words: List[Dict[str, Any]] = []

    for ev in events:
        if not isinstance(ev, dict):
            continue
        t_start_ms = ev.get("tStartMs")
        if t_start_ms is None:
            continue
        segs = ev.get("segs")
        if not isinstance(segs, list) or not segs:
            continue

        ev_start = float(t_start_ms) / 1000.0
        ev_dur = float(ev.get("dDurationMs") or 0) / 1000.0
        ev_end = ev_start + ev_dur if ev_dur > 0 else ev_start + 1.5

        seg_entries: List[tuple[float, str]] = []
        for seg in segs:
            if not isinstance(seg, dict):
                continue
            txt = str(seg.get("utf8") or "").replace("\n", " ")
            txt = re.sub(r"\s+", " ", txt).strip()
            if not txt:
                continue
            offset = float(seg.get("tOffsetMs") or 0) / 1000.0
            seg_entries.append((ev_start + offset, txt))

        for i, (w_start, chunk_text) in enumerate(seg_entries):
            next_start = seg_entries[i + 1][0] if i + 1 < len(seg_entries) else ev_end
            chunk_end = max(w_start + 0.08, min(next_start, ev_end))
            tokens = [tok for tok in chunk_text.split(" ") if tok]
            if not tokens:
                continue
            step = (chunk_end - w_start) / len(tokens)
            for j, tok in enumerate(tokens):
                ts = w_start + j * step
                te = min(ts + step, ts + max_word_duration)
                raw_words.append(
                    {
                        "word": tok,
                        "start": round(ts, 3),
                        "end": round(max(ts + 0.06, te), 3),
                    }
                )

    raw_words.sort(key=lambda w: (w["start"], w["end"]))

    # Clamp overlaps and excessive trailing silence holds
    cleaned: List[Dict[str, Any]] = []
    for idx, item in enumerate(raw_words):
        s = item["start"]
        e = min(item["end"], s + max_word_duration)
        if idx + 1 < len(raw_words):
            next_s = raw_words[idx + 1]["start"]
            if next_s > s and e > next_s:
                e = next_s
        if e <= s:
            e = s + 0.08
        cleaned.append({"word": item["word"], "start": round(s, 3), "end": round(e, 3)})

    return clean_non_speech_words(cleaned)


def parse_json3_file(path: str | Path, *, max_word_duration: float = 0.85) -> List[Dict[str, Any]]:
    """Load and parse a YouTube .json3 file from disk."""
    data = json.loads(Path(path).read_text(encoding="utf-8", errors="replace"))
    return parse_json3_data(data, max_word_duration=max_word_duration)


def words_from_srt_segments(
    segments: List[Dict[str, Any]],
    *,
    max_word_duration: float = 0.85,
) -> List[Dict[str, Any]]:
    """Fallback word-level timing generator when only SRT segments are available."""
    words: List[Dict[str, Any]] = []
    for seg in segments:
        tokens = [t for t in str(seg.get("text") or "").split() if t]
        if not tokens:
            continue
        start = float(seg["start"])
        end = max(start + 0.15, float(seg["end"]))
        total_weight = sum(max(1, len(t)) for t in tokens)
        cursor = start
        for tok in tokens:
            share = (end - start) * (max(1, len(tok)) / total_weight)
            w_end = min(cursor + share, cursor + max_word_duration)
            words.append(
                {
                    "word": tok,
                    "start": round(cursor, 3),
                    "end": round(max(cursor + 0.06, w_end), 3),
                }
            )
            cursor += share
    return clean_non_speech_words(words)


def slice_words(
    words: List[Dict[str, Any]],
    start_sec: float,
    end_sec: float,
    shift_to_zero: bool = True,
) -> List[Dict[str, Any]]:
    """Slice word timings to [start_sec, end_sec] and shift relative to clip start."""
    out: List[Dict[str, Any]] = []
    for w in words:
        s = float(w["start"])
        e = float(w["end"])
        if e <= start_sec or s >= end_sec:
            continue
        cs = max(s, start_sec)
        ce = min(e, end_sec)
        if shift_to_zero:
            cs -= start_sec
            ce -= start_sec
        if ce - cs < 0.03:
            ce = cs + 0.06
        out.append({"word": w["word"], "start": round(cs, 3), "end": round(ce, 3)})
    return out
