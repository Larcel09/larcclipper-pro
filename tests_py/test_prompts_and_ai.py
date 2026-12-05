"""Unit tests for Task 2: locked highlight prompt parity, SRT/JSON3 parsing & AI JSON salvage."""

from __future__ import annotations

from pathlib import Path
from unittest import mock

import pytest

from larcclipper_core import highlight_finder, json3_parser, prompts, srt_parser


def _extract_ts_template_literal(ts_source: str, const_name: str) -> str:
    marker = f"export const {const_name} = `"
    start = ts_source.index(marker) + len(marker)
    end = ts_source.index("`;", start)
    return (
        ts_source[start:end]
        .replace("\\`", "`")
        .replace("\\${", "${")
        .replace("\r\n", "\n")
    )


def test_prompts_parity_between_python_core_and_frontend() -> None:
    """Locked highlight prompt constants MUST stay byte-for-byte identical between Python and TypeScript."""
    ts_path = Path(__file__).resolve().parents[1] / "src" / "lib" / "prompts.ts"
    ts_source = ts_path.read_text(encoding="utf-8")
    assert prompts.DEFAULT_HIGHLIGHT_PROMPT == _extract_ts_template_literal(
        ts_source, "DEFAULT_HIGHLIGHT_PROMPT"
    )
    assert prompts.USER_DIRECTION_BLOCK == _extract_ts_template_literal(
        ts_source, "USER_DIRECTION_BLOCK"
    )
    assert prompts.USER_DIRECTION_REMINDER == _extract_ts_template_literal(
        ts_source, "USER_DIRECTION_REMINDER"
    )
    for token in ("{num_clips}", "{output_language}", "{user_direction}", "{video_context}", "{transcript}"):
        assert token in prompts.DEFAULT_HIGHLIGHT_PROMPT


def test_build_highlight_prompt_uses_str_replace_and_reanchors_direction() -> None:
    rendered = prompts.build_highlight_prompt(
        transcript="[00:00:01,000 --> 00:00:05,000] Halo {braces} test",
        num_clips=4,
        output_language="id",
        video_context="Podcast Ep 42",
        user_direction="Clip pertama wajib menit 2:00 - 2:50",
        duration_preset="short",
    )
    assert "EXACTLY 4 segments." in rendered
    assert "Indonesian" in rendered
    assert "30-60 seconds" in rendered
    assert "{braces}" in rendered  # str.replace must never choke on transcript braces
    assert "USER DIRECTION (HIGHEST PRIORITY)" in rendered
    assert "FINAL CHECK ON THE USER'S DIRECTION (DO NOT SKIP)" in rendered
    assert "Clip pertama wajib menit 2:00 - 2:50" in rendered


def test_srt_and_vtt_parsing_and_slicing() -> None:
    srt = (
        "1\n00:00:01,000 --> 00:00:04,500\n<b>Halo</b> dunia!\n\n"
        "2\n00:00:05,000 --> 00:00:09,000\nIni bagian kedua.\n"
    )
    segs = srt_parser.parse_srt_text(srt)
    assert len(segs) == 2
    assert segs[0]["text"] == "Halo dunia!"
    assert segs[0]["start"] == pytest.approx(1.0)

    formatted = srt_parser.format_transcript_for_ai(segs)
    assert "[00:00:01,000 --> 00:00:04,500] Halo dunia!" in formatted

    sliced = srt_parser.slice_segments(segs, 4.0, 8.0, shift_to_zero=True)
    assert len(sliced) == 2
    assert sliced[0]["start"] == pytest.approx(0.0)
    assert sliced[0]["end"] == pytest.approx(0.5)
    assert sliced[1]["start"] == pytest.approx(1.0)


def test_json3_word_parsing_and_silence_clamping() -> None:
    payload = {
        "events": [
            {
                "tStartMs": 1000,
                "dDurationMs": 5000,
                "segs": [
                    {"utf8": "Ini", "tOffsetMs": 0},
                    {"utf8": " tes", "tOffsetMs": 300},
                    {"utf8": " panjang", "tOffsetMs": 600},
                ],
            }
        ]
    }
    words = json3_parser.parse_json3_data(payload, max_word_duration=0.7)
    assert [w["word"] for w in words] == ["Ini", "tes", "panjang"]
    assert words[0]["start"] == pytest.approx(1.0)
    assert words[0]["end"] == pytest.approx(1.3)
    # Last word is clamped to max_word_duration instead of hanging 4.4s over silence
    assert words[-1]["end"] - words[-1]["start"] <= 0.71


def test_extract_json_array_handles_fences_and_salvage() -> None:
    fenced = '```json\n[{"start_time":"00:01:00,000","end_time":"00:02:10,000","title":"Test","description":"Desc","virality_score":9,"hook_text":"Hook"}]\n```'
    parsed = highlight_finder.extract_json_array(fenced)
    assert len(parsed) == 1
    assert parsed[0]["virality_score"] == 9

    truncated = (
        'Here are the clips:\n'
        '{"start_time":"00:05:00,000","end_time":"00:06:30,000","title":"Clip A","description":"D","virality_score":8,"hook_text":"H"}\n'
        '{"start_time":"00:10:00,000","end_time":"00:11:20,000","title":"Clip B","description":"D","virality_score":7,"hook_text":"H2"},\n'
        '{"broken": "truncated'
    )
    salvaged = highlight_finder.extract_json_array(truncated)
    assert len(salvaged) == 2
    assert salvaged[0]["title"] == "Clip A"
    assert salvaged[1]["title"] == "Clip B"


def test_find_highlights_preserves_order_with_user_direction_and_sorts_without() -> None:
    fake_json = (
        '[{"start_time":"00:02:00,000","end_time":"00:02:50,000","title":"First Directed","description":"D","virality_score":6,"hook_text":"A"},'
        '{"start_time":"00:10:00,000","end_time":"00:11:30,000","title":"Higher Score","description":"D","virality_score":10,"hook_text":"B"}]'
    )
    fake_resp = mock.MagicMock()
    fake_resp.choices = [mock.MagicMock(message=mock.MagicMock(content=fake_json))]
    fake_client = mock.MagicMock()
    fake_client.chat.completions.create.return_value = fake_resp

    with mock.patch.object(highlight_finder, "_make_client", return_value=fake_client):
        directed = highlight_finder.find_highlights(
            transcript="[00:02:00,000 --> 00:02:50,000] test",
            base_url="https://api.openai.com/v1",
            api_key="sk-test",
            model="gpt-4o-mini",
            user_direction="Clip pertama wajib 2:00 - 2:50",
        )
        assert directed["highlights"][0]["title"] == "First Directed"

        undirected = highlight_finder.find_highlights(
            transcript="[00:02:00,000 --> 00:02:50,000] test",
            base_url="https://api.openai.com/v1",
            api_key="sk-test",
            model="gpt-4o-mini",
            user_direction="",
        )
        assert undirected["highlights"][0]["title"] == "Higher Score"
