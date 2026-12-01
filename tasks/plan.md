# Implementation Plan: LarcClipper Pro V2 (Python Core + Single-EXE)

Source spec: [SPEC.md](../SPEC.md)

## Overview

Rebuild LarcClipper Pro around a proven Python core engine (`larcclipper_core/`, modeled directly on `jipraks/yt-short-clipper`) paired with a thin Tauri 2 Rust shell (`src-tauri/`), a complete workflow-aligned React 19 UI (`src/`), and a self-extracting single-file Windows `.exe` packager (`release/LarcClipper Pro.exe`) for release **`v0.2.0`**.

## Architecture Decisions

- **100% Media & AI Logic in Python (`larcclipper_core/`)**: Eliminates duplicated Rust FFmpeg/yt-dlp/AI/reframing logic and unlocks genuine MediaPipe FaceLandmarker + OpenCV active-speaker tracking, real 480p proxy downloads for playable Highlights Editor playback, PIL/ASS hooks & captions, and the official `openai` + `yt-dlp` Python SDKs.
- **Thin Tauri 2 Rust Shell**: `src-tauri/` handles only windowing, native file dialogs, persistent `config.json` + OS Keyring secrets, local session/clip scanning + Batch ZIP export, and spawning the JSON-Lines Python sidecar (`larcclipper-sidecar.exe` in release, `python -m larcclipper_core.sidecar` in dev).
- **Managed On-Demand Dependencies (`%LOCALAPPDATA%\LarcClipperPro\bin`)**: Strict managed-only binary probing (never falsely marks broken system `PATH` shims as Ready), clean **Dependencies** naming (zero "Portable" labels), and streaming download/update for `yt-dlp`, `ffmpeg + ffprobe`, `deno`, and MediaPipe `face_landmarker.task`.
- **Single-File Portable `.exe` (`LarcClipper Pro.exe`)**: A zero-DLL Rust bootstrapper (`src-tauri/src/bin/single_exe.rs`) embeds a compressed archive containing `larcclipper-app.exe`, `WebView2Loader.dll`, and `larcclipper-sidecar.exe`, extracts atomically on first run to `%LOCALAPPDATA%\LarcClipperPro\runtime\v0.2.0-<hash>\`, and launches seamlessly on every subsequent run (<50ms).

## Task List

### Phase 1: Python Core Foundation (`larcclipper_core/` + `tests_py/`)
- [ ] Task 1: Core config, constants, managed binaries resolver, dependency downloader, cookies & GPU hardware/FFmpeg probe
- [ ] Task 2: Verbatim Cuplik prompt engine, SRT/JSON3 parsers, subtitle fetcher/downloader, OpenAI highlight finder & proxy downloader
- [ ] Task 3: MediaPipe + OpenCV portrait reframer, PIL hook banner, word-level ASS caption engine, logo/credit watermark, GPU+CPU fallback video processor, clip processor, session manager & direct Repliz API
- [ ] Task 4: JSON-Lines `sidecar.py` protocol server + `scripts/sidecar_entry.py` + `requirements.txt`

### Checkpoint 1: Python Core Verified
- [ ] `python -m pytest tests_py -v` passes 100% (including verbatim Cuplik prompt parity, managed-only binary check, GPU hardware normalization, JSON salvage, sidecar JSON-Lines round-trip)

### Phase 2: Thin Tauri 2 Rust Shell (`src-tauri/`)
- [ ] Task 5: Remove obsolete Rust `ai/`, `media/`, `subtitles/`, `video/`, `storage/db.rs` modules; implement clean `config_store.rs`, `sidecar.rs` (streaming logs + progress events), `sessions.rs` (list sessions/clips, read text, ZIP export, Explorer open), and `lib.rs`
- [ ] Task 6: Implement `src-tauri/src/bin/single_exe.rs` single-file self-extracting launcher + unit tests

### Checkpoint 2: Rust Shell Verified
- [ ] `cargo test --manifest-path src-tauri/Cargo.toml` passes 100%
- [ ] `cargo check --manifest-path src-tauri/Cargo.toml` compiles with 0 errors

### Phase 3: Workflow-Aligned React 19 UI (`src/` + `tests/`)
- [ ] Task 7: Wire `src/services/api.ts`, `src/store/useStudioStore.ts`, and `src/App.tsx` to the Python sidecar commands, persisted `config.json`, real session/clips discovery, and first-run Setup Wizard
- [ ] Task 8: Upgrade Create (real subtitle track picker + output language + cookies), Processing (streaming Python logs), and Highlights Editor (**real playable 480p proxy `<video>`** + interactive timeline/trimmer + lead-in/tail-out padding + MediaPipe Face Tracking mode)
- [ ] Task 9: Upgrade Style/Overlay/Hook/Watermark/Credit, Processing Clips & Render Queue, Clips Library + Detail (real MP4 player, AI social copy, Batch ZIP, Repliz), and Settings (**Dependencies** without "Portable", **GPU Acceleration** toggle card, Clip Padding, Watermark/Credit/Hook defaults) + bump version to `0.2.0` across all manifests & symmetric EN/ID locales

### Checkpoint 3: Frontend Verified
- [ ] `npm test` passes 100% (i18n key parity, first-run wizard, GPU sync, prompts, store)
- [ ] `npm run build` (`tsc --noEmit && vite build`) passes with 0 errors

### Phase 4: Single-EXE Build, Live Verification & GitHub Release `v0.2.0`
- [ ] Task 10: Create PyInstaller spec (`build/spec/sidecar.spec`, `build/spec/hook-mediapipe.py`), `scripts/build-sidecar.ps1`, and `scripts/build-single-exe.ps1`; build `release/LarcClipper Pro.exe` + `release/SHA256SUMS.txt`
- [ ] Task 11: Live end-to-end verification of standalone `release/LarcClipper Pro.exe` in an isolated empty folder (0 external DLLs/sidecars beside it) — verify window render, Setup Wizard first launch, sidecar ping, and GPU detection
- [ ] Task 12: Update `README.md`, commit clean git history, tag `v0.2.0`, push to `origin/main` + `v0.2.0`, and publish GitHub Release `v0.2.0` with `LarcClipper Pro.exe` + `SHA256SUMS.txt`

## Risks and Mitigations

| Risk | Impact | Mitigation |
|---|---|---|
| PyInstaller missing MediaPipe Tasks/protobuf/cv2 native DLLs on Python 3.15 | High | Include explicit `hook-mediapipe.py` + `collect_all('mediapipe')` + hidden imports and smoke-test frozen `larcclipper-sidecar.exe` with `ping` + `detect_gpu` + `import mediapipe.tasks.python.vision` before bundling |
| Single `.exe` size (>100 MB) hits GitHub Release upload timeout or slow launch | Medium | Keep `ffmpeg`, `yt-dlp`, `deno`, and `face_landmarker.task` on-demand in Settings → Dependencies; compress payload with DEFLATE/stored zip and cache unpacked runtime in `%LOCALAPPDATA%\LarcClipperPro\runtime\` so repeat launches take <50ms |
| Windows Defender / file lock on runtime folder during upgrades | Medium | Version+hash each runtime folder (`runtime\v0.2.0-<short_sha>\`) and write `.ready` stamp atomically after full extraction |
