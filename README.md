<div align="center">
  <img src="public/app-icon.svg" alt="LarcClipper Pro" width="68" height="68" />
  <h1>LarcClipper Pro</h1>
  <p><strong>Standalone AI Short-Form Video Clipper Studio</strong></p>
  <p>
    <img src="https://img.shields.io/badge/version-v0.1.0-6246EA?style=flat-square" alt="Version v0.1.0" />
    <img src="https://img.shields.io/badge/Tauri%202-Rust%20Core-F97316?style=flat-square" alt="Tauri 2 + Rust Core" />
    <img src="https://img.shields.io/badge/React%2019-TypeScript-38BDF8?style=flat-square" alt="React 19 + TypeScript" />
    <img src="https://img.shields.io/badge/Python%20Sidecar-Zero-22C55E?style=flat-square" alt="Zero Python Sidecar" />
    <img src="https://img.shields.io/badge/license-MIT-94A3B8?style=flat-square" alt="MIT License" />
  </p>
</div>

Turn long-form YouTube videos, Twitch VODs, Google Drive footage, or local recordings into ready-to-post vertical shorts (TikTok, Instagram Reels, YouTube Shorts) — powered by your own AI API key and local GPU-accelerated rendering, with **zero Python sidecar**, **zero telemetry**, and **zero bundled bloat**.

---

## Key Features

- **Portable & Lightweight (~10 MB `.exe`)** — Pure Rust backend via Tauri 2. Heavy tools (`yt-dlp`, `ffmpeg`/`ffprobe`, `deno`, `whisper-cli`) are downloaded and updated on demand directly inside the app into a portable `binaries/` folder.
- **Bring Your Own AI Key** — Works with Gemini, OpenAI, OpenRouter, Groq, local Ollama, or any OpenAI-compatible API. Fetch available models live and store credentials securely in your OS Keyring.
- **Proven Highlight Prompt Engine** — Preserves the mature Cuplik highlight prompt verbatim (verified by automated tests) with multi-model fallback, JSON salvage parsing, custom AI direction, and YouTube *Most Replayed* heatmap sampling.
- **Smart Reframing & Animated Captions** — 5 aspect ratios (`9:16`, `1:1`, `4:3`, `16:9 Letterbox`, `16:9`), 5 reframe modes (Active Speaker, Center Blur, Center Black, 2-Speaker Split, Corner PiP), 7 animated ASS caption presets, local emoji/keyword highlights, hook banners, watermarks, BGM, and SFX mixing.
- **GPU-Accelerated Background Queue** — Auto-detects NVENC, AMF, QuickSync, and VideoToolbox (with `libx264` fallback), plus Merge Compilation mode and pure-Rust Batch `.zip` export.
- **Brand Kits, Repliz Calendar & Bilingual UI** — Reusable style kits, direct Repliz scheduling, 4 themes × Dark/Light mode, and instant `EN` / `ID` language switching (English default).

---

## Quick Start (Portable Windows Release)

1. Download **`LarcClipper-Pro-v0.1.0-windows-x64-portable.zip`** from [Releases](../../releases) and extract it to any writable folder.
2. Launch **`LarcClipper Pro.exe`** (Windows 10/11 with WebView2 Runtime).
3. Open **Setup Wizard** or **Settings**:
   - **AI Providers**: Enter your API key, click **Fetch Models**, and choose a model.
   - **Dependencies (Portable)**: Click **Download / Update All** to install `yt-dlp`, `ffmpeg`, `deno`, and `whisper-cli` into `./binaries/`.
   - **YouTube & Cookies** *(optional)*: Upload `cookies.txt` to unlock 1080p YouTube streams.

---

## Development & Build from Source

**Prerequisites:** Node.js 20+, Rust (`rustup` / `cargo`)

```bash
# Install dependencies
npm install

# Run frontend dev server (http://localhost:1420)
npm run dev

# Run native desktop app in dev mode
npm run tauri:dev

# Run all unit tests (Frontend + Rust Core)
npm test
cd src-tauri && cargo test

# Build lightweight portable release executable
npm run build:portable
```

The standalone release binary is generated at `src-tauri/target/release/larcclipper-pro.exe`.

---

## Repository Layout

```text
src/               React 19 + TypeScript + Tailwind v4 + Radix UI + Zustand frontend
src-tauri/         Tauri 2 + Pure Rust Core (AI, SQLite, Keyring, FFmpeg, ASS, Downloader)
docs/reference/    Verbatim locked Cuplik highlight prompt reference
tests/             Frontend Vitest test suite (prompts, captions, exporters, store, i18n)
```

---

## Credits & License

Built with inspiration from MIT-licensed open-source projects:
- **[yt-short-clipper (Cuplik)](https://github.com/jipraks/yt-short-clipper)** by Aji Prakoso
- **[cheat-clip-pro](https://github.com/galihjuansaputra/cheat-clip-pro)** by galihjuansaputra

Released under the [MIT License](LICENSE).
