<div align="center">
  <img src="public/app-icon.svg" alt="LarcClipper Pro" width="68" height="68" />
  <h1>LarcClipper Pro</h1>
  <p><strong>Local-first AI video clipper for turning long-form videos into vertical Shorts.</strong></p>
  <p>
    <a href="https://github.com/Larcel09/larcclipper-pro/releases/latest">
      <img src="https://img.shields.io/github/v/release/Larcel09/larcclipper-pro?style=flat-square&color=6246EA&label=release" alt="Latest Release" />
    </a>
    <img src="https://img.shields.io/badge/platform-Windows%20x64-F97316?style=flat-square" alt="Windows x64" />
    <img src="https://img.shields.io/badge/AI-Bring%20Your%20Own%20Key-38BDF8?style=flat-square" alt="Bring Your Own AI Key" />
    <a href="LICENSE">
      <img src="https://img.shields.io/badge/license-MIT-94A3B8?style=flat-square" alt="MIT License" />
    </a>
  </p>
  <p>
    <a href="https://github.com/Larcel09/larcclipper-pro/releases/latest">Download Latest Release</a> ·
    <a href="https://github.com/Larcel09/larcclipper-pro/releases">Release Notes</a> ·
    <a href="#screenshots">Screenshots</a> ·
    <a href="#quick-start">Quick Start</a> ·
    <a href="#build-from-source">Build from Source</a>
  </p>
  <br />
  <img src="assets/screenshots/01-create-studio.png" alt="LarcClipper Pro — Create Studio" width="100%" />
</div>

---

LarcClipper Pro turns YouTube videos, Twitch VODs, Google Drive footage, and local recordings into ready-to-post vertical clips for YouTube Shorts, TikTok, and Instagram Reels. It ships as a **single portable Windows `.exe`** with local processing, **zero telemetry**, and **no subscriptions or credit walls**.

## Features

- **AI Highlight Discovery** — Detects high-retention clips using your own API key (Gemini, OpenAI, OpenRouter, Groq, Ollama, or any OpenAI-compatible endpoint), with optional offline `whisper-cli` transcription for local or subtitle-free videos.
- **Smart Reframing & Active-Speaker Tracking** — MediaPipe FaceLandmarker + FaceBlendshapes tracking, dual-host split-screen, automatic Streamer Split facecam framing, 6 aspect/reframe modes, playable 480p proxy preview, and GPU-accelerated FFmpeg rendering.
- **Style Studio (Captions, Hooks, SFX & TTS)** — Word-synced animated captions (5 bundled OFL fonts, 8 styles, `40–110 px` sizing), resizable & draggable hook banners (`60–150%`), 7 bundled intro SFX + custom audio, and Hook TTS via free **Microsoft Edge Neural TTS** or optional **ElevenLabs** with automatic freeze-frame sync.
- **Free YouTube Studio Publishing & Scheduling** — Upload or schedule clips directly to multiple YouTube channels (including Brand Accounts) via isolated **Google Chrome** profiles, with safe interactive pauses for 2FA and YPP Ad Suitability checks.
- **Built-in Auto-Updater & Local-First Privacy** — Checks GitHub Releases automatically, verifies SHA-256 checksums, and self-updates the standalone `.exe` in place. Secrets are stored in the Windows OS Keyring.

## Screenshots

<table>
  <tr>
    <td align="center" width="50%">
      <img src="assets/screenshots/02-highlights-editor.png" alt="Highlights Editor" width="100%" /><br />
      <sub><strong>Highlights Editor</strong> — AI virality scoring, interactive trim timeline, waveform heatmap, and word-synced preview</sub>
    </td>
    <td align="center" width="50%">
      <img src="assets/screenshots/03-style-studio.png" alt="Style Studio" width="100%" /><br />
      <sub><strong>Style Studio</strong> — 9:16 active-speaker framing, animated captions, draggable hook banners, intro SFX, and Hook TTS</sub>
    </td>
  </tr>
  <tr>
    <td colspan="2" align="center">
      <img src="assets/screenshots/04-youtube-calendar.png" alt="YouTube Publishing Calendar" width="100%" /><br />
      <sub><strong>YouTube Publishing Calendar</strong> — Drag-and-drop multi-channel scheduling directly to YouTube Studio via Chrome</sub>
    </td>
  </tr>
</table>

## Quick Start

**Requirements:** Windows 10/11 (x64) with WebView2 Runtime. **Google Chrome** is only required if you use YouTube Studio publishing.

1. Download **`LarcClipper-Pro-v0.5.6-windows-x64.exe`** from [GitHub Releases](https://github.com/Larcel09/larcclipper-pro/releases/latest).
2. Double-click the `.exe` to launch — no installer or Python setup required.
3. Complete the **Setup Wizard**:
   - **AI Provider** — Add your API key, click **Test Connection**, fetch models, and pick a default model.
   - **Dependencies** — Click **Download / Update All** to install `yt-dlp`, `ffmpeg/ffprobe`, `deno`, and MediaPipe models into the adjacent `bin/` folder.
   - **YouTube Studio** *(optional)* — Connect one or more channels in **Settings → YouTube Studio** via Chrome to publish or schedule directly.

## Build from Source

**Prerequisites:** Python 3.11+, Node.js 20+, Rust (`rustup` / `cargo`)

```powershell
# Install dependencies
python -m pip install -r requirements.txt
npm install

# Run test suites (Python, Frontend, Rust app & launcher)
python -m pytest tests_py -q
npm run typecheck
npm test
cargo test --manifest-path src-tauri/Cargo.toml --lib
cargo test --manifest-path launcher/Cargo.toml

# Run in development mode
npm run tauri:dev

# Build single-file Windows release executable
npm run build:single-exe
```

Release artifacts (`LarcClipper-Pro-v0.5.6-windows-x64.exe` and `SHA256SUMS.txt`) are generated in `release/`.

## Project Structure

```text
src/               React 19 + TypeScript + Tailwind v4 + Zustand UI (EN / ID)
src-tauri/         Tauri 2 Rust shell (config, OS Keyring, auto-updater, sidecar bridge)
launcher/          Self-extracting Rust SFX launcher for single-file .exe delivery
larcclipper_core/  Python core (MediaPipe, OpenCV, FFmpeg, captions, hooks, TTS, Playwright YouTube)
packaging/         PyInstaller spec for frozen sidecar builds
scripts/           PowerShell build automation (sidecar & single-exe)
tests/             Frontend Vitest suite
tests_py/          Python Pytest suite
```

## License

Released under the [MIT License](LICENSE). Full version history is available on [GitHub Releases](https://github.com/Larcel09/larcclipper-pro/releases).
