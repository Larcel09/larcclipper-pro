# Spec: LarcClipper Pro — Python Core Rebuild (V2)

## Objective

Rebuild **LarcClipper Pro** on a proven **Python core engine** modeled directly on [`jipraks/yt-short-clipper`](https://github.com/jipraks/yt-short-clipper) so every end-to-end clipping workflow works reliably in production, while preserving LarcClipper Pro's own branding, themes, English-default bilingual UI (`EN`/`ID`), zero telemetry, zero billing/credit gates (`ytclip.org`), on-demand external dependencies, and **single `.exe` portable delivery** (`LarcClipper Pro.exe`).

### End-to-End User Workflow (Modeled on `yt-short-clipper`)
1. **First Launch**: Automatic **Setup Wizard** (Language & Terms → AI Provider + live Fetch Models → Optional YouTube `cookies.txt` → Dependencies install → Ready). Persisted in `config.json` inside `%LOCALAPPDATA%\LarcClipperPro\`.
2. **Create**: Paste YouTube / Twitch / Google Drive URL or pick Local Video → fetch real metadata & available subtitle tracks (`get_subtitles`) → choose subtitle language, output language, clip count, duration preset, optional AI direction → click **Find Highlights**.
3. **Processing (Highlights)**: Live streaming Python sidecar logs while downloading subtitles (`json3` + `srt`), formatting transcript, and finding viral highlights via OpenAI-compatible SDK (`openai`) using the locked Cuplik highlight prompt verbatim + JSON salvage.
4. **Highlights Editor (Real Playable Preview)**:
   - Automatically downloads a lightweight 480p proxy video (`download_proxy`) into the session folder so the center stage renders a **real playable `<video>`** (via Tauri `asset://` protocol) synchronized with a **visual filmstrip timeline** and clickable transcript trimmer (`-5s`/`+5s`, Set Start / Set End, lead-in / tail-out clip padding).
   - Select highlights, choose reframe mode (**MediaPipe Face Tracking / Active Speaker**, **Center Blur**, **Center Black**, **2-Speaker Split**, **Corner PiP**), aspect ratio, captions, hook banner style, logo watermark, and credit watermark.
5. **Processing Clips**: Real-time per-clip Python processing (`process_selected_highlights`) — segment download (`yt-dlp --ffmpeg-location`), MediaPipe + OpenCV vertical reframing (`portrait.py`), PIL/FFmpeg hook banner (`hook_generator.py`), word-level animated captions (`caption_generator.py`), logo & credit watermark (`watermark.py`), GPU encoding (`h264_nvenc` / `h264_amf` / `h264_qsv` / `h264_videotoolbox`) with automatic CPU (`libx264`) fallback.
6. **Clips Library & Detail & Publishing**: Browse all rendered clips across sessions (persisted on disk in `%LOCALAPPDATA%\LarcClipperPro\sessions\`), play finished MP4s, regenerate social title/description via AI (`generate_social_title`), export Batch `.zip`, or upload & schedule directly via **Repliz** (`repliz.py`).
7. **Settings**: General (4 themes × Dark/Light, EN/ID, Clip Padding lead-in/tail-out, **GPU Acceleration** card matching `yt-short-clipper`), AI Providers & Prompt, YouTube Cookies, **Dependencies** (clean name — no "Portable" label; on-demand download/update for `yt-dlp`, `ffmpeg + ffprobe`, `deno`, and MediaPipe `face_landmarker.task` into `%LOCALAPPDATA%\LarcClipperPro\bin`, with Browse/Reset/Open Folder), Watermark / Credit / Hook Style, Repliz Social, Storage, and About.

---

## Capability Map & Build Order

| Module ID | Responsibility | Depends On |
|---|---|---|
| `python-core` | `larcclipper_core/` Python package: sidecar JSON-Lines protocol, GPU detector, dependency downloader, subtitle/proxy fetcher, Cuplik AI highlight finder, MediaPipe/OpenCV portrait reframer, captions/hooks/watermarks, clip processor, Repliz uploader | — |
| `tauri-shell` | Thin Rust shell in `src-tauri/`: windowing, native dialogs, `config.json` + OS Keyring persistence, session file listing, streaming JSON-Lines Python sidecar bridge, and single-file self-extracting launcher | `python-core` |
| `studio-ui` | React 19 + TypeScript UI wired 1:1 to Tauri/Python commands: First-Run Wizard, Create, Processing, Highlights Editor (real `<video>` proxy + filmstrip), Processing Clips, Clips/Library/Detail, Settings (GPU, Dependencies, Watermark, Credit, Hook, Repliz) | `tauri-shell` |
| `single-exe-packaging` | PyInstaller sidecar build (`larcclipper-sidecar.exe`) + single-file `LarcClipper Pro.exe` bundler (embeds app + `WebView2Loader.dll` + sidecar, extracts once to `%LOCALAPPDATA%\LarcClipperPro\runtime\v<ver>\`), SHA-256, and live Windows verification | `python-core`, `tauri-shell`, `studio-ui` |

Build order: `python-core` → `tauri-shell` → `studio-ui` → `single-exe-packaging`

---

## Tech Stack

- **Core Media & AI Engine**: Python 3.11+ (verified locally on Python 3.15.2)
  - `openai>=1.0.0`, `yt-dlp>=2026.10.0`, `opencv-python>=4.8.0`, `numpy>=1.24.0`, `Pillow>=10.0.0`, `mediapipe>=0.10.0`, `requests>=2.31.0`, `pyinstaller>=6.0.0`, `pytest`
- **Desktop Shell**: Tauri 2 (thin Rust bridge: `tauri`, `tauri-plugin-dialog`, `tauri-plugin-shell`, `keyring`, `serde`, `serde_json`, `dirs`, `zip`)
- **Frontend UI**: React 19, TypeScript 5.8, Vite 6, Tailwind CSS v4, Radix UI, Zustand 5, i18next (`en` default + `id`), Lucide Icons
- **On-Demand External Dependencies** (downloaded in-app into `%LOCALAPPDATA%\LarcClipperPro\bin\`):
  - `ffmpeg` + `ffprobe` (BtbN GPL builds)
  - `yt-dlp` (latest standalone executable)
  - `deno` (YouTube JS signature runtime)
  - `face_landmarker.task` (Google MediaPipe Face Landmarker model for active-speaker tracking)

### Single `.exe` Delivery Design (Addressing GNU `WebView2Loader.dll` + Python Sidecar)
Because the local Windows toolchain is `x86_64-pc-windows-gnu` (which dynamically links `WebView2Loader.dll`) and Python core is frozen via PyInstaller (`larcclipper-sidecar.exe`), delivering **literally one `.exe` file** (`LarcClipper Pro.exe`) uses a clean, zero-dependency Rust launcher binary (`src-tauri/src/bin/single_exe.rs`) that:
1. Embeds the compressed release payload (`larcclipper-app.exe` + `WebView2Loader.dll` + `larcclipper-sidecar.exe`) inside one `LarcClipper Pro.exe` with the LarcClipper Pro app icon and `windows_subsystem = "windows"`.
2. On first launch for a given version/hash, atomically extracts the runtime files to `%LOCALAPPDATA%\LarcClipperPro\runtime\<version>-<hash>\` (~1s once).
3. On every subsequent launch, detects the verified runtime cache and spawns `larcclipper-app.exe` immediately (<50ms).
4. **Size note**: Because Python + OpenCV + MediaPipe + NumPy are bundled inside the single `.exe` so target PCs need zero Python installation, the standalone `LarcClipper Pro.exe` will be **~95–115 MB** (while heavy `ffmpeg`, `yt-dlp`, `deno`, and `face_landmarker.task` stay on-demand in Settings → Dependencies).

---

## Commands

```powershell
# Python unit tests
python -m pytest tests_py -v

# Frontend unit tests
npm test

# Frontend typecheck & production build
npm run build

# Rust shell tests & check
cargo test --manifest-path src-tauri/Cargo.toml

# Dev mode (runs Python core directly via `python -m larcclipper_core.sidecar` — instant iteration)
npm run tauri:dev

# Build frozen Python sidecar (PyInstaller)
powershell -ExecutionPolicy Bypass -File scripts/build-sidecar.ps1

# Build final single-file portable executable (`release/LarcClipper Pro.exe` + `release/SHA256SUMS.txt`)
powershell -ExecutionPolicy Bypass -File scripts/build-single-exe.ps1
```

---

## Project Structure

```text
larcclipper_core/          # Python core engine (modeled on yt_short_clipper_core)
  __init__.py
  constants.py             # Paths, subprocess flags (CREATE_NO_WINDOW), defaults
  helpers.py               # Managed binary resolver (AppData/bin only, strict probe)
  dependencies.py          # On-demand streaming downloader for yt-dlp, ffmpeg, deno, face_landmarker.task
  gpu.py                   # Hardware GPU detection (nvidia-smi + WMI) + 320x240 FFmpeg probe
  cookies.py               # Netscape cookies.txt validator & storage helper
  prompts.py               # Verbatim locked Cuplik highlight prompt + duration/direction builder
  srt_parser.py            # SRT parsing & transcript formatting
  json3_parser.py          # YouTube JSON3 word-level timestamp parser
  subtitle_fetcher.py      # Available subtitle track inspection via yt-dlp
  subtitle_downloader.py   # SRT + JSON3 subtitle download with --ffmpeg-location & deno
  proxy_downloader.py      # 480p proxy video download with live % progress for Highlights Editor
  highlight_finder.py      # OpenAI SDK client + JSON salvage + fallback models
  session.py               # Session directory orchestration (session_data.json, highlights, clips)
  portrait.py              # MediaPipe FaceLandmarker + OpenCV active-speaker vertical cropper
  hook_generator.py        # Pillow hook title overlay image/video generator
  caption_generator.py     # Word-level ASS animated caption generator & burn-in
  watermark.py             # Logo image + credit text overlay filtergraph
  video_processor.py       # FFmpeg cutting, encoding (GPU + automatic CPU fallback), aspect modes
  clip_processor.py        # End-to-end per-clip render pipeline + master.mp4 + data.json
  repliz.py                # Direct Repliz account listing, pre-signed upload & scheduling
  sidecar.py               # JSON-Lines stdin/stdout IPC server for Tauri
scripts/
  sidecar_entry.py         # PyInstaller entrypoint
  build-sidecar.ps1        # Builds larcclipper-sidecar.exe via PyInstaller
  build-single-exe.ps1     # Builds frontend + Tauri app + single-file LarcClipper Pro.exe + SHA-256
src-tauri/                 # Thin Tauri 2 Rust shell (NO duplicated FFmpeg/AI/yt-dlp Rust logic)
  src/
    lib.rs                 # App setup + command registration
    main.rs                # GUI app entrypoint
    config_store.rs        # Persisted JSON config + OS Keyring secrets
    sidecar.rs             # Spawns frozen sidecar or dev `python -m larcclipper_core.sidecar` + streaming events
    sessions.rs            # Lists local sessions & clips + Batch ZIP export + Explorer open
    bin/single_exe.rs      # Single-file self-extracting launcher for 1-EXE release
src/                       # React 19 + TypeScript + Tailwind v4 UI
docs/reference/            # Verbatim locked Cuplik prompt reference (preserved)
tests_py/                  # Pytest suite for larcclipper_core
tests/                     # Vitest suite for frontend store, i18n, exporters, prompt parity
```

---

## Code Style

- **Python (`larcclipper_core/`)**: Clean typed Python (`from __future__ import annotations`, `pathlib.Path`, `subprocess.run(..., creationflags=SUBPROCESS_FLAGS)` on Windows so no console window flashes, structured `log(msg)` callbacks, zero hardcoded user paths).
  ```python
  def resolve_managed_binary(name: str, bin_dir: Path | None = None) -> Path | None:
      target_dir = bin_dir or get_binaries_dir()
      exe = f"{name}.exe" if sys.platform == "win32" and not name.endswith(".exe") else name
      candidate = target_dir / exe
      return candidate if candidate.is_file() else None
  ```
- **Rust (`src-tauri/`)**: Keep Rust strictly thin — IPC forwarding, config/keyring persistence, dialog/shell primitives, ZIP packaging, and single-EXE extraction only.
- **TypeScript (`src/`)**: Strict `tsc --noEmit`, 100% symmetric `en.ts` / `id.ts` keys (`en` default), zero mixed languages, zero dummy/seed data, clean Dependencies labels (never "Portable").

---

## Testing Strategy

1. **Python Unit & Integration Tests (`pytest tests_py/`)**:
   - Locked Cuplik prompt byte-for-byte parity against `docs/reference/cuplik-prompts.py`.
   - Highlight JSON salvage, duration bounds, and explicit user-direction range matching.
   - SRT & JSON3 word-level parsing + silence clamping.
   - Managed binary resolver (ignores broken system `PATH` shims; requires real exit code 0 + version).
   - GPU hardware normalization (`AMD Radeon(TM) Vega 8`, `Intel(R) UHD`), virtual adapter filtering (`MuMuPlayer`), and CPU fallback logic.
   - Sidecar JSON-Lines protocol round-trip (`ping`, `probe_dependencies`, `detect_gpu`, error serialization).
   - Clip padding math, watermark/caption ASS output, and session storage persistence.
2. **Rust Unit Tests (`cargo test`)**:
   - `config_store.rs` JSON persistence & default values.
   - `sessions.rs` session/clip discovery & ZIP export.
   - Single-EXE runtime hash extraction & idempotency.
3. **Frontend Unit Tests (`npm test`)**:
   - First-run Setup Wizard boot, GPU toggle sync, i18n 100% key parity & clean `Dependencies` labels.
4. **Live End-to-End Desktop Verification**:
   - Launch the final single-file `release/LarcClipper Pro.exe` in an isolated test folder (with NO adjacent DLLs or sidecar files!) and verify via live window screenshot + sidecar ping + GPU detection (`NVIDIA GeForce GTX 1050` / `AMD Radeon Vega 8`) + Setup Wizard first-run flow.

---

## Boundaries

- **Always do**:
  - Preserve the verbatim Cuplik highlight prompt (`docs/reference/cuplik-prompts.py`) verified by automated tests in Python.
  - Keep `en` (English) as the default language with 100% symmetric `id` (Indonesian) translations.
  - Keep AI Model empty initially and load models live via **Fetch Models**.
  - Store managed dependencies in `%LOCALAPPDATA%\LarcClipperPro\bin\` (configurable in Settings → Dependencies) and never silently mark broken system `PATH` shims as Ready.
  - Never include `ytclip.org`, wallet/credits, QRIS, or Google Analytics telemetry.
  - Verify all tests, builds, and the final single `.exe` execution before claiming completion.
- **Ask first**:
  - Pushing force-updated tags or cutting a new GitHub Release version (`v0.2.0` vs updating `v0.1.0`).
  - Adding heavy Python dependencies beyond `requirements.txt` (e.g., PyTorch / Whisper Python bindings that would add >500 MB to the single `.exe`).
- **Never do**:
  - Bundle `ffmpeg`, `deno`, or `yt-dlp` inside the single `.exe` (keep them on-demand in Settings → Dependencies).
  - Leave old unused Rust video/AI/media modules lingering alongside the new Python core.
  - Commit `release/`, `build/`, `dist/`, `src-tauri/target/`, `__pycache__/`, or API keys/cookies to Git.

---

## Success Criteria

- [ ] Old workspace build junk (`src-tauri/target/`, `release/`, `dist/`) is cleaned and obsolete Rust media/AI/video modules are cleanly replaced by the thin Tauri sidecar bridge.
- [ ] All core workflows run through `larcclipper_core/` (Python): `get_subtitles`, `list_ai_models`, `find_highlights`, `download_proxy`, `process_selected_highlights` (with real MediaPipe + OpenCV active-speaker tracking, hooks, ASS captions, logo/credit watermark, and GPU + CPU fallback), `generate_social_title`, `detect_gpu`, `probe_dependencies` / `download_dependency`, and `repliz_list_accounts` / `repliz_upload`.
- [ ] First launch automatically displays the Setup Wizard and persists completion cleanly to `config.json`.
- [ ] Highlights Editor plays the real downloaded proxy video with synchronized timeline/trimmer controls.
- [ ] Settings shows clean **Dependencies** (no "Portable" text), `%LOCALAPPDATA%\LarcClipperPro\bin` default path, strict managed-only detection, and a working **GPU Acceleration** toggle matching `yt-short-clipper`.
- [ ] Final release output is **literally ONE single `.exe` file** (`release/LarcClipper Pro.exe`) that launches cleanly from an empty folder with zero external DLLs or sidecar files next to it.
- [ ] `pytest`, `npm test`, `cargo test`, `npm run build`, and single-EXE build all exit 0 with zero failures.

---

## Out of Scope (Deferred to V2.1+)

- Local Whisper speech-to-text model bundling (keeps single `.exe` free of multi-hundred-MB ML weights; users can upload `.srt` for local videos in V2.0, or add optional `whisper-cli` later).
- Windows MSIX Store installer packaging (`scripts/build-msix.ps1`).
- Automatic self-updater endpoint (`api-v2.ytclip.org` intentionally excluded).

---

## Resolved Decisions (Approved)

1. **Single `.exe` file size (~95–115 MB)**: Approved — embed the frozen Python + OpenCV + MediaPipe sidecar + app + `WebView2Loader.dll` into one standalone `LarcClipper Pro.exe` (auto-extracts once to `%LOCALAPPDATA%\LarcClipperPro\runtime\`), while `ffmpeg`, `ffprobe`, `yt-dlp`, `deno`, and `face_landmarker.task` remain on-demand in Settings → Dependencies.
2. **Release Version on GitHub**: Approved — publish as clean new release **`v0.2.0`**.
