"""GPU hardware detection and FFmpeg hardware encoder probing.

Modeled on jipraks/yt-short-clipper/gpu.py with Windows hybrid GPU filtering
(filters out virtual display adapters like MuMuPlayer / Microsoft Basic) and
real 320x240 yuv420p FFmpeg 1-frame encode probing for NVENC, AMF, QSV, and
VideoToolbox, with automatic libx264 CPU fallback.
"""

from __future__ import annotations

import json
import os
import re
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .helpers import resolve_managed_binary, run_hidden

VIRTUAL_GPU_PATTERNS = (
    "mumuplayer",
    "mumu",
    "microsoft basic",
    "microsoft remote",
    "remote desktop",
    "parsec",
    "virtual display",
    "virtual adapter",
    "virtual monitor",
    "virtual desktop",
    "citrix",
    "vmware",
    "virtualbox",
    "teamviewer",
    "anydesk",
    "luminoncore",
    "iddsample",
    "miracast",
    "spacedesk",
    "duet display",
)

ENCODER_CATALOG: Tuple[Tuple[str, str, str], ...] = (
    ("h264_nvenc", "NVIDIA NVENC", "nvidia"),
    ("h264_amf", "AMD AMF", "amd"),
    ("h264_qsv", "Intel Quick Sync", "intel"),
    ("h264_videotoolbox", "Apple VideoToolbox", "apple"),
)


def is_virtual_adapter(name: str) -> bool:
    """Return True if the adapter name looks like a virtual/software display driver."""
    lower = (name or "").strip().lower()
    if not lower:
        return True
    return any(pat in lower for pat in VIRTUAL_GPU_PATTERNS)


def normalize_gpu_name(name: str) -> str:
    """Normalize noisy trademark strings in hardware GPU names."""
    cleaned = re.sub(r"\(TM\)|\(R\)|™|®", "", name or "", flags=re.IGNORECASE)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def classify_gpu_vendor(name: str, compat: str = "") -> str:
    """Classify GPU vendor string into nvidia | amd | intel | apple | unknown."""
    hay = f"{name} {compat}".lower()
    if any(k in hay for k in ("nvidia", "geforce", "rtx", "gtx", "quadro", "tesla")):
        return "nvidia"
    if any(k in hay for k in ("intel", "uhd", "iris", "arc ", "hd graphics")):
        return "intel"
    if any(k in hay for k in ("amd", "radeon", "vega", "rx ")) or re.search(r"\bati\b", hay):
        return "amd"
    if any(k in hay for k in ("apple", "m1", "m2", "m3", "m4")):
        return "apple"
    return "unknown"


def _detect_nvidia_smi() -> List[Dict[str, str]]:
    gpus: List[Dict[str, str]] = []
    try:
        proc = run_hidden(
            ["nvidia-smi", "--query-gpu=name,driver_version", "--format=csv,noheader"],
            timeout=6.0,
        )
        if proc.returncode == 0 and proc.stdout:
            for raw_line in proc.stdout.splitlines():
                line = raw_line.strip()
                if not line:
                    continue
                parts = [p.strip() for p in line.split(",")]
                raw_name = parts[0]
                driver = parts[1] if len(parts) > 1 else ""
                if not is_virtual_adapter(raw_name):
                    gpus.append(
                        {
                            "name": normalize_gpu_name(raw_name),
                            "vendor": "nvidia",
                            "driver_version": driver,
                            "source": "nvidia-smi",
                        }
                    )
    except Exception:
        pass
    return gpus


def _detect_windows_wmi_gpus() -> List[Dict[str, str]]:
    if sys.platform != "win32":
        return []
    gpus: List[Dict[str, str]] = []
    ps_cmd = (
        "Get-CimInstance Win32_VideoController | "
        "Select-Object Name,AdapterCompatibility,DriverVersion | "
        "ConvertTo-Json -Compress"
    )
    try:
        proc = run_hidden(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_cmd],
            timeout=8.0,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return []
        parsed = json.loads(proc.stdout.strip())
        items = parsed if isinstance(parsed, list) else [parsed]
        for item in items:
            if not isinstance(item, dict):
                continue
            raw_name = str(item.get("Name") or "").strip()
            compat = str(item.get("AdapterCompatibility") or "").strip()
            driver = str(item.get("DriverVersion") or "").strip()
            if is_virtual_adapter(raw_name):
                continue
            vendor = classify_gpu_vendor(raw_name, compat)
            if vendor == "unknown":
                continue
            gpus.append(
                {
                    "name": normalize_gpu_name(raw_name),
                    "vendor": vendor,
                    "driver_version": driver,
                    "source": "wmi",
                }
            )
    except Exception:
        pass
    return gpus


def _detect_linux_gpus() -> List[Dict[str, str]]:
    if not sys.platform.startswith("linux"):
        return []
    gpus: List[Dict[str, str]] = []
    try:
        proc = run_hidden(["lspci", "-mm"], timeout=5.0)
        if proc.returncode == 0 and proc.stdout:
            for line in proc.stdout.splitlines():
                lower = line.lower()
                if "vga" not in lower and "3d" not in lower and "display" not in lower:
                    continue
                cleaned = line.replace('"', " ")
                vendor = classify_gpu_vendor(cleaned)
                if vendor == "unknown" or is_virtual_adapter(cleaned):
                    continue
                gpus.append(
                    {
                        "name": normalize_gpu_name(cleaned[:90]),
                        "vendor": vendor,
                        "driver_version": "",
                        "source": "lspci",
                    }
                )
    except Exception:
        pass
    return gpus


def detect_hardware_gpus() -> List[Dict[str, str]]:
    """Return deduplicated list of real physical GPUs ordered NVIDIA -> AMD -> Intel -> Apple."""
    discovered: List[Dict[str, str]] = []
    seen: set[str] = set()

    for gpu in _detect_nvidia_smi() + _detect_windows_wmi_gpus() + _detect_linux_gpus():
        key = gpu["name"].lower()
        if key not in seen:
            seen.add(key)
            discovered.append(gpu)

    if sys.platform == "darwin" and not discovered:
        discovered.append(
            {
                "name": "Apple Silicon / VideoToolbox",
                "vendor": "apple",
                "driver_version": "",
                "source": "macos",
            }
        )

    vendor_rank = {"nvidia": 0, "amd": 1, "intel": 2, "apple": 3}
    discovered.sort(key=lambda g: vendor_rank.get(g["vendor"], 9))
    return discovered


def _format_encoder_error(raw: str) -> str:
    """Extract a concise, human-readable reason from FFmpeg encoder probe stderr."""
    lines = [ln.strip() for ln in (raw or "").splitlines() if ln.strip()]
    if not lines:
        return "Encoder probe failed."

    stripped: List[str] = []
    for ln in lines:
        cleaned = re.sub(r"^\[[^\]]+\]\s*", "", ln).strip()
        if cleaned:
            stripped.append(cleaned)

    for priority_kw in (
        "minimum required nvidia driver",
        "driver does not support",
        "no capable devices",
        "cannot load",
        "not found",
        "unsupported",
    ):
        for ln in stripped:
            if priority_kw in ln.lower():
                return ln[:220]

    return (stripped[0] if stripped else lines[0])[:220]


def probe_ffmpeg_encoder(ffmpeg_path: Path, encoder: str, timeout: float = 12.0) -> Tuple[bool, Optional[str]]:
    """Run a real 1-frame 320x240 yuv420p encode to verify an FFmpeg hardware encoder."""
    tmp_file = None
    try:
        fd, tmp_name = tempfile.mkstemp(prefix=f"larc_gpu_{encoder}_", suffix=".mp4")
        os.close(fd)
        tmp_file = Path(tmp_name)

        cmd = [
            str(ffmpeg_path),
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "color=c=black:s=320x240:d=0.1",
            "-frames:v",
            "1",
            "-pix_fmt",
            "yuv420p",
            "-c:v",
            encoder,
            str(tmp_file),
        ]
        proc = run_hidden(cmd, timeout=timeout)
        if proc.returncode == 0 and tmp_file.is_file() and tmp_file.stat().st_size > 0:
            return True, None
        raw_err = (proc.stderr or proc.stdout or f"exit {proc.returncode}").strip()
        return False, _format_encoder_error(raw_err)
    except Exception as exc:
        return False, str(exc)[:220]
    finally:
        if tmp_file is not None:
            try:
                tmp_file.unlink(missing_ok=True)
            except OSError:
                pass


def detect_gpu(bin_dir: Optional[str | Path] = None) -> Dict[str, Any]:
    """Dynamically detect physical GPUs on this host and probe matching FFmpeg encoders.

    Never fabricates static vendor lists for absent hardware so the app stays
    portable and accurate across any Windows, Linux, or macOS machine.
    """
    hardware_gpus = detect_hardware_gpus()
    ffmpeg_path = resolve_managed_binary("ffmpeg", bin_dir)
    ffmpeg_installed = ffmpeg_path is not None

    present_vendors = {g["vendor"] for g in hardware_gpus}

    encoders_result: List[Dict[str, Any]] = []
    chosen_encoder = "libx264"
    chosen_vendor = "cpu"
    chosen_gpu_name = "CPU (libx264)"
    chosen_driver = ""

    # Determine relevant encoders for this OS platform
    platform_encoders = [
        item
        for item in ENCODER_CATALOG
        if (sys.platform == "darwin" and item[2] == "apple")
        or (sys.platform != "darwin" and item[2] != "apple")
    ]

    for enc_id, label, vendor in platform_encoders:
        matched_hw = next((g for g in hardware_gpus if g["vendor"] == vendor), None)

        # Skip GPU vendors that are not physically present when OS hardware inventory succeeded
        if hardware_gpus and vendor not in present_vendors:
            continue

        if not ffmpeg_installed:
            if matched_hw is not None:
                encoders_result.append(
                    {
                        "id": enc_id,
                        "label": label,
                        "vendor": vendor,
                        "available": False,
                        "hardware_present": True,
                        "error": "Install FFmpeg in Settings -> Dependencies to verify GPU encoder.",
                    }
                )
            continue

        ok, err = probe_ffmpeg_encoder(ffmpeg_path, enc_id)
        # If OS hardware inventory returned nothing, only surface encoders that genuinely work
        if not hardware_gpus and not ok:
            continue

        encoders_result.append(
            {
                "id": enc_id,
                "label": label,
                "vendor": vendor,
                "available": ok,
                "hardware_present": matched_hw is not None,
                "error": err,
            }
        )
        if ok and chosen_encoder == "libx264":
            chosen_encoder = enc_id
            chosen_vendor = vendor
            if matched_hw:
                chosen_gpu_name = matched_hw["name"]
                chosen_driver = matched_hw.get("driver_version", "")
            else:
                chosen_gpu_name = label

    # If FFmpeg isn't installed yet (or all HW encoders failed), still surface primary hardware GPU name
    primary_hw = hardware_gpus[0] if hardware_gpus else None
    if chosen_encoder == "libx264" and primary_hw is not None:
        chosen_gpu_name = primary_hw["name"]
        chosen_driver = primary_hw.get("driver_version", "")

    hw_available = chosen_encoder != "libx264"
    first_hw_error = next(
        (e.get("error") for e in encoders_result if e.get("hardware_present") and not e.get("available") and e.get("error")),
        None,
    )

    if hw_available:
        status_message = f"{chosen_gpu_name} ready ({chosen_encoder})"
    elif primary_hw and not ffmpeg_installed:
        status_message = (
            f"Detected {primary_hw['name']}. Install FFmpeg in Dependencies to enable GPU encoding."
        )
    elif primary_hw and ffmpeg_installed:
        detail = f" ({first_hw_error})" if first_hw_error else ""
        status_message = (
            f"Detected {primary_hw['name']}, but hardware encoding failed probe{detail}; falling back to CPU (libx264)."
        )
    else:
        status_message = "No supported hardware GPU encoder detected; using CPU (libx264)."

    return {
        "available": hw_available,
        "hardware_detected": bool(hardware_gpus),
        "ffmpeg_installed": ffmpeg_installed,
        "encoder": chosen_encoder,
        "gpu_type": chosen_vendor,
        "gpu_name": chosen_gpu_name,
        "driver_version": chosen_driver,
        "hardware_gpus": hardware_gpus,
        "encoders": encoders_result,
        "status_message": status_message,
    }


def get_video_encode_args(
    encoder: str = "libx264",
    quality: str = "balanced",
    use_gpu: bool = True,
) -> List[str]:
    """Return proven FFmpeg video encoder arguments for GPU or CPU fallback."""
    enc = encoder if (use_gpu and encoder and encoder != "libx264") else "libx264"
    q = (quality or "balanced").lower()

    if enc == "h264_nvenc":
        cq = "19" if q == "high" else ("25" if q == "fast" else "22")
        preset = "p5" if q == "high" else ("p2" if q == "fast" else "p4")
        return [
            "-c:v", "h264_nvenc",
            "-preset", preset,
            "-rc", "vbr",
            "-cq", cq,
            "-b:v", "0",
            "-pix_fmt", "yuv420p",
        ]

    if enc == "h264_amf":
        qp = "20" if q == "high" else ("26" if q == "fast" else "23")
        usage = "quality" if q == "high" else ("speed" if q == "fast" else "balanced")
        return [
            "-c:v", "h264_amf",
            "-quality", usage,
            "-rc", "cqp",
            "-qp_i", qp,
            "-qp_p", qp,
            "-pix_fmt", "yuv420p",
        ]

    if enc == "h264_qsv":
        gq = "20" if q == "high" else ("26" if q == "fast" else "23")
        preset = "veryslow" if q == "high" else ("veryfast" if q == "fast" else "medium")
        return [
            "-c:v", "h264_qsv",
            "-preset", preset,
            "-global_quality", gq,
            "-pix_fmt", "yuv420p",
        ]

    if enc == "h264_videotoolbox":
        qv = "72" if q == "high" else ("58" if q == "fast" else "65")
        return [
            "-c:v", "h264_videotoolbox",
            "-q:v", qv,
            "-pix_fmt", "yuv420p",
        ]

    crf = "18" if q == "high" else ("24" if q == "fast" else "20")
    preset = "slow" if q == "high" else ("veryfast" if q == "fast" else "medium")
    return [
        "-c:v", "libx264",
        "-preset", preset,
        "-crf", crf,
        "-pix_fmt", "yuv420p",
    ]
