# Locked Reference: Cuplik Highlight Prompt

File [`cuplik-prompts.py`](cuplik-prompts.py) adalah salinan **byte-identik** dari `yt_short_clipper_core/prompts.py` milik proyek **Cuplik (YT Short Clipper v2)**.

## Aturan Ketat (Tidak Boleh Diubah)

1. **`DEFAULT_HIGHLIGHT_PROMPT`, `USER_DIRECTION_BLOCK`, dan `USER_DIRECTION_REMINDER` dikunci secara struktural dan redaksional.**
   - Jangan mengubah susunan kalimat, urutan bagian, aturan format JSON, karakter kutipan (`'` vs `"`), atau daftar larangan field (`EXACTLY 6`, tanpa field `"reason"`, `virality_score` integer 1–10).
   - Semua placeholder (`{num_clips}`, `{output_language}`, `{user_direction}`, `{video_context}`, `{transcript}`, `{direction}`) harus diisi menggunakan string replacement langsung (`str.replace` di Python / `.replace()` di Rust), **bukan** formatter yang menafsirkan `{` dan `}` (karena JSON example memakai kurung kurawal tunggal).
2. **Satu-satunya variasi yang diizinkan: angka durasi.**
   - Preset **"Standar (60–120 dtk)"** harus menghasilkan prompt yang **identik byte-per-byte** dengan `cuplik-prompts.py` (`60-120 seconds` dan `Aim for 85-95 seconds`).
   - Preset durasi lain (mis. `15–45`, `30–60`, `90–180`, maksimal 3 menit) hanya mengganti angka rentang detik (`{min_sec}-{max_sec} seconds`) dan titik tengah target (`{target_min}-{target_max} seconds`), tanpa mengubah aturan lain.
   - Mode **"Auto (AI)"** memakai rentang `15-180 seconds`, dan satu baris `Aim for 85-95 seconds.` diganti dengan satu kalimat agar AI menyesuaikan durasi berdasarkan alur cerita/topik yang utuh.

## Atribusi & Lisensi Referensi

- **yt-short-clipper (Cuplik)** — MIT License © Aji Prakoso (`https://github.com/jipraks/yt-short-clipper`)
- **cheat-clip-pro** — MIT License © galihjuansaputra (`https://github.com/galihjuansaputra/cheat-clip-pro`)
