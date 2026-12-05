"""SRT and WebVTT subtitle parser & transcript formatter."""

from __future__ import annotations

import html
import re
from pathlib import Path
from typing import Any, Dict, List

from .helpers import format_srt_timestamp, parse_timestamp_to_seconds

_TIMECODE_RE = re.compile(
    r"(\d{1,2}:\d{2}:\d{2}[,.]\d{1,3}|\d{1,2}:\d{2}[,.]\d{1,3})\s*-->\s*"
    r"(\d{1,2}:\d{2}:\d{2}[,.]\d{1,3}|\d{1,2}:\d{2}[,.]\d{1,3})"
)
_TAG_RE = re.compile(r"<[^>]+>")


def _clean_caption_text(raw: str) -> str:
    text = html.unescape(raw)
    text = _TAG_RE.sub("", text)
    text = re.sub(r"\{\\[^}]+\}", "", text)
    lines = [re.sub(r"\s+", " ", ln).strip() for ln in text.splitlines()]
    joined = " ".join(ln for ln in lines if ln)
    return re.sub(r"\s+", " ", joined).strip()


def parse_srt_text(content: str) -> List[Dict[str, Any]]:
    """Parse SRT or WebVTT text into deduplicated timed segments."""
    if not content or not content.strip():
        return []

    normalized = content.replace("\r\n", "\n").replace("\r", "\n").lstrip("\ufeff")
    blocks = re.split(r"\n{2,}", normalized)
    segments: List[Dict[str, Any]] = []

    for block in blocks:
        lines = [ln.strip() for ln in block.split("\n") if ln.strip()]
        if not lines:
            continue
        if lines[0].upper().startswith("WEBVTT") or lines[0].upper().startswith("NOTE"):
            continue

        tc_idx = -1
        match = None
        for i, line in enumerate(lines[:3]):
            m = _TIMECODE_RE.search(line)
            if m:
                tc_idx = i
                match = m
                break
        if match is None:
            continue

        start = parse_timestamp_to_seconds(match.group(1))
        end = parse_timestamp_to_seconds(match.group(2))
        if end <= start:
            end = start + 0.25

        text = _clean_caption_text("\n".join(lines[tc_idx + 1 :]))
        if not text:
            continue

        # Collapse identical rolling VTT duplicate cues
        if segments and segments[-1]["text"] == text and abs(segments[-1]["end"] - start) < 0.35:
            merged_end = round(max(segments[-1]["end"], end), 3)
            segments[-1]["end"] = merged_end
            segments[-1]["end_time"] = format_srt_timestamp(merged_end)
            continue

        segments.append(
            {
                "index": len(segments) + 1,
                "start": round(start, 3),
                "end": round(end, 3),
                "start_time": format_srt_timestamp(start),
                "end_time": format_srt_timestamp(end),
                "text": text,
            }
        )

    return segments


def parse_srt_file(path: str | Path) -> List[Dict[str, Any]]:
    """Load and parse an SRT/VTT file from disk."""
    raw = Path(path).read_text(encoding="utf-8", errors="replace")
    return parse_srt_text(raw)


def format_transcript_for_ai(segments: List[Dict[str, Any]], max_chars: int = 160_000) -> str:
    """Format subtitle segments with exact HH:MM:SS,mmm markers for highlight detection."""
    lines: List[str] = []
    total = 0
    for seg in segments:
        line = f"[{seg['start_time']} --> {seg['end_time']}] {seg['text']}"
        if total + len(line) + 1 > max_chars:
            break
        lines.append(line)
        total += len(line) + 1
    return "\n".join(lines)


def slice_segments(
    segments: List[Dict[str, Any]],
    start_sec: float,
    end_sec: float,
    shift_to_zero: bool = True,
) -> List[Dict[str, Any]]:
    """Return subtitle segments overlapping [start_sec, end_sec], optionally shifted to 0."""
    out: List[Dict[str, Any]] = []
    for seg in segments:
        s = float(seg["start"])
        e = float(seg["end"])
        if e <= start_sec or s >= end_sec:
            continue
        cs = max(s, start_sec)
        ce = min(e, end_sec)
        if shift_to_zero:
            cs -= start_sec
            ce -= start_sec
        if ce - cs < 0.05:
            continue
        out.append(
            {
                "index": len(out) + 1,
                "start": round(cs, 3),
                "end": round(ce, 3),
                "start_time": format_srt_timestamp(cs),
                "end_time": format_srt_timestamp(ce),
                "text": seg["text"],
            }
        )
    return out
