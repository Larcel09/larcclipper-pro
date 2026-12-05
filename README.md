<div align="center">
  <img src="public/app-icon.svg" alt="LarcClipper Pro" width="68" height="68" />
  <h1>LarcClipper Pro</h1>
  <p><strong>AI-Powered Desktop Video Clipper for Vertical Shorts</strong></p>
  <p>
    <img src="https://img.shields.io/badge/version-v0.3.8-6246EA?style=flat-square" alt="Version v0.3.8" />
    <img src="https://img.shields.io/badge/platform-Windows%20Single%20EXE-F97316?style=flat-square" alt="Windows Single EXE" />
    <img src="https://img.shields.io/badge/core-Python%20MediaPipe%20%2B%20OpenCV-10B981?style=flat-square" alt="Python MediaPipe + OpenCV Core" />
    <img src="https://img.shields.io/badge/AI-Bring%20Your%20Own%20Key-38BDF8?style=flat-square" alt="Bring Your Own AI Key" />
    <img src="https://img.shields.io/badge/license-MIT-94A3B8?style=flat-square" alt="MIT License" />
  </p>
</div>

Turn long-form YouTube videos, Twitch VODs, Google Drive footage, or local recordings into ready-to-post vertical shorts (TikTok, Instagram Reels, YouTube Shorts) with AI highlight detection, **MediaPipe FaceLandmarker active-speaker tracking**, playable 480p proxy preview, animated word-level captions, and GPU-accelerated rendering — delivered as **one standalone Windows `.exe`** with **zero telemetry** and **zero hidden credit walls**.

---

## What's New in v0.3.8

- **Improved GPU Hardware Encoding (NVENC / AMF / QuickSync)** — Switched managed FFmpeg to the stable `n8.1` release branch for broad NVIDIA NVENC compatibility, with dynamic per-machine GPU detection and automatic CPU (`libx264`) fallback.
- **Audio Mixing, Compilation Merge & Job Cancellation** — Added FFmpeg BGM/SFX/voice-boost mixing, multi-clip compilation merge (`master.mp4`), local `.srt`/`.vtt` auto-discovery, and real background job cancellation with Windows Job Object cleanup.
- **Fixed `bin` Dependencies Folder & Frozen MediaPipe Fix** — Managed tools (`yt-dlp`, `ffmpeg + ffprobe`, `deno`, `face_landmarker.task`) stay neatly in the `bin` folder next to the `.exe`, with verified frozen MediaPipe active-speaker tracking.
- **UI Polish & Security Hardening** — Uniform typography across all 4 themes with smooth transitions, cleaned up Settings & About screens, strict Tauri CSP/asset scoping, and hardened OS Keyring secret handling.

---

## Quick Start (Single-File Windows Release)

1. Download **`LarcClipper-Pro-v0.3.8-windows-x64.exe`** from [Releases](../../releases).
2. Double-click the `.exe` directly (Windows 10/11 with WebView2 Runtime — no installer or Python required).
3. Follow the automatic **Setup Wizard** (or open **Settings**):
   - **AI Providers**: Enter your API key (Gemini, OpenAI, OpenRouter, Groq, Ollama, or custom OpenAI-compatible URL), click **Fetch Models**, and choose a model.
   - **Dependencies**: Click **Download / Update All** to install `yt-dlp`, `ffmpeg + ffprobe`, `deno`, and `MediaPipe Face Landmarker` into the `bin` folder beside the `.exe`.
   - **YouTube & Cookies** *(optional)*: Upload Netscape `cookies.txt` to unlock 1080p YouTube streams.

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

The standalone release executable and checksums are generated at `release/LarcClipper-Pro-v0.3.8-windows-x64.exe` and `release/SHA256SUMS.txt`.

---

## Repository Layout

```text
larcclipper_core/  Python core engine (MediaPipe active-speaker, OpenCV, FFmpeg, ASS captions, PIL hooks, OpenAI AI, Repliz, JSON-Lines sidecar)
src-tauri/         Thin Tauri 2 Rust shell (windowing, dialogs, config.json, OS Keyring, streaming sidecar bridge, ZIP export)
launcher/          Zero-DLL self-extracting SFX Rust launcher for single-file Windows .exe delivery
src/               React 19 + TypeScript + Tailwind v4 + Radix UI + Zustand studio frontend (EN default + ID)
packaging/         PyInstaller spec & MediaPipe hook for frozen sidecar builds
scripts/           Automated PowerShell build scripts (build-sidecar.ps1, build-single-exe.ps1)
docs/reference/    Locked production highlight prompt reference
tests_py/          Pytest suite for larcclipper_core
tests/             Vitest suite for frontend store, i18n, prompts, captions & exporters
```

---

## License

Released under the [MIT License](LICENSE).
