"""Managed binary resolution, hidden subprocess helpers, and timestamp utilities.

IMPORTANT: Managed binary resolution intentionally checks ONLY the configured
LarcClipper Pro binaries directory (default: %LOCALAPPDATA%\\LarcClipperPro\\bin).
It NEVER falls back to arbitrary system PATH shims (e.g. broken Python Scripts
yt-dlp stubs) so dependency status is always honest and portable across PCs.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import ipaddress
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence
from urllib.parse import urlparse

from .constants import (
    FACE_LANDMARKER_FILENAME,
    MIN_FACE_LANDMARKER_BYTES,
    MIN_WHISPER_MODEL_BYTES,
    SUBPROCESS_FLAGS,
    WHISPER_CLI_NAME,
    WHISPER_DIRNAME,
    WHISPER_MODEL_FILENAME,
    get_default_binaries_dir,
)


def exe_name(binary: str) -> str:
    """Append .exe on Windows unless already present."""
    if sys.platform == "win32" and not binary.lower().endswith(".exe"):
        return f"{binary}.exe"
    return binary


def resolve_binaries_dir(bin_dir: Optional[str | Path] = None) -> Path:
    """Resolve and ensure the target managed binaries folder exists."""
    if bin_dir is not None and str(bin_dir).strip():
        target = Path(str(bin_dir).strip()).expanduser()
        target.mkdir(parents=True, exist_ok=True)
        return target
    return get_default_binaries_dir()


def resolve_managed_binary(
    name: str,
    bin_dir: Optional[str | Path] = None,
) -> Optional[Path]:
    """Locate a managed executable strictly inside ``bin_dir`` (no PATH lookup)."""
    target_dir = resolve_binaries_dir(bin_dir)
    candidate = target_dir / exe_name(name)
    if candidate.is_file():
        return candidate
    return None


def resolve_face_landmarker_model(
    bin_dir: Optional[str | Path] = None,
) -> Optional[Path]:
    """Locate ``face_landmarker.task`` strictly inside ``bin_dir``."""
    target_dir = resolve_binaries_dir(bin_dir)
    for candidate in (
        target_dir / FACE_LANDMARKER_FILENAME,
        target_dir / "models" / FACE_LANDMARKER_FILENAME,
    ):
        if candidate.is_file() and candidate.stat().st_size >= MIN_FACE_LANDMARKER_BYTES:
            return candidate
    return None


def resolve_whisper_cli(
    bin_dir: Optional[str | Path] = None,
) -> Optional[Path]:
    """Locate optional ``whisper-cli`` strictly inside ``<bin_dir>/whisper/``."""
    target_dir = resolve_binaries_dir(bin_dir)
    candidate = target_dir / WHISPER_DIRNAME / exe_name(WHISPER_CLI_NAME)
    if candidate.is_file():
        return candidate
    return None


def resolve_whisper_model(
    bin_dir: Optional[str | Path] = None,
) -> Optional[Path]:
    """Locate optional ``ggml-base.bin`` strictly inside ``<bin_dir>/whisper/``."""
    target_dir = resolve_binaries_dir(bin_dir)
    for candidate in (
        target_dir / WHISPER_DIRNAME / WHISPER_MODEL_FILENAME,
        target_dir / WHISPER_MODEL_FILENAME,
        target_dir / "models" / WHISPER_MODEL_FILENAME,
    ):
        if candidate.is_file() and candidate.stat().st_size >= MIN_WHISPER_MODEL_BYTES:
            return candidate
    return None


def run_hidden(
    cmd: Sequence[str],
    *,
    cwd: Optional[str | Path] = None,
    timeout: Optional[float] = None,
    env: Optional[Dict[str, str]] = None,
    capture_output: bool = True,
) -> subprocess.CompletedProcess[str]:
    """Run a subprocess with hidden console window on Windows and UTF-8 decoding."""
    merged_env = os.environ.copy()
    if env:
        merged_env.update(env)
    merged_env.setdefault("PYTHONIOENCODING", "utf-8")

    return subprocess.run(
        list(cmd),
        cwd=str(cwd) if cwd is not None else None,
        timeout=timeout,
        env=merged_env,
        capture_output=capture_output,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=SUBPROCESS_FLAGS,
    )


def _extract_version_line(name: str, output: str) -> Optional[str]:
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    if not lines:
        return None
    first = lines[0]
    lower = name.lower()
    if lower in ("ffmpeg", "ffprobe"):
        m = re.search(r"version\s+([^\s]+)", first, re.IGNORECASE)
        return m.group(1) if m else first[:80]
    if lower == "deno":
        m = re.search(r"deno\s+([^\s]+)", first, re.IGNORECASE)
        return m.group(1) if m else first[:80]
    if lower in ("whisper_cli", "whisper-cli"):
        m = re.search(r"whisper\.cpp\s*(?:version[:\s]+)?([^\s,]+)", output, re.IGNORECASE)
        if m:
            return m.group(1)[:80]
        if "usage:" in output.lower():
            return "whisper-cli"
        return first[:80]
    return first[:80]


def probe_binary_version(
    name: str,
    binary_path: Optional[Path],
    version_args: Sequence[str],
    timeout: float = 12.0,
) -> Dict[str, Any]:
    """Verify a managed binary actually executes (exit code 0 + non-empty version)."""
    if binary_path is None or not binary_path.is_file():
        return {
            "id": name,
            "installed": False,
            "path": None,
            "version": None,
            "source": "missing",
            "error": None,
        }

    try:
        proc = run_hidden([str(binary_path), *version_args], timeout=timeout)
        combined = f"{proc.stdout or ''}\n{proc.stderr or ''}".strip()
        version = _extract_version_line(name, combined)
        if proc.returncode == 0 and version:
            return {
                "id": name,
                "installed": True,
                "path": str(binary_path),
                "version": version,
                "source": "managed",
                "error": None,
            }
        err = combined[:200] if combined else f"Exited with code {proc.returncode}"
        return {
            "id": name,
            "installed": False,
            "path": str(binary_path),
            "version": None,
            "source": "broken",
            "error": err,
        }
    except Exception as exc:
        return {
            "id": name,
            "installed": False,
            "path": str(binary_path),
            "version": None,
            "source": "broken",
            "error": str(exc)[:200],
        }


def probe_face_landmarker(bin_dir: Optional[str | Path] = None) -> Dict[str, Any]:
    """Verify MediaPipe FaceLandmarker model file exists and meets minimum size."""
    target_dir = resolve_binaries_dir(bin_dir)
    path = resolve_face_landmarker_model(target_dir)
    if path is None:
        return {
            "id": "face_landmarker",
            "installed": False,
            "path": None,
            "version": None,
            "size_bytes": 0,
            "source": "missing",
            "error": None,
        }
    size = path.stat().st_size
    size_mb = size / (1024 * 1024)
    return {
        "id": "face_landmarker",
        "installed": True,
        "path": str(path),
        "version": f"float16 ({size_mb:.1f} MB)",
        "size_bytes": size,
        "source": "managed",
        "error": None,
    }


def probe_whisper_cli(
    bin_dir: Optional[str | Path] = None,
    timeout: float = 12.0,
) -> Dict[str, Any]:
    """Verify optional ``whisper-cli`` executes with sibling DLLs in ``bin/whisper``."""
    target_dir = resolve_binaries_dir(bin_dir)
    cli_path = resolve_whisper_cli(target_dir)
    if cli_path is None:
        return {
            "id": "whisper_cli",
            "installed": False,
            "path": None,
            "version": None,
            "source": "missing",
            "error": None,
        }

    whisper_dir = cli_path.parent
    probe_env = os.environ.copy()
    existing_path = probe_env.get("PATH", "")
    probe_env["PATH"] = (
        f"{whisper_dir}{os.pathsep}{existing_path}" if existing_path else str(whisper_dir)
    )

    last_err = "Failed to execute whisper-cli"
    for flag in ("--version", "--help"):
        try:
            proc = run_hidden(
                [str(cli_path), flag],
                cwd=whisper_dir,
                env=probe_env,
                timeout=timeout,
            )
            combined = f"{proc.stdout or ''}\n{proc.stderr or ''}".strip()
            version = _extract_version_line("whisper_cli", combined)
            if proc.returncode == 0 and version:
                return {
                    "id": "whisper_cli",
                    "installed": True,
                    "path": str(cli_path),
                    "version": version,
                    "source": "managed",
                    "error": None,
                }
            last_err = combined[:200] if combined else f"Exited with code {proc.returncode}"
        except Exception as exc:
            last_err = str(exc)[:200]

    return {
        "id": "whisper_cli",
        "installed": False,
        "path": str(cli_path),
        "version": None,
        "source": "broken",
        "error": last_err,
    }


def probe_whisper_model(bin_dir: Optional[str | Path] = None) -> Dict[str, Any]:
    """Verify optional ``ggml-base.bin`` Whisper model exists and meets minimum size."""
    target_dir = resolve_binaries_dir(bin_dir)
    path = resolve_whisper_model(target_dir)
    if path is None:
        return {
            "id": "whisper_model",
            "installed": False,
            "path": None,
            "version": None,
            "size_bytes": 0,
            "source": "missing",
            "error": None,
        }
    size = path.stat().st_size
    size_mb = size / (1024 * 1024)
    return {
        "id": "whisper_model",
        "installed": True,
        "path": str(path),
        "version": f"ggml-base ({size_mb:.1f} MB)",
        "size_bytes": size,
        "source": "managed",
        "error": None,
    }


def probe_all_dependencies(bin_dir: Optional[str | Path] = None) -> Dict[str, Any]:
    """Probe all managed external dependencies strictly inside ``bin_dir`` (in parallel)."""
    target_dir = resolve_binaries_dir(bin_dir)

    with ThreadPoolExecutor(max_workers=5) as pool:
        f_ytdlp = pool.submit(
            probe_binary_version,
            "yt-dlp",
            resolve_managed_binary("yt-dlp", target_dir),
            ["--version"],
        )
        f_ffmpeg = pool.submit(
            probe_binary_version,
            "ffmpeg",
            resolve_managed_binary("ffmpeg", target_dir),
            ["-version"],
        )
        f_ffprobe = pool.submit(
            probe_binary_version,
            "ffprobe",
            resolve_managed_binary("ffprobe", target_dir),
            ["-version"],
        )
        f_deno = pool.submit(
            probe_binary_version,
            "deno",
            resolve_managed_binary("deno", target_dir),
            ["--version"],
        )
        f_wcli = pool.submit(probe_whisper_cli, target_dir)

        face_status = probe_face_landmarker(target_dir)
        whisper_model_status = probe_whisper_model(target_dir)

        ytdlp_status = f_ytdlp.result()
        ffmpeg_status = f_ffmpeg.result()
        ffprobe_status = f_ffprobe.result()
        deno_status = f_deno.result()
        whisper_cli_status = f_wcli.result()

    whisper_ready = bool(
        whisper_cli_status["installed"] and whisper_model_status["installed"]
    )
    ffmpeg_bundle_ready = bool(ffmpeg_status["installed"] and ffprobe_status["installed"])
    all_core_ready = bool(ytdlp_status["installed"] and ffmpeg_bundle_ready)
    all_ready = bool(all_core_ready and deno_status["installed"] and face_status["installed"])

    return {
        "binaries_dir": str(target_dir),
        "yt_dlp": ytdlp_status,
        "ffmpeg": ffmpeg_status,
        "ffprobe": ffprobe_status,
        "deno": deno_status,
        "face_landmarker": face_status,
        "whisper_cli": whisper_cli_status,
        "whisper_model": whisper_model_status,
        "whisper_ready": whisper_ready,
        "ffmpeg_bundle_ready": ffmpeg_bundle_ready,
        "all_core_ready": all_core_ready,
        "all_ready": all_ready,
    }


def parse_timestamp_to_seconds(ts: str | float | int) -> float:
    """Parse ``HH:MM:SS,mmm``, ``HH:MM:SS.mmm``, ``MM:SS``, or numeric seconds."""
    if isinstance(ts, (int, float)):
        return max(0.0, float(ts))

    raw = str(ts).strip()
    if not raw:
        return 0.0

    # Plain numeric string
    try:
        return max(0.0, float(raw.replace(",", ".")))
    except ValueError:
        pass

    norm = raw.replace(",", ".")
    parts = norm.split(":")
    try:
        if len(parts) == 3:
            return max(0.0, int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2]))
        if len(parts) == 2:
            return max(0.0, int(parts[0]) * 60 + float(parts[1]))
    except ValueError:
        pass
    return 0.0


def format_srt_timestamp(seconds: float) -> str:
    """Format seconds into ``HH:MM:SS,mmm``."""
    clamped = max(0.0, float(seconds))
    total_ms = int(round(clamped * 1000))
    hours = total_ms // 3_600_000
    rem = total_ms % 3_600_000
    minutes = rem // 60_000
    rem %= 60_000
    secs = rem // 1000
    millis = rem % 1000
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"


def format_ass_timestamp(seconds: float) -> str:
    """Format seconds into ASS ``H:MM:SS.cc``."""
    clamped = max(0.0, float(seconds))
    total_cs = int(round(clamped * 100))
    hours = total_cs // 360_000
    rem = total_cs % 360_000
    minutes = rem // 6_000
    rem %= 6_000
    secs = rem // 100
    cs = rem % 100
    return f"{hours}:{minutes:02d}:{secs:02d}.{cs:02d}"


_WINDOWS_RESERVED_STEMS = frozenset(
    {
        "con", "prn", "aux", "nul",
        *(f"com{i}" for i in range(1, 10)),
        *(f"lpt{i}" for i in range(1, 10)),
    }
)
_SUBTITLE_LANG_RE = re.compile(r"^(?:auto|all|[a-zA-Z]{2,3}(?:[-_][a-zA-Z0-9]{2,8})?)$")


def sanitize_filename(name: str, max_len: int = 80) -> str:
    """Sanitize a string into a safe cross-platform filename stem."""
    cleaned = re.sub(r'[<>:"/\\|?*\'\[\];,\x00-\x1f]+', " ", (name or "").strip())
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ._-")
    if not cleaned:
        return "clip"
    result = cleaned[:max_len].strip(" ._-") or "clip"
    if result.split(".")[0].lower() in _WINDOWS_RESERVED_STEMS:
        result = f"clip_{result}"
    return result[:max_len]


_YT_VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")


def validate_remote_media_url(url: str) -> str:
    """Ensure a remote video URL is a safe public http(s) URL or 11-char YouTube ID (blocking file://, flags, loopback/metadata SSRF)."""
    trimmed = (url or "").strip()
    if not trimmed:
        raise ValueError("Invalid video URL.")
    # Allow bare 11-char YouTube IDs (which can legally start with '-' and are passed after '--' to yt-dlp)
    if _YT_VIDEO_ID_RE.fullmatch(trimmed):
        return trimmed
    if trimmed.startswith("-"):
        raise ValueError("Invalid video URL.")
    parsed = urlparse(trimmed)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("Video URL must start with http:// or https:// and include a valid hostname.")
    host = parsed.hostname.lower().rstrip(".")
    if host in ("localhost", "localhost.localdomain") or host.endswith(".local"):
        raise ValueError("Refusing local/internal hostname in video URL.")
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
            raise ValueError("Refusing private or internal IP address in video URL.")
    except ValueError as exc:
        if "Refusing" in str(exc):
            raise
    return trimmed


def validate_subtitle_lang(lang: str) -> str:
    """Validate a subtitle language code before interpolating into yt-dlp --sub-langs."""
    clean = (lang or "id").strip()
    if not clean:
        return "id"
    if not _SUBTITLE_LANG_RE.fullmatch(clean):
        raise ValueError(f"Invalid subtitle language code: {lang!r}")
    return clean


def build_ytdlp_base_env(bin_dir: Optional[str | Path] = None) -> Dict[str, str]:
    """Build subprocess PATH with managed bin_dir prepended so yt-dlp finds deno & ffmpeg."""
    target_dir = resolve_binaries_dir(bin_dir)
    env = os.environ.copy()
    existing = env.get("PATH", "")
    env["PATH"] = f"{target_dir}{os.pathsep}{existing}" if existing else str(target_dir)
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def build_ytdlp_common_args(
    bin_dir: Optional[str | Path] = None,
    cookies_path: Optional[str | Path] = None,
) -> List[str]:
    """Return common yt-dlp flags: --proto https,http, --ffmpeg-location, --js-runtimes deno, and --cookies."""
    target_dir = resolve_binaries_dir(bin_dir)
    args: List[str] = ["--no-warnings", "--no-color", "--proto", "https,http"]

    ffmpeg = resolve_managed_binary("ffmpeg", target_dir)
    if ffmpeg is not None:
        args.extend(["--ffmpeg-location", str(target_dir)])

    deno = resolve_managed_binary("deno", target_dir)
    if deno is not None:
        args.extend(["--js-runtimes", f"deno:{deno}"])

    if cookies_path:
        cpath = Path(str(cookies_path))
        if cpath.is_file() and cpath.stat().st_size > 0:
            args.extend(["--cookies", str(cpath)])

    return args
