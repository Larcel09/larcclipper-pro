# LarcClipper Pro

**Standalone AI Short-Form Video Clipper Desktop Studio** built with **Tauri 2 + Rust Core (zero Python sidecar)** and **React 19 + TypeScript + Tailwind CSS v4 + Radix UI + Zustand**.

Turn long-form YouTube videos, Twitch VODs, Google Drive footage, or local recordings into ready-to-publish vertical shorts (TikTok, Instagram Reels, YouTube Shorts) with your own AI API key and local GPU-accelerated FFmpeg rendering.

---

## Key Features

- **Zero Python Sidecar & 100% Private** — Pure Rust backend (`src-tauri/`), local SQLite persistence, and OS Keyring secret storage (Windows Credential Manager / macOS Keychain / Linux Secret Service). Zero telemetry, zero hidden credit walls, zero third-party proxy endpoints.
- **Locked High-Quality Highlight Prompt Engine** — Preserves the battle-tested Cuplik highlight prompt byte-for-byte (verified via automated Rust & Vitest unit tests), supporting multi-model fallback, JSON salvage recovery, custom AI direction injection, explicit timestamp ranges, and YouTube "Most Replayed" heatmap sampling.
- **Active Speaker & Multi-Layout Reframing** — Pure Rust virtual camera smoother (EMA anti-jitter deadzone + instant scene-cut snap), manual speaker override (`A` / `B` / `Dual`), and 5 aspect ratios (`9:16`, `1:1`, `4:3`, `16:9 Letterbox`, `16:9`) across 5 reframe modes (`Active Speaker`, `Center Blur`, `Center Black`, `2-Speaker / Streamer Split`, `Corner PiP`).
- **Animated ASS Captions & Local Audio Mixing** — 7 adaptive-PlayRes animated caption presets, word-level JSON3/SRT timing, sync offset, local emoji & keyword highlighting, hook banners, watermarks, Voice Boost, BGM loop/fade-out, and Frame-0 Hook SFX.
- **GPU-Accelerated Background Render Queue** — Auto-detects `h264_nvenc`, `h264_amf`, `h264_qsv`, and `h264_videotoolbox` with `libx264` fallback; supports live progress events, instant job cancellation, Merge Compilation mode, and pure-Rust Batch ZIP export.
- **Brand Kits & Repliz Content Calendar** — Save reusable visual/audio presets and schedule directly via the official Repliz Public API using your own credentials.
- **Modern Studio UI** — 4 themes × Dark/Light mode (`Studio Graphite`, `Cuplik Evolved`, `Creator Neon`, `Light Pro`) and full bilingual `ID` / `EN` interface.

---

## Architecture

```text
├── src/                    # React 19 + TypeScript + Vite 6 + Tailwind v4 frontend
│   ├── components/         # BrandMark, FloatingPillNav, WizardHeader, QueueDrawer, Modals, Toasts
│   ├── i18n/               # Indonesian (id) & English (en) locales
│   ├── lib/                # Locked prompt engine, caption engine, exporters, defaults
│   ├── screens/            # Create, Analyzing, Highlights, Style, Render, Projects, Clips, Calendar, BrandKit, Settings, Onboarding
│   ├── services/           # Typed Tauri 2 IPC bridge (api.ts)
│   └── store/              # Zustand studio state store
├── src-tauri/              # Tauri 2 + Pure Rust Core (zero Python)
│   └── src/
│       ├── ai/             # Locked Cuplik prompts + OpenAI-compatible client & multi-model fallback
│       ├── commands/       # 28 Tauri IPC command handlers
│       ├── media/          # Binary resolver, Netscape cookies validator, yt-dlp & whisper-cli bridges
│       ├── publish/        # Direct Repliz Public API client
│       ├── storage/        # SQLite (rusqlite bundled) & OS Keyring
│       ├── subtitles/      # SRT, YouTube JSON3 word-level parser, adaptive ASS generator
│       └── video/          # GPU probe, virtual camera smoother, FFmpeg filtergraph & async renderer
├── docs/reference/         # Verbatim locked Cuplik prompt reference & attribution
└── tests/                  # Frontend Vitest suite
```

---

## Prerequisites

- **Node.js** 20+ & **npm**
- **Rust** toolchain (`rustup`, `cargo`)
- **Zero Bundled Heavy Binaries (Portable Release)**: Core media tools (`yt-dlp`, `ffmpeg` + `ffprobe`, `deno`, `whisper-cli`) are **not** bundled into the executable so release builds remain lightweight portable `.exe` binaries. Download or update them on demand directly from **Settings → Dependencies (Portable)** or **Setup Wizard Step 4** into the local `binaries/` folder next to the executable.

---

## Development & Build

```bash
# Install frontend dependencies
npm install

# Run web UI dev server (http://localhost:1420)
npm run dev

# Run full native desktop app (Tauri 2 + Rust Core)
npm run tauri:dev

# Production frontend typecheck + bundle
npm run build

# Build lightweight portable .exe (src-tauri/target/release/larcclipper-pro.exe)
npm run build:portable

# Build optional NSIS installer
npm run tauri:build
```

---

## Testing

```bash
# Frontend unit tests (Vitest)
npm test

# Rust Core unit tests (locked prompt parity, SQLite, cookies, JSON3/ASS, camera smoother, FFmpeg filtergraph, ZIP export)
cd src-tauri && cargo test
```

---

## Credits & License

Built with inspiration and MIT-licensed open-source foundations from:
- **[yt-short-clipper (Cuplik)](https://github.com/jipraks/yt-short-clipper)** by Aji Prakoso (MIT License)
- **[cheat-clip-pro](https://github.com/galihjuansaputra/cheat-clip-pro)** by galihjuansaputra (MIT License)

Licensed under the **MIT License**.
