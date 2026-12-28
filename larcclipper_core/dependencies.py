"""On-demand streaming downloader for managed external dependencies.

Downloads yt-dlp, ffmpeg + ffprobe, deno, and Google MediaPipe face_landmarker.task
into the user's configured binaries folder (%LOCALAPPDATA%\\LarcClipperPro\\bin),
verifying every installed binary before completing.
"""

from __future__ import annotations

import os
import shutil
import stat
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path
from typing import Any, Callable, Dict, Optional
from urllib.parse import urlparse

import requests

MAX_DOWNLOAD_BYTES = 1024 * 1024 * 1024  # 1 GiB safety ceiling
MAX_ARCHIVE_EXTRACT_BYTES = 1536 * 1024 * 1024  # 1.5 GiB zip/tar bomb ceiling
_TRUSTED_DEP_HOSTS = (
    "github.com",
    "objects.githubusercontent.com",
    "release-assets.githubusercontent.com",
    "storage.googleapis.com",
    "huggingface.co",
)
_TRUSTED_DEP_HOST_SUFFIXES = (
    ".githubusercontent.com",
    ".huggingface.co",
    ".hf.co",
)

from .constants import (
    APP_VERSION,
    FACE_LANDMARKER_FILENAME,
    MIN_FACE_LANDMARKER_BYTES,
    MIN_WHISPER_MODEL_BYTES,
    WHISPER_CLI_NAME,
    WHISPER_DIRNAME,
    WHISPER_MODEL_FILENAME,
    get_dependency_urls,
)
from .helpers import (
    exe_name,
    probe_all_dependencies,
    probe_binary_version,
    probe_face_landmarker,
    probe_whisper_cli,
    probe_whisper_model,
    resolve_binaries_dir,
)

ProgressFn = Callable[[str, float, str, int, int], None]
LogFn = Callable[[str], None]


def _make_executable(path: Path) -> None:
    if sys.platform != "win32":
        mode = path.stat().st_mode
        path.chmod((mode & ~stat.S_IXGRP & ~stat.S_IXOTH) | stat.S_IXUSR)


def _validate_dependency_url(url: str) -> None:
    parsed = urlparse((url or "").strip())
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "https" or not host:
        raise RuntimeError(f"Refusing insecure non-HTTPS dependency URL: {url!r}")
    if host in _TRUSTED_DEP_HOSTS or any(host.endswith(suf) for suf in _TRUSTED_DEP_HOST_SUFFIXES):
        return
    raise RuntimeError(f"Refusing untrusted dependency download host: {host!r}")


def _copy_bounded(src: Any, dst: Any, remaining_budget: int) -> int:
    """Copy stream in 256 KB chunks while enforcing a hard extracted byte ceiling."""
    written = 0
    while True:
        chunk = src.read(262_144)
        if not chunk:
            break
        written += len(chunk)
        if written > remaining_budget:
            raise RuntimeError("Archive exceeds maximum safe extracted size (possible decompression bomb).")
        dst.write(chunk)
    return written


def _download_file(
    dep_id: str,
    url: str,
    dest: Path,
    on_progress: Optional[ProgressFn] = None,
    on_log: Optional[LogFn] = None,
    timeout: tuple[float, float] = (20.0, 300.0),
) -> Path:
    _validate_dependency_url(url)
    if on_log:
        on_log(f"[{dep_id}] Downloading from {url}")
    if on_progress:
        on_progress(dep_id, 2.0, f"Connecting to download {dep_id}...", 0, 0)

    headers = {"User-Agent": f"LarcClipperPro/{APP_VERSION}"}
    with requests.get(url, stream=True, headers=headers, timeout=timeout, allow_redirects=True) as resp:
        resp.raise_for_status()
        final_url = getattr(resp, "url", "")
        if isinstance(final_url, str) and final_url.strip():
            _validate_dependency_url(final_url)
        total = int(resp.headers.get("content-length", 0) or 0)
        if total > MAX_DOWNLOAD_BYTES:
            raise RuntimeError(f"Dependency {dep_id} exceeds maximum allowed download size.")
        downloaded = 0
        last_reported_pct = -1.0

        dest.parent.mkdir(parents=True, exist_ok=True)
        with dest.open("wb") as fh:
            for chunk in resp.iter_content(chunk_size=131_072):
                if not chunk:
                    continue
                downloaded += len(chunk)
                if downloaded > MAX_DOWNLOAD_BYTES:
                    raise RuntimeError(f"Dependency {dep_id} exceeded maximum allowed download size.")
                fh.write(chunk)
                if on_progress:
                    if total > 0:
                        pct = min(88.0, (downloaded / total) * 85.0 + 3.0)
                    else:
                        pct = min(85.0, 10.0 + (downloaded / (1024 * 1024)) * 2.0)
                    if pct - last_reported_pct >= 2.0 or (total > 0 and downloaded >= total):
                        last_reported_pct = pct
                        mb_done = downloaded / (1024 * 1024)
                        mb_tot = total / (1024 * 1024)
                        msg = (
                            f"Downloading {dep_id} ({mb_done:.1f} / {mb_tot:.1f} MB)"
                            if total > 0
                            else f"Downloading {dep_id} ({mb_done:.1f} MB)"
                        )
                        on_progress(dep_id, round(pct, 1), msg, downloaded, total)

    return dest


def _extract_from_zip(archive: Path, targets: Dict[str, Path], tmp_dir: Path) -> None:
    """Extract named files (matched by basename, case-insensitive) from a zip archive."""
    wanted = {k.lower(): v for k, v in targets.items()}
    found: set[str] = set()
    budget = MAX_ARCHIVE_EXTRACT_BYTES
    with zipfile.ZipFile(archive, "r") as zf:
        for member in zf.infolist():
            if member.is_dir():
                continue
            base = Path(member.filename).name.lower()
            if base in wanted:
                staged = tmp_dir / f"staged_{base}"
                with zf.open(member, "r") as src, staged.open("wb") as dst:
                    budget -= _copy_bounded(src, dst, budget)
                _make_executable(staged)
                target_path = wanted[base]
                target_path.parent.mkdir(parents=True, exist_ok=True)
                os.replace(staged, target_path)
                found.add(base)
    missing = set(wanted.keys()) - found
    if missing:
        raise RuntimeError(f"Archive {archive.name} missing expected files: {sorted(missing)}")


def _extract_from_tar_xz(archive: Path, targets: Dict[str, Path], tmp_dir: Path) -> None:
    wanted = {k.lower(): v for k, v in targets.items()}
    found: set[str] = set()
    budget = MAX_ARCHIVE_EXTRACT_BYTES
    with tarfile.open(archive, "r:xz") as tf:
        for member in tf.getmembers():
            if not member.isfile():
                continue
            base = Path(member.name).name.lower()
            if base in wanted:
                src = tf.extractfile(member)
                if src is None:
                    continue
                staged = tmp_dir / f"staged_{base}"
                with src, staged.open("wb") as dst:
                    budget -= _copy_bounded(src, dst, budget)
                _make_executable(staged)
                target_path = wanted[base]
                target_path.parent.mkdir(parents=True, exist_ok=True)
                os.replace(staged, target_path)
                found.add(base)
    missing = set(wanted.keys()) - found
    if missing:
        raise RuntimeError(f"Archive {archive.name} missing expected files: {sorted(missing)}")


def _extract_whisper_zip(archive: Path, whisper_dir: Path, tmp_dir: Path) -> None:
    """Extract all whisper.cpp runtime executables and sibling DLLs safely into ``whisper_dir``."""
    whisper_dir.mkdir(parents=True, exist_ok=True)
    expected_cli = exe_name(WHISPER_CLI_NAME).lower()
    allowed_suffixes = {".exe", ".dll", ".so", ".dylib"}
    extracted_names: set[str] = set()
    budget = MAX_ARCHIVE_EXTRACT_BYTES

    with zipfile.ZipFile(archive, "r") as zf:
        for member in zf.infolist():
            if member.is_dir():
                continue
            base = Path(member.filename).name
            if not base or base in (".", ".."):
                continue
            low = base.lower()
            suffix = Path(base).suffix.lower()
            if suffix not in allowed_suffixes and low not in (expected_cli, WHISPER_CLI_NAME):
                continue
            staged = tmp_dir / f"staged_whisper_{base}"
            with zf.open(member, "r") as src, staged.open("wb") as dst:
                budget -= _copy_bounded(src, dst, budget)
            _make_executable(staged)
            os.replace(staged, whisper_dir / base)
            extracted_names.add(low)

    if expected_cli not in extracted_names:
        raise RuntimeError(
            f"Archive {archive.name} missing expected Whisper executable: {exe_name(WHISPER_CLI_NAME)}"
        )


def download_dependency(
    dep_id: str,
    bin_dir: Optional[str | Path] = None,
    on_progress: Optional[ProgressFn] = None,
    on_log: Optional[LogFn] = None,
) -> Dict[str, Any]:
    """Download, install, and verify one dependency (or ``all``)."""
    normalized = dep_id.strip().lower().replace("_", "-")
    if normalized == "ytdlp":
        normalized = "yt-dlp"
    if normalized in ("face-landmarker", "mediapipe-model", "facelandmarker"):
        normalized = "face_landmarker"
    if normalized in ("whisper-cli", "whispercli", "whisper-bin"):
        normalized = "whisper_cli"
    if normalized in ("whisper-model", "whispermodel", "ggml-base", "ggml-base.bin"):
        normalized = "whisper_model"

    target_dir = resolve_binaries_dir(bin_dir)

    if normalized == "all":
        results = {}
        for item in ("yt-dlp", "ffmpeg", "deno", "face_landmarker"):
            results[item] = download_dependency(
                item, target_dir, on_progress=on_progress, on_log=on_log
            )
        return {
            "id": "all",
            "results": results,
            "dependencies": probe_all_dependencies(target_dir),
        }

    if normalized == "whisper":
        results = {}
        for item in ("whisper_cli", "whisper_model"):
            results[item] = download_dependency(
                item, target_dir, on_progress=on_progress, on_log=on_log
            )
        return {
            "id": "whisper",
            "results": results,
            "dependencies": probe_all_dependencies(target_dir),
        }

    urls = get_dependency_urls()
    if normalized not in urls:
        if normalized == "whisper_cli":
            whisper_dir = target_dir / WHISPER_DIRNAME
            raise RuntimeError(
                "Automatic whisper-cli download is currently only bundled for Windows x64; "
                f"install whisper-cli manually into {whisper_dir}."
            )
        raise ValueError(f"Unknown dependency: {dep_id}")

    url = urls[normalized]
    with tempfile.TemporaryDirectory(prefix=f"larc_dep_{normalized}_", dir=str(target_dir)) as tmp:
        tmp_dir = Path(tmp)

        if normalized == "yt-dlp":
            staged = tmp_dir / exe_name("yt-dlp")
            _download_file(normalized, url, staged, on_progress=on_progress, on_log=on_log)
            _make_executable(staged)
            if on_progress:
                on_progress(normalized, 94.0, "Verifying yt-dlp binary...", 0, 0)
            dest = target_dir / exe_name("yt-dlp")
            os.replace(staged, dest)
            status = probe_binary_version("yt-dlp", dest, ["--version"])
            if not status["installed"]:
                raise RuntimeError(f"Downloaded yt-dlp failed verification: {status.get('error')}")

        elif normalized == "ffmpeg":
            archive_name = "ffmpeg.zip" if url.endswith(".zip") else "ffmpeg.tar.xz"
            archive_path = tmp_dir / archive_name
            _download_file(normalized, url, archive_path, on_progress=on_progress, on_log=on_log)
            if on_progress:
                on_progress(normalized, 90.0, "Extracting ffmpeg + ffprobe...", 0, 0)
            if on_log:
                on_log("[ffmpeg] Extracting ffmpeg and ffprobe executables...")
            targets = {
                exe_name("ffmpeg"): target_dir / exe_name("ffmpeg"),
                exe_name("ffprobe"): target_dir / exe_name("ffprobe"),
            }
            if archive_name.endswith(".zip"):
                _extract_from_zip(archive_path, targets, tmp_dir)
            else:
                _extract_from_tar_xz(archive_path, targets, tmp_dir)
            if on_progress:
                on_progress(normalized, 96.0, "Verifying ffmpeg + ffprobe...", 0, 0)
            ff_status = probe_binary_version("ffmpeg", targets[exe_name("ffmpeg")], ["-version"])
            fp_status = probe_binary_version("ffprobe", targets[exe_name("ffprobe")], ["-version"])
            if not ff_status["installed"] or not fp_status["installed"]:
                raise RuntimeError(
                    f"FFmpeg verification failed: ffmpeg={ff_status.get('error')}, "
                    f"ffprobe={fp_status.get('error')}"
                )
            status = ff_status

        elif normalized == "deno":
            archive_path = tmp_dir / "deno.zip"
            _download_file(normalized, url, archive_path, on_progress=on_progress, on_log=on_log)
            if on_progress:
                on_progress(normalized, 92.0, "Extracting deno...", 0, 0)
            target_bin = target_dir / exe_name("deno")
            _extract_from_zip(archive_path, {exe_name("deno"): target_bin}, tmp_dir)
            if on_progress:
                on_progress(normalized, 96.0, "Verifying deno...", 0, 0)
            status = probe_binary_version("deno", target_bin, ["--version"])
            if not status["installed"]:
                raise RuntimeError(f"Downloaded deno failed verification: {status.get('error')}")

        elif normalized == "face_landmarker":
            staged = tmp_dir / FACE_LANDMARKER_FILENAME
            _download_file(normalized, url, staged, on_progress=on_progress, on_log=on_log)
            if staged.stat().st_size < MIN_FACE_LANDMARKER_BYTES:
                raise RuntimeError(
                    f"Downloaded face_landmarker.task looks incomplete ({staged.stat().st_size} bytes)."
                )
            dest = target_dir / FACE_LANDMARKER_FILENAME
            os.replace(staged, dest)
            status = probe_face_landmarker(target_dir)
            if not status["installed"]:
                raise RuntimeError("face_landmarker.task verification failed after download.")

        elif normalized == "whisper_cli":
            archive_path = tmp_dir / "whisper-bin-x64.zip"
            _download_file(normalized, url, archive_path, on_progress=on_progress, on_log=on_log)
            if on_progress:
                on_progress(normalized, 90.0, "Extracting whisper-cli + runtime DLLs...", 0, 0)
            if on_log:
                on_log("[whisper_cli] Extracting whisper-cli and sibling DLLs into bin/whisper...")
            whisper_dir = target_dir / WHISPER_DIRNAME
            _extract_whisper_zip(archive_path, whisper_dir, tmp_dir)
            if on_progress:
                on_progress(normalized, 96.0, "Verifying whisper-cli...", 0, 0)
            status = probe_whisper_cli(target_dir)
            if not status["installed"]:
                raise RuntimeError(
                    f"Downloaded whisper-cli failed verification: {status.get('error')}"
                )

        elif normalized == "whisper_model":
            staged = tmp_dir / WHISPER_MODEL_FILENAME
            _download_file(
                normalized,
                url,
                staged,
                on_progress=on_progress,
                on_log=on_log,
                timeout=(20.0, 900.0),
            )
            if staged.stat().st_size < MIN_WHISPER_MODEL_BYTES:
                raise RuntimeError(
                    f"Downloaded {WHISPER_MODEL_FILENAME} looks incomplete ({staged.stat().st_size} bytes)."
                )
            whisper_dir = target_dir / WHISPER_DIRNAME
            whisper_dir.mkdir(parents=True, exist_ok=True)
            dest = whisper_dir / WHISPER_MODEL_FILENAME
            os.replace(staged, dest)
            if on_progress:
                on_progress(normalized, 96.0, "Verifying ggml-base.bin model...", 0, 0)
            status = probe_whisper_model(target_dir)
            if not status["installed"]:
                raise RuntimeError(f"{WHISPER_MODEL_FILENAME} verification failed after download.")
        else:
            raise ValueError(f"Unsupported dependency: {normalized}")

    if on_progress:
        on_progress(normalized, 100.0, f"{normalized} ready ({status.get('version')})", 0, 0)
    if on_log:
        on_log(f"[{normalized}] Installed successfully: {status.get('version')}")

    return {
        "id": normalized,
        "status": status,
        "dependencies": probe_all_dependencies(target_dir),
    }
