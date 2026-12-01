"""YouTube JSON3 word-level timestamp parser with silence clamping & SRT fallback."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List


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

    return cleaned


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
    return words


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
