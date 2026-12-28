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

    loaded = sidecar.dispatch_command(
        "load_session",
        {"session_dir": str(sdir), "sessions_dir": str(tmp_path / "sessions")},
    )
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


def test_save_session_highlights_atomic_preserves_metadata_and_enforces_root(
    tmp_path: Path,
) -> None:
    """Review Focus #7: atomic highlight update preserves metadata and rejects outside sessions_root."""
    sessions_root = tmp_path / "sessions"
    sdir = session.create_session_dir("vid_trim", "Trim Persistence", sessions_root=sessions_root)
    srt_path = sdir / "subtitles.srt"
    json3_path = sdir / "subtitles.json3"
    proxy_path = sdir / "proxy.mp4"
    thumb_path = sdir / "thumbs" / "t01.jpg"
    thumb_path.parent.mkdir(parents=True, exist_ok=True)
    srt_path.write_text("1\n00:00:01,000 --> 00:00:03,000\nHello\n", encoding="utf-8")
    json3_path.write_text('{"events": []}', encoding="utf-8")
    proxy_path.write_bytes(b"proxy")
    thumb_path.write_bytes(b"jpg")

    session.save_session_data(
        sdir,
        {
            "video_id": "vid_trim",
            "source_url": "https://www.youtube.com/watch?v=vid_trim",
            "title": "Trim Persistence",
            "srt_path": str(srt_path),
            "json3_path": str(json3_path),
            "proxy_path": str(proxy_path),
            "thumbs": [str(thumb_path)],
            "highlights": [
                {
                    "id": "hl_1",
                    "title": "Original Title",
                    "description": "Original desc",
                    "hook_text": "Hook 1",
                    "virality_score": 9,
                    "start_seconds": 10.0,
                    "end_seconds": 45.0,
                    "start_time": "00:00:10,000",
                    "end_time": "00:00:45,000",
                    "selected": True,
                }
            ],
        },
    )

    updated_highlights = [
        {
            "id": "hl_1",
            "title": "Trimmed Title",
            "description": "Edited desc",
            "hook_text": "Hook 1",
            "virality_score": 9,
            "start_seconds": 5.0,
            "end_seconds": 50.0,
            "ai_start_seconds": 10.0,
            "ai_end_seconds": 45.0,
            "start_time": "00:00:05,000",
            "end_time": "00:00:50,000",
            "selected": False,
        }
    ]

    result = session.save_session_highlights(
        sdir, updated_highlights, sessions_root=sessions_root
    )
    assert result["video_id"] == "vid_trim"
    assert result["srt_path"] == str(srt_path)
    assert result["json3_path"] == str(json3_path)
    assert result["proxy_path"] == str(proxy_path)
    assert result["thumbs"] == [str(thumb_path)]
    assert result["highlights"] == updated_highlights

    reloaded = session.load_session_data(sdir)
    assert reloaded is not None
    assert reloaded["video_id"] == "vid_trim"
    assert reloaded["srt_path"] == str(srt_path)
    assert reloaded["json3_path"] == str(json3_path)
    assert reloaded["proxy_path"] == str(proxy_path)
    assert reloaded["thumbs"] == [str(thumb_path)]
    assert reloaded["highlights"][0]["start_seconds"] == pytest.approx(5.0)
    assert reloaded["highlights"][0]["end_seconds"] == pytest.approx(50.0)
    assert reloaded["highlights"][0]["title"] == "Trimmed Title"
    assert reloaded["highlights"][0]["selected"] is False
    # No leftover temporary atomic-write files
    assert not any(".tmp" in p.name for p in sdir.iterdir())

    # Sidecar dispatch round-trip
    sidecar_res = sidecar.dispatch_command(
        "save_session_highlights",
        {
            "session_dir": str(sdir),
            "sessions_dir": str(sessions_root),
            "highlights": [
                {**updated_highlights[0], "start_seconds": 7.5, "end_seconds": 52.5}
            ],
        },
    )
    assert sidecar_res["saved"] is True
    assert sidecar_res["highlight_count"] == 1
    reloaded2 = session.load_session_data(sdir)
    assert reloaded2 is not None
    assert reloaded2["highlights"][0]["start_seconds"] == pytest.approx(7.5)
    assert reloaded2["proxy_path"] == str(proxy_path)

    # Security check: paths outside sessions_root must be rejected without modification
    outside = tmp_path / "outside_escape"
    outside.mkdir(parents=True, exist_ok=True)
    outside_json = outside / "session_data.json"
    outside_json.write_text('{"video_id": "secret", "highlights": []}', encoding="utf-8")

    with pytest.raises((PermissionError, ValueError)):
        session.save_session_highlights(
            outside, updated_highlights, sessions_root=sessions_root
        )
    assert json.loads(outside_json.read_text(encoding="utf-8"))["highlights"] == []

    # sessions_root itself must also be rejected
    with pytest.raises((PermissionError, ValueError)):
        session.save_session_highlights(
            sessions_root, updated_highlights, sessions_root=sessions_root
        )


def test_sidecar_list_fonts_exposes_bundled_fonts_lazily() -> None:
    res = sidecar.dispatch_command("list_fonts")
    assert "fonts" in res
    assert isinstance(res["fonts"], list)
    assert len(res["fonts"]) >= 1
    assert all("family" in f and "path" in f for f in res["fonts"])

    repo_root = Path(__file__).resolve().parents[1]
    probe_code = (
        "import sys; "
        "import larcclipper_core.sidecar as s; "
        "res = s.dispatch_command('list_fonts'); "
        "assert isinstance(res.get('fonts'), list); "
        "assert 'cv2' not in sys.modules; "
        "assert 'mediapipe' not in sys.modules; "
        "assert 'openai' not in sys.modules"
    )
    proc = subprocess.run(
        [sys.executable, "-c", probe_code],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert proc.returncode == 0, f"Lazy list_fonts failed:\n{proc.stderr}\n{proc.stdout}"


def test_download_proxy_preserves_trims_saved_while_proxy_is_downloading(tmp_path: Path) -> None:
    from larcclipper_core import proxy_downloader

    sessions_root = tmp_path / "sessions"
    sdir = session.create_session_dir("vid_race", "Proxy Race", sessions_root=sessions_root)
    session.save_session_data(
        sdir,
        {
            "video_id": "vid_race",
            "source_url": "https://www.youtube.com/watch?v=vid_race",
            "title": "Proxy Race",
            "highlights": [{"id": "hl_1", "title": "Original", "start_seconds": 10.0, "end_seconds": 40.0}],
        },
    )

    def fake_download_proxy(_url, session_dir, **_kwargs):
        # Simulate user trimming a highlight while proxy download is in flight
        session.save_session_highlights(
            session_dir,
            [{"id": "hl_1", "title": "Trimmed Mid-Proxy", "start_seconds": 6.0, "end_seconds": 44.0}],
            sessions_root=sessions_root,
        )
        return {"proxy_path": str(Path(session_dir) / "proxy.mp4"), "thumbs": ["t1.jpg"], "cached": False}

    with mock.patch.object(proxy_downloader, "download_proxy_video", side_effect=fake_download_proxy):
        sidecar.dispatch_command(
            "download_proxy",
            {"session_dir": str(sdir), "sessions_dir": str(sdir.parent)},
        )

    reloaded = session.load_session_data(sdir)
    assert reloaded is not None
    assert reloaded["proxy_path"] == str(sdir / "proxy.mp4")
    assert reloaded["thumbs"] == ["t1.jpg"]
    assert reloaded["highlights"][0]["title"] == "Trimmed Mid-Proxy"
    assert reloaded["highlights"][0]["start_seconds"] == pytest.approx(6.0)


def test_self_check_verifies_bundled_fonts_count_and_fails_when_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from larcclipper_core import fonts

    ok_res = sidecar.dispatch_command("self_check", {})
    assert ok_res["ok"] is True
    assert ok_res["bundled_fonts_count"] >= 5
    assert "bundled_fonts" not in ok_res["errors"]

    monkeypatch.setattr(fonts, "list_bundled_fonts", lambda: [])
    fail_res = sidecar.dispatch_command("self_check", {})
    assert fail_res["ok"] is False
    assert fail_res["bundled_fonts_count"] == 0
    assert "bundled_fonts" in fail_res["errors"]
