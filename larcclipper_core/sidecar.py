"""JSON-Lines stdin/stdout IPC server bridging Tauri (Rust) with LarcClipper Pro Python core."""

from __future__ import annotations

import json
import platform
import sys
import threading
import traceback
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from . import (
    constants,
    cookies,
    helpers,
    json3_parser,
    session,
    srt_parser,
)

EmitFn = Callable[[str, Dict[str, Any]], None]

_STDOUT_LOCK = threading.Lock()


def _write_json_line(payload: Dict[str, Any]) -> None:
    line = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    with _STDOUT_LOCK:
        sys.stdout.write(line + "\n")
        sys.stdout.flush()


def _resolve_cookies_path(params: Dict[str, Any]) -> Optional[Path]:
    raw = params.get("cookies_path")
    if raw:
        p = Path(str(raw))
        app_root = constants.get_app_data_dir()
        if session._is_within_root(p, app_root) and p.is_file() and not p.is_symlink():
            return p
        return None
    default = constants.get_cookies_path()
    return default if (default.is_file() and not default.is_symlink()) else None


def _resolve_sessions_root(params: Dict[str, Any]) -> Path:
    raw = params.get("sessions_dir")
    return Path(str(raw).strip()) if raw and str(raw).strip() else constants.get_default_sessions_dir()


def _require_session_dir_in_root(raw_sdir: str, params: Dict[str, Any]) -> Path:
    trimmed = str(raw_sdir or "").strip()
    if not trimmed:
        raise ValueError("session_dir is required.")
    sdir = Path(trimmed)
    sessions_root = _resolve_sessions_root(params)
    if sdir.is_symlink() or not session._is_within_root(sdir, sessions_root):
        raise PermissionError("Access denied: session_dir resolves outside configured sessions directory.")
    return sdir


def _safe_session_file(raw_path: Any, session_dir: Path) -> Optional[Path]:
    if not raw_path:
        return None
    cand = Path(str(raw_path))
    if cand.is_symlink() or not cand.is_file():
        return None
    if not session._is_within_root(cand, session_dir):
        return None
    return cand


def _redact_sidecar_text(text: str, params: Dict[str, Any]) -> str:
    out = str(text or "")
    for key in ("api_key", "elevenlabs_api_key"):
        secret = str(params.get(key) or "").strip()
        if secret and len(secret) >= 6 and secret in out:
            out = out.replace(secret, "[REDACTED]")
    return out


def dispatch_command(
    command: str,
    params: Optional[Dict[str, Any]] = None,
    *,
    emit: Optional[EmitFn] = None,
) -> Dict[str, Any]:
    """Execute one sidecar command synchronously and return a JSON-serializable dict."""
    p = params or {}
    bin_dir = p.get("binaries_dir") or None

    def log(msg: str) -> None:
        if emit:
            emit("log", {"message": str(msg)})

    def progress(pct: float, message: str, stage: str = "working") -> None:
        if emit:
            emit("progress", {"percent": float(pct), "message": str(message), "stage": stage})

    cmd = (command or "").strip().lower()

    if cmd == "ping":
        return {
            "status": "ok",
            "version": constants.APP_VERSION,
            "python": platform.python_version(),
            "platform": sys.platform,
            "app_data_dir": str(constants.get_app_data_dir()),
            "binaries_dir": str(helpers.resolve_binaries_dir(bin_dir)),
            "sessions_dir": str(constants.get_default_sessions_dir()),
        }

    if cmd == "probe_dependencies":
        return helpers.probe_all_dependencies(bin_dir)

    if cmd == "download_dependency":
        from . import dependencies

        dep_id = str(p.get("id") or p.get("dependency") or "all")

        def on_dep_progress(
            name: str, pct: float, message: str, downloaded: int, total: int
        ) -> None:
            if emit:
                emit(
                    "dependency_progress",
                    {
                        "id": name,
                        "percent": pct,
                        "message": message,
                        "downloaded_bytes": downloaded,
                        "total_bytes": total,
                    },
                )

        return dependencies.download_dependency(
            dep_id, bin_dir=bin_dir, on_progress=on_dep_progress, on_log=log
        )

    if cmd == "detect_gpu":
        from . import gpu

        return gpu.detect_gpu(bin_dir)

    if cmd == "validate_cookies":
        return cookies.validate_cookies_text(str(p.get("content") or ""))

    if cmd == "save_cookies":
        return cookies.save_cookies(str(p.get("content") or ""))

    if cmd == "load_cookies_status":
        return cookies.load_cookies_status()

    if cmd == "clear_cookies":
        return cookies.clear_cookies()

    if cmd == "list_ai_models":
        from . import highlight_finder

        models = highlight_finder.list_ai_models(
            base_url=p.get("base_url"),
            api_key=p.get("api_key"),
        )
        return {"models": models}

    if cmd == "test_ai_connection":
        from . import highlight_finder

        return highlight_finder.test_ai_connection(
            base_url=p.get("base_url"),
            api_key=p.get("api_key"),
            model=p.get("model"),
        )

    if cmd == "get_subtitles":
        from . import subtitle_fetcher

        return subtitle_fetcher.fetch_video_subtitles(
            str(p.get("url") or ""),
            bin_dir=bin_dir,
            cookies_path=_resolve_cookies_path(p),
            on_log=log,
        )

    if cmd == "analyze_video":
        from . import highlight_finder, subtitle_downloader, subtitle_fetcher

        url = str(p.get("url") or "").strip()
        if not url:
            raise ValueError("Video URL or local file path is required.")

        cookies_path = _resolve_cookies_path(p)
        progress(8.0, "Fetching video metadata...", "metadata")
        video_meta = p.get("video_meta")
        if not isinstance(video_meta, dict) or not video_meta.get("title"):
            video_meta = subtitle_fetcher.fetch_video_subtitles(
                url, bin_dir=bin_dir, cookies_path=cookies_path, on_log=log
            )

        sdir = session.create_session_dir(
            str(video_meta.get("video_id") or "video"),
            str(video_meta.get("title") or ""),
            sessions_root=p.get("sessions_dir") or None,
        )

        transcript_source = str(p.get("transcript_source") or "auto").strip().lower()
        explicit_sub_lang = str(p.get("subtitle_lang") or "").strip()
        is_local_source = str(video_meta.get("source_type") or "") == "local"
        if explicit_sub_lang:
            sub_lang = explicit_sub_lang
        elif transcript_source == "whisper" or is_local_source:
            sub_lang = "auto"
        else:
            sub_lang = str(video_meta.get("recommended_subtitle") or "id")

        progress(
            28.0,
            "Running offline Whisper transcription..."
            if transcript_source == "whisper"
            else "Downloading subtitles & word timings...",
            "subtitles",
        )
        sub_res = subtitle_downloader.download_subtitles(
            url,
            sdir,
            subtitle_lang=sub_lang,
            transcript_source=transcript_source,
            bin_dir=bin_dir,
            cookies_path=cookies_path,
            local_srt_path=p.get("local_srt_path") or None,
            on_log=log,
        )

        progress(55.0, "Analyzing transcript with AI...", "ai")
        analysis_segments = sub_res["segments"]
        range_start_raw = p.get("range_start")
        range_end_raw = p.get("range_end")
        if range_start_raw or range_end_raw:
            r_start = helpers.parse_timestamp_to_seconds(range_start_raw) if range_start_raw else 0.0
            r_end = (
                helpers.parse_timestamp_to_seconds(range_end_raw)
                if range_end_raw
                else float(video_meta.get("duration") or 0.0) or 1e9
            )
            if r_end > r_start:
                filtered = srt_parser.slice_segments(analysis_segments, r_start, r_end, shift_to_zero=False)
                if filtered:
                    analysis_segments = filtered
        transcript_text = srt_parser.format_transcript_for_ai(analysis_segments)
        video_context = (
            f"Title: {video_meta.get('title', '')}\n"
            f"Channel: {video_meta.get('channel', '')}\n"
            f"Duration: {video_meta.get('duration', 0)}s"
        )
        detected_sub_lang = str(sub_res.get("language") or sub_lang or "auto")
        resolved_transcript_source = str(sub_res.get("transcript_source") or transcript_source)
        raw_out_lang = str(p.get("output_language") or "").strip()
        if not raw_out_lang or raw_out_lang.lower() == "auto":
            fallback_lang = "" if detected_sub_lang.lower() == "auto" else detected_sub_lang
            output_lang = str(video_meta.get("language") or fallback_lang or "English")
        else:
            output_lang = raw_out_lang
        if "num_clips" not in p:
            parsed_num_clips: Optional[int] = 5
        else:
            raw_nc = p.get("num_clips")
            if raw_nc is None or str(raw_nc).strip().lower() in ("", "auto", "0"):
                parsed_num_clips = None
            else:
                nc_int = int(raw_nc)
                parsed_num_clips = None if nc_int <= 0 else nc_int
        ai_res = highlight_finder.find_highlights(
            transcript=transcript_text,
            base_url=p.get("base_url"),
            api_key=p.get("api_key"),
            model=str(p.get("model") or ""),
            fallback_models=p.get("fallback_models") or [],
            num_clips=parsed_num_clips,
            output_language=output_lang,
            video_context=video_context,
            user_direction=str(p.get("user_direction") or ""),
            duration_preset=str(p.get("duration_preset") or "medium"),
            custom_prompt=p.get("custom_prompt") or None,
            video_duration=float(video_meta.get("duration") or 0.0),
            on_log=log,
        )

        progress(90.0, "Saving session data...", "saving")
        cleaned_words = json3_parser.clean_non_speech_words(sub_res.get("words") or [])
        session_payload = {
            "video_id": video_meta.get("video_id", ""),
            "source_type": video_meta.get("source_type", "url"),
            "url": video_meta.get("url") or url,
            "source_url": video_meta.get("url") or url,
            "title": video_meta.get("title", "Untitled"),
            "channel": video_meta.get("channel", ""),
            "thumbnail": video_meta.get("thumbnail", ""),
            "duration": float(video_meta.get("duration") or 0.0),
            "heatmap": video_meta.get("heatmap") or [],
            "subtitle_lang": detected_sub_lang,
            "transcript_source": resolved_transcript_source,
            "output_language": output_lang,
            "srt_path": sub_res["srt_path"],
            "json3_path": sub_res["json3_path"],
            "proxy_path": None,
            "thumbs": [],
            "model": ai_res["model"],
            "highlights": ai_res["highlights"],
            "segments_count": len(sub_res["segments"]),
            "words_count": len(cleaned_words),
        }
        session.save_session_data(sdir, session_payload)

        progress(100.0, f"Found {len(ai_res['highlights'])} viral highlights!", "done")
        return {
            "session_id": sdir.name,
            "session_dir": str(sdir),
            "video": video_meta,
            "segments": sub_res["segments"],
            "words": cleaned_words,
            "words_count": len(cleaned_words),
            "highlights": ai_res["highlights"],
            "model": ai_res["model"],
            "transcript_source": resolved_transcript_source,
        }

    if cmd == "download_proxy":
        from . import proxy_downloader

        sdir = _require_session_dir_in_root(str(p.get("session_dir") or ""), p)
        sdata = session.load_session_data(sdir) or {}
        url = str(p.get("url") or sdata.get("source_url") or "")
        duration = float(p.get("duration") or sdata.get("duration") or 0.0)

        res = proxy_downloader.download_proxy_video(
            url,
            sdir,
            bin_dir=bin_dir,
            cookies_path=_resolve_cookies_path(p),
            duration=duration,
            on_progress=lambda pct, msg: progress(pct, msg, "proxy"),
            on_log=log,
        )
        latest_sdata = session.load_session_data(sdir) or sdata
        if latest_sdata:
            latest_sdata["proxy_path"] = res["proxy_path"]
            latest_sdata["thumbs"] = res.get("thumbs") or []
            session.save_session_data(sdir, latest_sdata)
        return res

    if cmd == "process_selected_highlights":
        from . import clip_processor

        sdir = _require_session_dir_in_root(str(p.get("session_dir") or ""), p)
        sdata = session.load_session_data(sdir) or {}

        # Load parsed words/segments directly from session files strictly within session_dir
        segments_list = p.get("segments")
        safe_srt = _safe_session_file(sdata.get("srt_path"), sdir)
        if not segments_list and safe_srt is not None:
            segments_list = srt_parser.parse_srt_file(safe_srt)
        segments_list = segments_list or []

        words_list = p.get("words")
        if not words_list:
            safe_j3 = _safe_session_file(sdata.get("json3_path"), sdir)
            if safe_j3 is not None:
                words_list = json3_parser.parse_json3_file(safe_j3)
            elif segments_list:
                words_list = json3_parser.words_from_srt_segments(segments_list)
        words_list = words_list or []

        def on_clip_progress(
            clip_id: str,
            index: int,
            total: int,
            pct: float,
            status: str,
            message: str,
        ) -> None:
            if emit:
                emit(
                    "clip_progress",
                    {
                        "clip_id": clip_id,
                        "index": index,
                        "total": total,
                        "percent": pct,
                        "status": status,
                        "message": message,
                    },
                )

        res = clip_processor.process_selected_highlights(
            session_dir=sdir,
            source_url=str(p.get("source_url") or sdata.get("source_url") or ""),
            video_title=str(p.get("video_title") or sdata.get("title") or "Untitled"),
            channel_name=str(p.get("channel_name") or sdata.get("channel") or ""),
            video_duration=float(p.get("video_duration") or sdata.get("duration") or 0.0),
            highlights=list(p.get("highlights") or []),
            words=words_list,
            segments=segments_list,
            options=dict(p.get("options") or {}),
            bin_dir=bin_dir,
            cookies_path=_resolve_cookies_path(p),
            ai_base_url=p.get("base_url"),
            ai_api_key=p.get("api_key"),
            ai_model=str(p.get("model") or p.get("ai_model") or "").strip() or None,
            elevenlabs_api_key=p.get("elevenlabs_api_key"),
            on_log=log,
            on_progress=on_clip_progress,
        )
        return res

    if cmd == "generate_social_title":
        from . import highlight_finder

        return highlight_finder.generate_social_title(
            title=str(p.get("title") or ""),
            hook_text=str(p.get("hook_text") or ""),
            transcript_excerpt=str(p.get("transcript_excerpt") or ""),
            base_url=p.get("base_url"),
            api_key=p.get("api_key"),
            model=str(p.get("model") or ""),
            output_language=str(p.get("output_language") or "Indonesian"),
            platform=str(p.get("platform") or "TikTok / Reels / Shorts"),
        )

    if cmd == "list_sessions":
        return {"sessions": session.list_sessions(p.get("sessions_dir") or None)}

    if cmd == "load_session":
        sdir_path = _require_session_dir_in_root(str(p.get("session_dir") or ""), p)
        data = session.load_session_data(sdir_path)
        if data is None:
            raise FileNotFoundError(f"Session not found: {sdir_path}")
        segs = []
        srt_candidate = _safe_session_file(data.get("srt_path"), sdir_path)
        if srt_candidate is None:
            subs_dir = sdir_path / "subtitles"
            fallback_srts = (
                [c for c in sorted(subs_dir.glob("*.srt")) + sorted(subs_dir.glob("*.vtt")) if _safe_session_file(c, sdir_path)]
                if subs_dir.is_dir() and not subs_dir.is_symlink()
                else []
            )
            srt_candidate = fallback_srts[0] if fallback_srts else None
        if srt_candidate is not None:
            segs = srt_parser.parse_srt_file(srt_candidate)

        words = []
        j3_candidate = _safe_session_file(data.get("json3_path"), sdir_path)
        if j3_candidate is None:
            subs_dir = sdir_path / "subtitles"
            fallback_j3 = (
                [c for c in sorted(subs_dir.glob("*.json3")) if _safe_session_file(c, sdir_path)]
                if subs_dir.is_dir() and not subs_dir.is_symlink()
                else []
            )
            j3_candidate = fallback_j3[0] if fallback_j3 else None
        if j3_candidate is not None:
            words = json3_parser.parse_json3_file(j3_candidate)
        elif segs:
            words = json3_parser.words_from_srt_segments(segs)
        words = json3_parser.clean_non_speech_words(words)
        return {"session": data, "segments": segs, "words": words}

    if cmd == "delete_session":
        return {
            "deleted": session.delete_session(
                str(p.get("session_dir") or ""),
                sessions_root=_resolve_sessions_root(p),
            )
        }

    if cmd == "save_session_highlights":
        raw_sdir = str(p.get("session_dir") or "").strip()
        if not raw_sdir:
            raise ValueError("session_dir is required.")
        highlights = p.get("highlights")
        if not isinstance(highlights, list):
            raise ValueError("highlights must be a list.")
        updated = session.save_session_highlights(
            raw_sdir,
            highlights,
            sessions_root=_resolve_sessions_root(p),
        )
        return {
            "saved": True,
            "session_dir": updated.get("session_dir", raw_sdir),
            "highlight_count": len(updated.get("highlights") or []),
            "updated_at": updated.get("updated_at"),
        }

    if cmd == "list_fonts":
        from . import fonts

        return {"fonts": fonts.list_bundled_fonts()}

    if cmd == "list_sfx":
        from . import sfx

        return {"sfx": sfx.list_bundled_sfx()}

    if cmd == "tts_list_voices":
        from . import tts_generator

        provider = str(p.get("provider") or "edge").strip().lower()
        voices = tts_generator.list_tts_voices(
            provider,
            elevenlabs_api_key=p.get("elevenlabs_api_key"),
        )
        return {"provider": provider, "voices": voices}

    if cmd == "tts_preview":
        from . import tts_generator

        raw_rate = p.get("rate_pct") if p.get("rate_pct") is not None else p.get("rate")
        rate_pct = (
            int(round(float(raw_rate)))
            if raw_rate is not None and str(raw_rate).strip() != ""
            else 105
        )
        return tts_generator.preview_hook_tts(
            text=str(p.get("text") or ""),
            provider=str(p.get("provider") or "edge").strip().lower(),
            voice=str(p.get("voice") or ""),
            rate_pct=rate_pct,
            elevenlabs_api_key=p.get("elevenlabs_api_key"),
        )

    if cmd == "list_clips":
        return {"clips": session.list_all_clips(p.get("sessions_dir") or None)}

    if cmd == "delete_clip":
        return {
            "deleted": session.delete_clip(
                str(p.get("clip_dir") or ""),
                sessions_root=_resolve_sessions_root(p),
            )
        }

    if cmd == "get_storage_stats":
        return session.get_storage_stats(p.get("sessions_dir") or None)

    if cmd == "clear_temp_cache":
        return session.clear_temp_cache(p.get("sessions_dir") or None)

    if cmd == "youtube_probe_browser":
        from . import youtube_profiles

        preferred = str(p.get("preferred") or "").strip().lower() or None
        return youtube_profiles.detect_system_browsers(preferred=preferred)

    if cmd == "youtube_list_accounts":
        from . import youtube_profiles

        return {"accounts": youtube_profiles.list_accounts()}

    if cmd == "youtube_begin_login":
        from . import youtube_profiles

        account_id = str(p.get("account_id") or "").strip() or None
        browser_channel = str(p.get("browser_channel") or "").strip().lower() or None
        return youtube_profiles.begin_native_login(
            account_id=account_id,
            browser_channel=browser_channel,
        )

    if cmd == "youtube_confirm_login":
        from . import youtube_studio

        account_id = str(p.get("account_id") or "").strip() or None
        browser_channel = str(p.get("browser_channel") or "").strip().lower() or None
        return youtube_studio.confirm_youtube_channel(
            str(p.get("profile_id") or ""),
            account_id=account_id,
            browser_channel=browser_channel,
            on_log=log,
        )

    if cmd == "youtube_cancel_login":
        from . import youtube_profiles

        return youtube_profiles.cancel_native_login(str(p.get("profile_id") or ""))

    if cmd == "youtube_set_default_account":
        from . import youtube_profiles

        return {
            "accounts": youtube_profiles.set_default_account(
                str(p.get("account_id") or "")
            )
        }

    if cmd == "youtube_disconnect_account":
        from . import youtube_profiles

        deleted, accounts = youtube_profiles.disconnect_account(
            str(p.get("account_id") or "")
        )
        return {"deleted": deleted, "accounts": accounts}

    if cmd == "youtube_upload_clip":
        from . import youtube_studio

        def on_youtube_progress(payload: Dict[str, Any]) -> None:
            if emit:
                emit("youtube_progress", payload)

        return youtube_studio.upload_clip_to_youtube(
            account_id=str(p.get("account_id") or ""),
            video_path=str(p.get("local_file_path") or p.get("video_path") or ""),
            title=str(p.get("title") or ""),
            description=str(p.get("description") or ""),
            mode=str(p.get("mode") or "now"),
            visibility=str(p.get("visibility") or "public"),
            schedule_at=str(p.get("schedule_at") or ""),
            clip_dir=str(p.get("clip_dir") or "").strip() or None,
            clip_id=str(p.get("clip_id") or ""),
            sessions_root=str(p.get("sessions_dir") or "").strip()
            or str(constants.get_default_sessions_dir()),
            on_log=log,
            on_progress=on_youtube_progress,
        )

    if cmd == "self_check":
        import importlib
        from . import fonts, sfx

        checks = {
            "mediapipe_vision": "mediapipe.tasks.python.vision",
            "cv2": "cv2",
            "numpy": "numpy",
            "pil": "PIL.Image",
            "openai": "openai",
            "edge_tts": "edge_tts",
            "playwright": "playwright.sync_api",
        }
        modules: Dict[str, bool] = {}
        errors: Dict[str, str] = {}
        for key, mod_name in checks.items():
            try:
                importlib.import_module(mod_name)
                modules[key] = True
            except Exception as exc:
                modules[key] = False
                errors[key] = f"{type(exc).__name__}: {exc}"

        playwright_driver_ready = False
        try:
            from playwright._impl._driver import compute_driver_executable

            node_path, cli_path = compute_driver_executable()
            node_ok = Path(node_path).is_file()
            cli_ok = Path(cli_path).is_file()
            playwright_driver_ready = bool(node_ok and cli_ok)
            if not playwright_driver_ready:
                missing = []
                if not node_ok:
                    missing.append(f"node={node_path}")
                if not cli_ok:
                    missing.append(f"cli={cli_path}")
                errors["playwright_driver"] = (
                    f"Playwright driver executable missing ({', '.join(missing)})"
                )
        except Exception as exc:
            errors["playwright_driver"] = f"{type(exc).__name__}: {exc}"

        bundled_fonts = fonts.list_bundled_fonts()
        bundled_fonts_count = len(bundled_fonts)
        if bundled_fonts_count < 5:
            errors["bundled_fonts"] = (
                f"Expected at least 5 bundled OFL fonts, found {bundled_fonts_count}"
            )
        bundled_sfx = sfx.list_bundled_sfx()
        bundled_sfx_count = len(bundled_sfx)
        if bundled_sfx_count < 7:
            errors["bundled_sfx"] = (
                f"Expected at least 7 bundled SFX WAVs, found {bundled_sfx_count}"
            )
        return {
            "ok": (
                all(modules.values())
                and playwright_driver_ready
                and bundled_fonts_count >= 5
                and bundled_sfx_count >= 7
            ),
            "modules": modules,
            "playwright_driver_ready": playwright_driver_ready,
            "bundled_fonts_count": bundled_fonts_count,
            "bundled_fonts": [f["filename"] for f in bundled_fonts],
            "bundled_sfx_count": bundled_sfx_count,
            "bundled_sfx": [s["filename"] for s in bundled_sfx],
            "errors": errors,
        }

    if cmd == "shutdown":
        return {"status": "bye"}

    raise ValueError(f"Unknown sidecar command: {command}")


def run_stdio_loop() -> int:
    """Main stdin/stdout JSON-Lines IPC loop."""
    if hasattr(sys.stdin, "reconfigure"):
        sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        req_id: Any = None
        params: Dict[str, Any] = {}
        try:
            req = json.loads(line)
            req_id = req.get("id")
            command = str(req.get("command") or "")
            params = req.get("params") if isinstance(req.get("params"), dict) else {}

            def emit(event_name: str, data: Dict[str, Any]) -> None:
                _write_json_line(
                    {
                        "type": "event",
                        "id": req_id,
                        "event": event_name,
                        "data": data,
                    }
                )

            result = dispatch_command(command, params, emit=emit)
            _write_json_line(
                {
                    "type": "response",
                    "id": req_id,
                    "ok": True,
                    "data": result,
                }
            )
            if command.strip().lower() == "shutdown":
                break
        except Exception as exc:
            safe_error = _redact_sidecar_text(str(exc), params)
            resp_payload: Dict[str, Any] = {
                "type": "response",
                "id": req_id,
                "ok": False,
                "error": safe_error,
            }
            if not getattr(sys, "frozen", False):
                resp_payload["traceback"] = _redact_sidecar_text(traceback.format_exc(limit=4), params)
            _write_json_line(resp_payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(run_stdio_loop())
