# Task List: LarcClipper Pro V2 (`v0.2.0`)

## Phase 1: Python Core (`larcclipper_core/`)

- [x] **Task 1: Core constants, managed binaries, dependencies downloader, cookies & GPU probe**
- [x] **Task 2: Prompt engine, SRT/JSON3 parsers, subtitle fetcher/downloader, AI highlight finder & proxy downloader**
- [x] **Task 3: MediaPipe portrait reframer, hooks, ASS captions, watermark, video/clip processor, sessions & Repliz**
- [x] **Task 4: Sidecar JSON-Lines IPC server & Python packaging metadata**

## Checkpoint 1: Python Core
- [x] All pytest suites pass (`python -m pytest tests_py -v` — 26/26 passed)

## Phase 2: Thin Tauri 2 Rust Shell (`src-tauri/` + `launcher/`)

- [x] **Task 5: Replace old Rust media/AI/video modules with thin sidecar shell**
- [x] **Task 6: Single-file self-extracting SFX launcher (`launcher/src/main.rs`)**

## Checkpoint 2: Rust Shell
- [x] `cargo test` & `cargo check` pass with 0 errors and 0 warnings (`src-tauri` 2/2 + `launcher` 1/1)

## Phase 3: Workflow-Aligned React 19 UI (`src/` + `tests/`)

- [x] **Task 7: Bridge API, Store & First-Run Setup Wizard + Config Persistence**
- [x] **Task 8: Create (Subtitle Fetch), Processing, Highlights Editor (Real Playable Proxy Video + Filmstrip) & Processing Clips**
- [x] **Task 9: Clips Library/Detail (Real Video Player + Repliz + ZIP), Settings (GPU + Dependencies + Padding) & `v0.2.0` Sync**

## Checkpoint 3: Frontend & Integration
- [x] `npm test` (25/25), `npm run build`, `pytest` (26/26), and `cargo test` all pass

## Phase 4: Single-EXE Build, Live QA & GitHub Release `v0.2.0`

- [x] **Task 10: PyInstaller sidecar spec & Single-EXE build scripts** (`release/LarcClipper-Pro-v0.2.0-windows-x64.exe`, 126.96 MB)
- [x] **Task 11: Live Isolated Single-EXE Desktop Verification** (0 external DLLs, 468ms cached launch, Setup Wizard visual `PrintWindow` verified, isolated sidecar `ping`/`probe_dependencies`/`detect_gpu` verified)
- [x] **Task 12: README update, clean commits, Git tag `v0.2.0` & GitHub Release `v0.2.0`**
