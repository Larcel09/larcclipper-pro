"""TDD tests for Task 10: Optional on-demand whisper.cpp offline transcription."""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path
from unittest import mock

import pytest

from larcclipper_core import (
    constants,
    dependencies,
    helpers,
    json3_parser,
    session,
    sidecar,
    subtitle_downloader,
)


def _make_whisper_zip_bytes() -> bytes:
    """Build a synthetic whisper-bin-x64.zip containing whisper-cli + sibling DLLs + junk."""
    buf = io.BytesIO()
    cli_name = helpers.exe_name("whisper-cli")
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(f"Release/{cli_name}", b"MZ-fake-whisper-cli")
        zf.writestr("Release/whisper.dll", b"MZ-fake-whisper-dll")
        zf.writestr("Release/ggml.dll", b"MZ-fake-ggml-dll")
        zf.writestr("Release/ggml-base.dll", b"MZ-fake-ggml-base-dll")
        zf.writestr("Release/ggml-cpu.dll", b"MZ-fake-ggml-cpu-dll")
        zf.writestr("Release/README.md", b"# ignored readme")
        zf.writestr("../../traversal_safe.dll", b"MZ-safe-basename-only")
    return buf.getvalue()


class _FakeStreamResponse:
    def __init__(self, payload: bytes) -> None:
        self._payload = payload
        self.headers = {"content-length": str(len(payload))}

    def __enter__(self) -> "_FakeStreamResponse":
        return self

    def __exit__(self, *_args) -> None:
        return None

    def raise_for_status(self) -> None:
        return None

    def iter_content(self, chunk_size: int = 131_072):
        for i in range(0, len(self._payload), chunk_size):
            yield self._payload[i : i + chunk_size]


def test_whisper_constants_and_optional_urls() -> None:
    assert "whisper_cli" in constants.DEPENDENCY_URLS_WIN64
    assert "whisper_model" in constants.DEPENDENCY_URLS_WIN64
    assert "whisper-bin-x64.zip" in constants.DEPENDENCY_URLS_WIN64["whisper_cli"]
    assert "whisper.cpp" in constants.DEPENDENCY_URLS_WIN64["whisper_cli"]
    assert "ggml-base.bin" in constants.DEPENDENCY_URLS_WIN64["whisper_model"]
    assert "ytclip.org" not in constants.DEPENDENCY_URLS_WIN64["whisper_cli"].lower()
    assert "ytclip.org" not in constants.DEPENDENCY_URLS_WIN64["whisper_model"].lower()
    assert constants.MIN_WHISPER_MODEL_BYTES == 50_000_000


def test_whisper_dependency_extracts_cli_and_sibling_dlls_into_bin_whisper(
    tmp_path: Path,
) -> None:
    """Synthetic whisper-bin-x64.zip extracts whisper-cli + sibling DLLs into bin/whisper; all_core_ready stays independent."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    zip_bytes = _make_whisper_zip_bytes()
    cli_name = helpers.exe_name("whisper-cli")

    probe_cwds: list[Path | None] = []

    def fake_run_hidden(cmd, *, cwd=None, **kwargs):
        exe = Path(cmd[0])
        if exe.name.lower() == cli_name.lower():
            probe_cwds.append(Path(cwd) if cwd is not None else None)
            return mock.MagicMock(returncode=0, stdout="whisper.cpp version: 1.7.6\n", stderr="")
        return mock.MagicMock(returncode=1, stdout="", stderr="missing")

    with mock.patch.object(
        dependencies, "get_dependency_urls", return_value=dict(constants.DEPENDENCY_URLS_WIN64)
    ), mock.patch.object(
        dependencies.requests, "get", return_value=_FakeStreamResponse(zip_bytes)
    ), mock.patch.object(helpers, "run_hidden", side_effect=fake_run_hidden):
        res = dependencies.download_dependency("whisper_cli", bin_dir=bin_dir)

    whisper_dir = bin_dir / "whisper"
    assert (whisper_dir / cli_name).is_file()
    assert (whisper_dir / "whisper.dll").is_file()
    assert (whisper_dir / "ggml.dll").is_file()
    assert (whisper_dir / "ggml-base.dll").is_file()
    assert (whisper_dir / "ggml-cpu.dll").is_file()
    # Safe basename extraction: traversal file stays inside whisper_dir, README skipped
    assert (whisper_dir / "traversal_safe.dll").is_file()
    assert not (tmp_path / "traversal_safe.dll").exists()
    assert not (whisper_dir / "README.md").exists()

    assert helpers.resolve_whisper_cli(bin_dir) == whisper_dir / cli_name
    assert probe_cwds and probe_cwds[0] == whisper_dir
    assert res["id"] == "whisper_cli"
    assert res["status"]["installed"] is True
    assert res["dependencies"]["whisper_cli"]["installed"] is True
    assert res["dependencies"]["whisper_model"]["installed"] is False
    assert res["dependencies"]["whisper_ready"] is False
    # all_core_ready & all_ready must remain strictly independent of whisper
    assert res["dependencies"]["all_core_ready"] is False
    assert res["dependencies"]["all_ready"] is False

    # Conversely, when the 4 core deps are installed WITHOUT whisper, all_core_ready & all_ready are True
    core_bin = tmp_path / "core_only_bin"
    core_bin.mkdir()
    for tool in ("yt-dlp", "ffmpeg", "ffprobe", "deno"):
        (core_bin / helpers.exe_name(tool)).write_bytes(b"fake")
    (core_bin / constants.FACE_LANDMARKER_FILENAME).write_bytes(
        b"\x00" * (constants.MIN_FACE_LANDMARKER_BYTES + 128)
    )

    def ok_core_run(cmd, **_kwargs):
        name = Path(cmd[0]).name.lower()
        if "ffmpeg" in name or "ffprobe" in name:
            return mock.MagicMock(returncode=0, stdout="ffmpeg version 8.1.2\n", stderr="")
        if "deno" in name:
            return mock.MagicMock(returncode=0, stdout="deno 2.0.0\n", stderr="")
        return mock.MagicMock(returncode=0, stdout="2026.01.01\n", stderr="")

    with mock.patch.object(helpers, "run_hidden", side_effect=ok_core_run):
        core_probe = helpers.probe_all_dependencies(core_bin)

    assert core_probe["all_core_ready"] is True
    assert core_probe["all_ready"] is True
    assert core_probe["whisper_cli"]["installed"] is False
    assert core_probe["whisper_model"]["installed"] is False
    assert core_probe["whisper_ready"] is False

    # download_dependency("all") must strictly stay 4 core deps only
    called_ids: list[str] = []
    real_dl = dependencies.download_dependency

    def spy_dl(dep_id, bin_dir=None, on_progress=None, on_log=None):
        if dep_id == "all":
            return real_dl(dep_id, bin_dir=bin_dir, on_progress=on_progress, on_log=on_log)
        called_ids.append(dep_id)
        return {"id": dep_id, "status": {"installed": True}}

    with mock.patch.object(dependencies, "download_dependency", side_effect=spy_dl), mock.patch.object(
        dependencies, "probe_all_dependencies", return_value={"all_ready": True}
    ):
        real_dl("all", bin_dir=bin_dir)

    assert called_ids == ["yt-dlp", "ffmpeg", "deno", "face_landmarker"]


def test_whisper_model_download_validates_minimum_size(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bin_dir = tmp_path / "bin_model"
    bin_dir.mkdir()
    monkeypatch.setattr(constants, "MIN_WHISPER_MODEL_BYTES", 1024)
    monkeypatch.setattr(helpers, "MIN_WHISPER_MODEL_BYTES", 1024)
    monkeypatch.setattr(dependencies, "MIN_WHISPER_MODEL_BYTES", 1024)

    # Incomplete model (< MIN_WHISPER_MODEL_BYTES) must fail
    with mock.patch.object(
        dependencies.requests, "get", return_value=_FakeStreamResponse(b"tiny")
    ):
        with pytest.raises(RuntimeError, match=r"incomplete|ggml-base"):
            dependencies.download_dependency("whisper_model", bin_dir=bin_dir)
    assert helpers.resolve_whisper_model(bin_dir) is None
    assert helpers.probe_whisper_model(bin_dir)["installed"] is False

    # Complete model installs into bin/whisper/ggml-base.bin
    with mock.patch.object(
        dependencies.requests, "get", return_value=_FakeStreamResponse(b"\x01" * 2048)
    ):
        res = dependencies.download_dependency("whisper_model", bin_dir=bin_dir)

    expected = bin_dir / "whisper" / "ggml-base.bin"
    assert expected.is_file()
    assert helpers.resolve_whisper_model(bin_dir) == expected
    assert res["status"]["installed"] is True
    assert res["status"]["source"] == "managed"
    assert res["status"]["size_bytes"] == 2048


def test_parse_whisper_json_extracts_word_timings_and_segments() -> None:
    """Parse whisper.cpp -ojf JSON fixture -> clean merged words & SRT segments without special/non-speech tokens."""
    from larcclipper_core import transcriber

    payload = {
        "result": {"language": "en"},
        "transcription": [
            {
                "timestamps": {"from": "00:00:00,000", "to": "00:00:01,000"},
                "offsets": {"from": 0, "to": 1000},
                "text": " [BLANK_AUDIO]",
                "tokens": [
                    {"text": "[_BEG_]", "offsets": {"from": 0, "to": 0}},
                    {"text": " [", "offsets": {"from": 100, "to": 200}},
                    {"text": "BL", "offsets": {"from": 200, "to": 350}},
                    {"text": "ANK", "offsets": {"from": 350, "to": 500}},
                    {"text": "_", "offsets": {"from": 500, "to": 550}},
                    {"text": "AUD", "offsets": {"from": 550, "to": 700}},
                    {"text": "IO", "offsets": {"from": 700, "to": 800}},
                    {"text": "]", "offsets": {"from": 800, "to": 900}},
                    {"text": "[_TT_50]", "offsets": {"from": 1000, "to": 1000}},
                ],
            },
            {
                "timestamps": {"from": "00:00:01,200", "to": "00:00:04,100"},
                "offsets": {"from": 1200, "to": 4100},
                "text": " [_BEG_] Hello world, don't stop! [MUSIC]",
                "tokens": [
                    {"text": "[_BEG_]", "offsets": {"from": 1200, "to": 1200}},
                    {"text": " Hel", "offsets": {"from": 1250, "to": 1450}},
                    {"text": "lo", "offsets": {"from": 1450, "to": 1650}},
                    {"text": " world", "offsets": {"from": 1700, "to": 2100}},
                    {"text": ",", "offsets": {"from": 2100, "to": 2150}},
                    {"text": " don", "offsets": {"from": 2200, "to": 2500}},
                    {"text": "'t", "offsets": {"from": 2500, "to": 2700}},
                    {"text": " stop", "offsets": {"from": 2750, "to": 3200}},
                    {"text": "!", "offsets": {"from": 3200, "to": 3280}},
                    {"text": " [MUSIC]", "offsets": {"from": 3300, "to": 3900}},
                    {"text": "[_TT_205]", "offsets": {"from": 4100, "to": 4100}},
                ],
            },
            {
                "timestamps": {"from": "00:00:04,500", "to": "00:00:06,200"},
                "offsets": {"from": 4500, "to": 6200},
                "text": " [APPLAUSE] ♪ Indonesia hebat",
                "tokens": [
                    {"text": " [APPLAUSE]", "offsets": {"from": 4500, "to": 4800}},
                    {"text": " ♪", "offsets": {"from": 4800, "to": 4900}},
                    {"text": " Ind", "offsets": {"from": 4950, "to": 5150}},
                    {"text": "ones", "offsets": {"from": 5150, "to": 5400}},
                    {"text": "ia", "offsets": {"from": 5400, "to": 5550}},
                    {"text": " heb", "offsets": {"from": 5600, "to": 5900}},
                    {"text": "at", "offsets": {"from": 5900, "to": 6150}},
                    {"text": "[_EOT_]", "offsets": {"from": 6200, "to": 6200}},
                ],
            },
        ],
    }

    segments, words = transcriber.parse_whisper_json(payload)

    # Pure [BLANK_AUDIO] segment is stripped; only 2 speech segments remain
    assert len(segments) == 2
    assert segments[0]["index"] == 1
    assert segments[0]["start"] == pytest.approx(1.2)
    assert segments[0]["end"] == pytest.approx(4.1)
    assert segments[0]["start_time"] == "00:00:01,200"
    assert segments[0]["end_time"] == "00:00:04,100"
    assert segments[0]["text"] == "Hello world, don't stop!"

    assert segments[1]["index"] == 2
    assert segments[1]["text"] == "Indonesia hebat"

    # BPE subwords merged cleanly and all Whisper special / non-speech tokens removed
    assert [w["word"] for w in words] == [
        "Hello",
        "world,",
        "don't",
        "stop!",
        "Indonesia",
        "hebat",
    ]
    assert words[0]["start"] == pytest.approx(1.25)
    assert words[0]["end"] == pytest.approx(1.65)
    assert words[2]["start"] == pytest.approx(2.2)
    assert words[2]["end"] == pytest.approx(2.7)
    assert words[4]["start"] == pytest.approx(4.95)
    assert words[4]["end"] == pytest.approx(5.55)
    for idx in range(len(words) - 1):
        assert words[idx]["end"] <= words[idx + 1]["start"] + 1e-6


def test_transcribe_media_extracts_16khz_wav_runs_whisper_with_cwd_and_cleans_wav(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from larcclipper_core import transcriber

    monkeypatch.setattr(constants, "MIN_WHISPER_MODEL_BYTES", 64)
    monkeypatch.setattr(helpers, "MIN_WHISPER_MODEL_BYTES", 64)

    bin_dir = tmp_path / "bin"
    whisper_dir = bin_dir / "whisper"
    whisper_dir.mkdir(parents=True)
    (bin_dir / helpers.exe_name("ffmpeg")).write_bytes(b"fake-ffmpeg")
    (whisper_dir / helpers.exe_name("whisper-cli")).write_bytes(b"fake-whisper")
    (whisper_dir / "ggml-base.bin").write_bytes(b"\x01" * 128)

    media = tmp_path / "podcast.mp4"
    media.write_bytes(b"fake-mp4")
    sdir = tmp_path / "sess_whisper"

    captured_calls: list[tuple[list[str], Path | None]] = []

    def fake_run_hidden(cmd, *, cwd=None, **kwargs):
        captured_calls.append((list(cmd), Path(cwd) if cwd is not None else None))
        exe_low = Path(cmd[0]).name.lower()
        if "ffmpeg" in exe_low:
            wav_out = Path(cmd[-1])
            wav_out.parent.mkdir(parents=True, exist_ok=True)
            wav_out.write_bytes(b"RIFF-fake-wav")
            return mock.MagicMock(returncode=0, stdout="", stderr="")
        if "whisper-cli" in exe_low:
            of_prefix = Path(cmd[cmd.index("-of") + 1])
            json_out = Path(f"{of_prefix}.json")
            srt_out = Path(f"{of_prefix}.srt")
            json_out.write_text(
                json.dumps(
                    {
                        "result": {"language": "id"},
                        "transcription": [
                            {
                                "offsets": {"from": 500, "to": 2400},
                                "text": " Halo semua",
                                "tokens": [
                                    {"text": "[_BEG_]", "offsets": {"from": 500, "to": 500}},
                                    {"text": " Ha", "offsets": {"from": 550, "to": 800}},
                                    {"text": "lo", "offsets": {"from": 800, "to": 1100}},
                                    {"text": " semua", "offsets": {"from": 1200, "to": 2100}},
                                ],
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            srt_out.write_text(
                "1\n00:00:00,500 --> 00:00:02,400\nHalo semua\n",
                encoding="utf-8",
            )
            return mock.MagicMock(returncode=0, stdout="", stderr="")
        return mock.MagicMock(returncode=1, stdout="", stderr="unexpected")

    with mock.patch.object(transcriber, "run_hidden", side_effect=fake_run_hidden):
        res = transcriber.transcribe_media(media, sdir, language="auto", bin_dir=bin_dir)

    assert len(captured_calls) == 2
    ff_cmd, _ = captured_calls[0]
    assert "-ar" in ff_cmd and ff_cmd[ff_cmd.index("-ar") + 1] == "16000"
    assert "-ac" in ff_cmd and ff_cmd[ff_cmd.index("-ac") + 1] == "1"

    wh_cmd, wh_cwd = captured_calls[1]
    assert wh_cwd == whisper_dir
    assert "-ojf" in wh_cmd and "-osrt" in wh_cmd
    assert "-m" in wh_cmd and Path(wh_cmd[wh_cmd.index("-m") + 1]) == whisper_dir / "ggml-base.bin"

    # Temporary WAV cleaned up after transcription
    assert not (sdir / "whisper_audio.wav").exists()

    assert res["transcript_source"] == "whisper"
    assert res["language"] == "id"
    assert [w["word"] for w in res["words"]] == ["Halo", "semua"]
    assert res["segments"][0]["text"] == "Halo semua"
    assert Path(res["srt_path"]).is_file()
    assert Path(res["json3_path"]).is_file()

    # Synthesized json3 round-trips cleanly for session reload / captions
    reloaded_words = json3_parser.parse_json3_file(res["json3_path"])
    assert [w["word"] for w in reloaded_words] == ["Halo", "semua"]


def test_local_video_without_srt_uses_whisper_when_installed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Invokes transcriber.transcribe_media when whisper is ready; clear hint when not installed."""
    from larcclipper_core import transcriber

    monkeypatch.setattr(constants, "MIN_WHISPER_MODEL_BYTES", 64)
    monkeypatch.setattr(helpers, "MIN_WHISPER_MODEL_BYTES", 64)

    video = tmp_path / "raw_clip.mp4"
    video.write_bytes(b"fake-mp4")
    sdir = tmp_path / "sess_local"
    empty_bin = tmp_path / "empty_bin"
    empty_bin.mkdir()

    # 1. Whisper NOT installed -> clear error mentioning both subtitle/.srt and Whisper/Dependencies
    with mock.patch.object(subtitle_downloader, "run_hidden") as mock_run:
        with pytest.raises(RuntimeError, match=r"(?i)whisper.*dependencies|dependencies.*whisper"):
            subtitle_downloader.download_subtitles(str(video), sdir, bin_dir=empty_bin)
        mock_run.assert_not_called()

    # 2. Explicit transcript_source="whisper" when not installed -> clear Dependencies hint
    with pytest.raises(RuntimeError, match=r"(?i)whisper.*dependencies"):
        subtitle_downloader.download_subtitles(
            str(video), sdir, transcript_source="whisper", bin_dir=empty_bin
        )

    # 3. Whisper IS installed -> auto-invokes transcriber.transcribe_media for local video without SRT
    whisper_bin = tmp_path / "whisper_bin"
    whisper_dir = whisper_bin / "whisper"
    whisper_dir.mkdir(parents=True)
    (whisper_bin / helpers.exe_name("ffmpeg")).write_bytes(b"fake-ff")
    (whisper_dir / helpers.exe_name("whisper-cli")).write_bytes(b"fake-cli")
    (whisper_dir / "ggml-base.bin").write_bytes(b"\x02" * 128)

    fake_whisper_res = {
        "srt_path": str(sdir / "subtitles" / "transcript.srt"),
        "json3_path": str(sdir / "subtitles" / "whisper.json3"),
        "segments": [
            {
                "index": 1,
                "start": 0.5,
                "end": 2.5,
                "start_time": "00:00:00,500",
                "end_time": "00:00:02,500",
                "text": "Offline transcript works",
            }
        ],
        "words": [
            {"word": "Offline", "start": 0.5, "end": 1.1},
            {"word": "transcript", "start": 1.1, "end": 1.8},
            {"word": "works", "start": 1.8, "end": 2.4},
        ],
        "language": "en",
        "transcript_source": "whisper",
    }

    with mock.patch.object(
        transcriber, "transcribe_media", return_value=fake_whisper_res
    ) as mock_transcribe:
        res = subtitle_downloader.download_subtitles(str(video), sdir, bin_dir=whisper_bin)

    mock_transcribe.assert_called_once()
    assert res["transcript_source"] == "whisper"
    assert res["segments"][0]["text"] == "Offline transcript works"
    assert [w["word"] for w in res["words"]] == ["Offline", "transcript", "works"]

    # 4. Online video with zero subtitles falls back to Whisper (downloads audio + transcribes)
    (whisper_bin / helpers.exe_name("yt-dlp")).write_bytes(b"fake-ytdlp")
    sdir_online = tmp_path / "sess_online"

    def fake_ytdlp_no_subs_then_audio(cmd, **_kwargs):
        if "--skip-download" in cmd:
            return mock.MagicMock(returncode=0, stdout="", stderr="There are no subtitles")
        out_tmpl = cmd[cmd.index("-o") + 1]
        audio_out = Path(out_tmpl.replace("%(ext)s", "m4a"))
        audio_out.parent.mkdir(parents=True, exist_ok=True)
        audio_out.write_bytes(b"fake-m4a-audio")
        return mock.MagicMock(returncode=0, stdout="", stderr="")

    with mock.patch.object(
        subtitle_downloader, "run_hidden", side_effect=fake_ytdlp_no_subs_then_audio
    ), mock.patch.object(
        transcriber, "transcribe_media", return_value=fake_whisper_res
    ) as mock_online_transcribe:
        online_res = subtitle_downloader.download_subtitles(
            "https://www.youtube.com/watch?v=nosubs123",
            sdir_online,
            subtitle_lang="id",
            bin_dir=whisper_bin,
        )

    mock_online_transcribe.assert_called_once()
    assert online_res["transcript_source"] == "whisper"
    # Temp audio directory cleaned up after transcription
    assert not (sdir_online / "whisper_audio_tmp").exists()


def test_sidecar_analyze_video_forwards_transcript_source_whisper(tmp_path: Path) -> None:
    from larcclipper_core import highlight_finder, subtitle_fetcher

    sessions_root = tmp_path / "sessions"
    fake_meta = {
        "video_id": "local_vid",
        "source_type": "local",
        "url": str(tmp_path / "clip.mp4"),
        "title": "Local Clip",
        "channel": "Local Video",
        "duration": 60.0,
        "recommended_subtitle": None,
    }
    fake_subs = {
        "srt_path": str(tmp_path / "transcript.srt"),
        "json3_path": str(tmp_path / "whisper.json3"),
        "segments": [
            {
                "index": 1,
                "start": 0.5,
                "end": 2.5,
                "start_time": "00:00:00,500",
                "end_time": "00:00:02,500",
                "text": "Whisper speech",
            }
        ],
        "words": [
            {"word": "Whisper", "start": 0.5, "end": 1.2},
            {"word": "speech", "start": 1.2, "end": 2.0},
        ],
        "language": "en",
        "transcript_source": "whisper",
    }
    fake_ai = {
        "model": "gpt-4o-mini",
        "highlights": [
            {
                "id": "hl_1",
                "title": "Moment 1",
                "start_seconds": 0.0,
                "end_seconds": 25.0,
                "start_time": "00:00:00,000",
                "end_time": "00:00:25,000",
                "description": "Desc",
                "virality_score": 8,
                "hook_text": "Hook",
            }
        ],
    }

    with mock.patch.object(subtitle_fetcher, "fetch_video_subtitles", return_value=fake_meta), \
         mock.patch.object(subtitle_downloader, "download_subtitles", return_value=fake_subs) as mock_dl, \
         mock.patch.object(highlight_finder, "find_highlights", return_value=fake_ai):
        res = sidecar.dispatch_command(
            "analyze_video",
            {
                "url": str(tmp_path / "clip.mp4"),
                "sessions_dir": str(sessions_root),
                "model": "gpt-4o-mini",
                "transcript_source": "whisper",
            },
        )

    assert mock_dl.call_args.kwargs["transcript_source"] == "whisper"
    assert mock_dl.call_args.kwargs["subtitle_lang"] == "auto"
    assert res["transcript_source"] == "whisper"
    saved = session.load_session_data(res["session_dir"])
    assert saved is not None
    assert saved["transcript_source"] == "whisper"


def test_whisper_cli_non_windows_raises_clear_manual_install_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Linux/non-Windows dependency URLs omit Windows whisper-bin-x64.zip and raise a clear manual-install error."""
    assert "whisper_cli" not in constants.DEPENDENCY_URLS_LINUX
    assert "whisper_model" in constants.DEPENDENCY_URLS_LINUX

    bin_dir = tmp_path / "linux_bin"
    bin_dir.mkdir()
    monkeypatch.setattr(constants.sys, "platform", "linux")

    urls = constants.get_dependency_urls()
    assert "whisper_cli" not in urls
    assert "whisper_model" in urls

    with mock.patch.object(dependencies.requests, "get") as mock_get:
        with pytest.raises(RuntimeError) as exc_info:
            dependencies.download_dependency("whisper_cli", bin_dir=bin_dir)
        mock_get.assert_not_called()

    msg = str(exc_info.value)
    assert "Windows x64" in msg
    assert "whisper-cli" in msg
    assert str(bin_dir / "whisper") in msg

