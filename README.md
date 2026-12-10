<div align="center">
  <img src="public/app-icon.svg" alt="LarcClipper Pro" width="68" height="68" />
  <h1>LarcClipper Pro</h1>
  <p><strong>AI-Powered Desktop Video Clipper for Vertical Shorts</strong></p>
  <p>
    <img src="https://img.shields.io/badge/version-v0.5.5-6246EA?style=flat-square" alt="Version v0.5.5" />
    <img src="https://img.shields.io/badge/platform-Windows%20Single%20EXE-F97316?style=flat-square" alt="Windows Single EXE" />
    <img src="https://img.shields.io/badge/core-Python%20MediaPipe%20%2B%20OpenCV-10B981?style=flat-square" alt="Python MediaPipe + OpenCV Core" />
    <img src="https://img.shields.io/badge/AI-Bring%20Your%20Own%20Key-38BDF8?style=flat-square" alt="Bring Your Own AI Key" />
    <img src="https://img.shields.io/badge/license-MIT-94A3B8?style=flat-square" alt="MIT License" />
  </p>
</div>

Turn long-form YouTube videos, Twitch VODs, Google Drive footage, or local recordings into ready-to-post vertical shorts (TikTok, Instagram Reels, YouTube Shorts) with AI highlight detection, **MediaPipe FaceLandmarker active-speaker tracking**, playable 480p proxy preview, animated word-level captions, and GPU-accelerated rendering — delivered as **one standalone Windows `.exe`** with **zero telemetry** and **zero hidden credit walls**.

---

## What's New in v0.5.5

- **Free YouTube Studio Browser Automation (Replaces Repliz & BYO S3/R2)** — Publish and schedule Shorts directly through YouTube Studio using **Playwright** driving your system-installed **Microsoft Edge** or **Google Chrome** — zero paid Repliz subscriptions, zero S3/R2 cloud buckets, and zero bundled 200 MB Chromium binary.
- **Isolated Multi-Channel Profiles & Two-Step Login** — Connect multiple YouTube channels (including Brand Accounts) from **Settings → YouTube** in dedicated `%LOCALAPPDATA%\LarcClipperPro\youtube_profiles\` profiles, with one-click **Set Default** / **Disconnect** and native sign-in without automation flags.
- **Direct Upload Now & Scheduled Calendar Publishing** — Publish or schedule clips from **Clips** or the **Calendar** to a selected target channel with live step-by-step upload progress, Shorts-friendly defaults (`Not made for kids`), persisted YouTube URL badges, and customizable default schedule time/visibility.
- **Safe Interactive 2FA & YPP Ad Suitability Pauses** — Automatically pauses for creator input when Google requests sign-in/2FA verification (`waiting_user_auth`) or when YPP Monetization / Ad Suitability self-certification blocks Next (`waiting_user_action`), resuming seamlessly once advanced.
- **Clean Config Migration** — Existing `v0.4.x` and `v0.5.0` `config.json` files with legacy Repliz or S3 fields load cleanly without error, while all Repliz/S3 keyring secrets and API endpoints are completely removed.

### Highlights from v0.5.0

- **In-App Single-EXE Auto-Updater** — Checks GitHub Releases automatically on startup (or manually from **Settings → About**), verifies SHA-256 checksums and SFX payload integrity fail-closed, and atomically self-replaces the standalone `.exe` in place (with automatic `.old` cleanup on next launch and safe Downloads fallback when running from read-only folders).
- **Caption Resize (`40–110 px`)** — Full continuous font-size control in Style Studio with proportional live preview matching rendered ASS output.
- **Hook Resize (`60–150%`) & Drag Reposition** — Resize and reposition the hook banner anywhere on the frame (`X: 10–90%`, `Y: 4–85%`) via sliders or direct drag in the live preview, backed by tight-cropped hook overlays and frame-clamped FFmpeg compositing.
- **Bundled Hook Intro SFX** — 7 royalty-free synthesized stereo 48 kHz WAV effects (`whoosh`, `pop`, `ding`, `boom`, `swoosh`, `shutter`, `sparkle`) plus custom audio file support and instant in-studio preview.
- **Hook Text-to-Speech (TTS) with Freeze-Frame Sync** — Generate hook voiceovers with free **Microsoft Edge Neural TTS** (`edge-tts`) or optional **ElevenLabs** (API key stored securely in OS Keyring with strict origin guard); automatically freezes the opening video frame while delaying main audio, captions, and timed hook duration so narration never collides with clip speech.
- **AI Provider UI Polish** — Added loading spinner feedback and double-submit protection on **Test Connection** in both the Setup Wizard and Settings.

### Highlights from v0.4.1

- **Multi-Scale Streamer Facecam Detection & Centered Framing** — Upgraded `detect_streamer_facecam` with 8 overlapping `32% × 44%` perimeter tiles + temporal stability clustering so compact corner/side webcams are reliably detected even over 3D game characters, paired with symmetric edge-aware top-panel framing and dead-centered bottom gameplay (`0px` horizontal bias).
- **True `Auto (AI)` Clip Count** — Fixed `Clip Count: Auto (AI)` so it instructs the AI to automatically choose the optimal number of strong clips (`1–20`) without weak filler instead of hardcoding `5`.
- **Simplified GPU Acceleration Card & 6-Mode Polish** — Streamlined Settings -> GPU Acceleration into a clean 2-row toggle card, added proportional PiP scaling across non-9:16 ratios, fixed landscape `Original (16:9)` hook banner font sizing, and hardened OpenCV Haar fallback on OpenCV 5.

### Highlights from v0.4.0

- **Instant Proxy Preview & Fast Reopen** — Fixed 480p proxy auto-mounting on completion, added `<50ms` native Rust project reopen with lazy sidecar imports, 60fps word-synced preview captions, and cleaned up Clips Library cards.
- **FaceBlendshapes Active-Speaker & Auto Streamer Split** — Upgraded MediaPipe tracking with FaceBlendshapes mouth-activity scoring, hysteresis/interpolation, automatic dual-host split-screen, zero-config Streamer Split facecam detection (42/58 top-cam/gameplay layout), and audited all 6 reframe modes.
- **Bundled OFL Fonts, Zero-Overflow Captions & Redesigned Hooks** — Shipped 5 SIL OFL fonts (`Plus Jakarta Sans`, `Montserrat`, `Anton`, `Bebas Neue`, `Inter`), 8 animated/multi-layer caption styles (including Submagic pill & neon bloom) with width-budget wrapping and exact vertical positioning, plus 6 2x-supersampled hook styles with smooth fade transitions.
- **Smarter AI, Persistence & Style Studio Cache** — Added over-request duration filtering, adaptive temperature, direction sanitizer, optional caption translation, 15 output languages, atomic trim auto-save, `config.backup.json` corrupt recovery, AppData brand kits, and smart render fingerprint caching.
- **Offline Whisper, FFmpeg 8.1.2 GnuTLS & BYO S3/R2 Scheduling** — Added optional on-demand `whisper-cli` offline transcription for local/subtitle-free videos, switched Windows FFmpeg to GyanD 8.1.2 GnuTLS + `avc1` fallback downloading, and added zero-dependency S3/R2 SigV4 uploads for 1-click Repliz & Calendar scheduling.

---

## Quick Start (Single-File Windows Release)

1. Download **`LarcClipper-Pro-v0.5.5-windows-x64.exe`** from [Releases](../../releases).
2. Double-click the `.exe` directly (Windows 10/11 with WebView2 Runtime — no installer or Python required).
3. Follow the automatic **Setup Wizard** (or open **Settings**):
   - **AI Providers**: Enter your API key (Gemini, OpenAI, OpenRouter, Groq, Ollama, or custom OpenAI-compatible URL), click **Fetch Models**, and choose a model.
   - **Dependencies**: Click **Download / Update All** to install `yt-dlp`, `ffmpeg + ffprobe`, `deno`, and `MediaPipe Face Landmarker` into the `bin` folder beside the `.exe`.
   - **YouTube Studio & Cookies** *(optional)*: Connect your YouTube channel in **Settings → YouTube** using system Edge/Chrome for direct free publishing, or upload Netscape `cookies.txt` to unlock 1080p YouTube downloads.

---

## Development & Build from Source

**Prerequisites:** Python 3.11+, Node.js 20+, Rust (`rustup` / `cargo`)

```powershell
# Install Python & frontend dependencies
python -m pip install -r requirements.txt
npm install

# Run all automated test suites (Python + Frontend + Rust shell + Launcher)
python -m pytest tests_py -v
npm test
cargo test --manifest-path src-tauri/Cargo.toml --lib
cargo test --manifest-path launcher/Cargo.toml

# Run native desktop app in dev mode (uses live Python sidecar)
npm run tauri:dev

# Build frozen Python sidecar + final single-file Windows executable
npm run build:single-exe
```

The standalone release executable and checksums are generated at `release/LarcClipper-Pro-v0.5.5-windows-x64.exe` and `release/SHA256SUMS.txt`.

---

## Repository Layout

```text
larcclipper_core/  Python core engine (MediaPipe active-speaker, OpenCV, FFmpeg, ASS captions, PIL hooks, SFX, Edge/ElevenLabs TTS, OpenAI AI, Playwright YouTube Studio automation, JSON-Lines sidecar)
src-tauri/         Thin Tauri 2 Rust shell (windowing, dialogs, config.json, OS Keyring, native GitHub Releases updater, streaming sidecar bridge, ZIP export)
launcher/          Zero-DLL self-extracting SFX Rust launcher for single-file Windows .exe delivery & atomic self-update cleanup
src/               React 19 + TypeScript + Tailwind v4 + Radix UI + Zustand studio frontend (EN default + ID)
packaging/         PyInstaller spec (bundling Playwright driver & MediaPipe hook) for frozen sidecar builds
scripts/           Automated PowerShell build scripts (build-sidecar.ps1, build-single-exe.ps1)
tests_py/          Pytest suite for larcclipper_core
tests/             Vitest suite for frontend store, i18n, prompts, captions & exporters
```

---

## License

Released under the [MIT License](LICENSE).
