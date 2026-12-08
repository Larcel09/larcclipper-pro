"""Tests for v0.4.0 fast session loading, lazy sidecar imports & non-speech word filtering."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from unittest import mock

import pytest

from larcclipper_core import json3_parser, session, sidecar


def test_clean_non_speech_words_strips_music_applause_laughter_and_notes() -> None:
    raw = [
        {"word": "[Musik]", "start": 0.0, "end": 0.4},
        {"word": "♪", "start": 0.4, "end": 0.6},
        {"word": "Halo", "start": 0.7, "end": 1.0},
        {"word": "[Music]", "start": 1.0, "end": 1.2},
        {"word": "semua", "start": 1.2, "end": 1.5},
        {"word": "[Tepuk", "start": 1.6, "end": 1.8},
        {"word": "tangan]", "start": 1.8, "end": 2.0},
        {"word": "[Applause]", "start": 2.1, "end": 2.3},
        {"word": "[Laughter]", "start": 2.3, "end": 2.5},
        {"word": "[Tertawa]", "start": 2.5, "end": 2.7},
        {"word": "(musik)", "start": 2.7, "end": 2.9},
        {"word": "selamat", "start": 3.0, "end": 3.4},
        {"word": "datang", "start": 3.4, "end": 3.8},
    ]

    cleaned = json3_parser.clean_non_speech_words(raw)
    assert [w["word"] for w in cleaned] == ["Halo", "semua", "selamat", "datang"]
    assert cleaned[0]["start"] == pytest.approx(0.7)
    assert cleaned[-1]["end"] == pytest.approx(3.8)


def test_load_session_returns_cleaned_word_timings_and_sidecar_uses_lazy_imports(
    tmp_path: Path,
) -> None:
    """load_session returns cleaned words without [Musik]/[Music], and importing sidecar skips cv2/mediapipe."""
    # 1. Verify lazy imports in an isolated fresh interpreter
    repo_root = Path(__file__).resolve().parents[1]
    probe_code = (
        "import sys; "
        "import larcclipper_core.sidecar as s; "
        "assert 'cv2' not in sys.modules, 'cv2 imported eagerly'; "
        "assert 'mediapipe' not in sys.modules, 'mediapipe imported eagerly'; "
        "assert 'openai' not in sys.modules, 'openai imported eagerly'; "
        "res = s.dispatch_command('ping'); "
        "assert res['status'] == 'ok'; "
        "assert 'cv2' not in sys.modules; "
        "assert 'mediapipe' not in sys.modules"
    )
    proc = subprocess.run(
        [sys.executable, "-c", probe_code],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert proc.returncode == 0, f"Lazy import check failed:\n{proc.stderr}\n{proc.stdout}"

    # 2. Verify load_session returns segments + cleaned words from JSON3
    sdir = session.create_session_dir("vid_words", "Word Sync Session", sessions_root=tmp_path / "sessions")
    srt_path = sdir / "subtitles.srt"
    srt_path.write_text(
        "1\n00:00:01,000 --> 00:00:03,000\n[Musik] Halo dunia\n",
        encoding="utf-8",
    )
    json3_path = sdir / "subtitles.json3"
    json3_path.write_text(
        json.dumps(
            {
                "events": [
                    {
                        "tStartMs": 500,
                        "dDurationMs": 400,
                        "segs": [{"utf8": "[Musik]", "tOffsetMs": 0}],
                    },
                    {
                        "tStartMs": 1000,
                        "dDurationMs": 1800,
                        "segs": [
                            {"utf8": "Halo", "tOffsetMs": 0},
                            {"utf8": " [Music]", "tOffsetMs": 400},
                            {"utf8": " dunia", "tOffsetMs": 800},
                            {"utf8": " ♪", "tOffsetMs": 1200},
                        ],
                    },
                ]
            }
        ),
        encoding="utf-8",
    )
    session.save_session_data(
        sdir,
        {
            "video_id": "vid_words",
            "source_url": "https://www.youtube.com/watch?v=vid_words",
            "title": "Word Sync Session",
            "srt_path": str(srt_path),
            "json3_path": str(json3_path),
            "highlights": [],
        },
    )

    loaded = sidecar.dispatch_command("load_session", {"session_dir": str(sdir)})
    assert "words" in loaded
    assert [w["word"] for w in loaded["words"]] == ["Halo", "dunia"]
    assert loaded["words"][0]["start"] == pytest.approx(1.0)
    assert len(loaded["segments"]) == 1


def test_analyze_video_returns_cleaned_words(tmp_path: Path) -> None:
    from larcclipper_core import highlight_finder, subtitle_downloader, subtitle_fetcher

    sessions_root = tmp_path / "sessions"
    fake_meta = {
        "video_id": "v_clean",
        "source_type": "url",
        "url": "https://www.youtube.com/watch?v=v_clean",
        "title": "Clean Words Video",
        "channel": "Chan",
        "duration": 90.0,
        "recommended_subtitle": "id",
    }
    fake_subs = {
        "srt_path": str(tmp_path / "sub.srt"),
        "json3_path": str(tmp_path / "sub.json3"),
        "segments": [
            {
                "index": 1,
                "start": 1.0,
                "end": 3.0,
                "start_time": "00:00:01,000",
                "end_time": "00:00:03,000",
                "text": "Tes satu",
            }
        ],
        "words": [
            {"word": "[Musik]", "start": 0.2, "end": 0.6},
            {"word": "Tes", "start": 1.0, "end": 1.4},
            {"word": "satu", "start": 1.4, "end": 1.9},
            {"word": "[Applause]", "start": 2.1, "end": 2.5},
        ],
    }
    fake_ai = {
        "model": "gpt-4o-mini",
        "highlights": [
            {
                "id": "hl_1",
                "title": "Clip 1",
                "start_seconds": 0.0,
                "end_seconds": 30.0,
                "start_time": "00:00:00,000",
                "end_time": "00:00:30,000",
                "description": "Desc",
                "virality_score": 8,
                "hook_text": "Hook",
            }
        ],
    }

    with mock.patch.object(subtitle_fetcher, "fetch_video_subtitles", return_value=fake_meta), \
         mock.patch.object(subtitle_downloader, "download_subtitles", return_value=fake_subs), \
         mock.patch.object(highlight_finder, "find_highlights", return_value=fake_ai):
        res = sidecar.dispatch_command(
            "analyze_video",
            {
                "url": "https://www.youtube.com/watch?v=v_clean",
                "sessions_dir": str(sessions_root),
                "model": "gpt-4o-mini",
            },
        )

    assert [w["word"] for w in res["words"]] == ["Tes", "satu"]
    assert res["words_count"] == 2
