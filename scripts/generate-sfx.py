"""Deterministic pure-Python synthesizer for LarcClipper Pro bundled hook intro SFX."""

from __future__ import annotations

import math
import random
import struct
import wave
from pathlib import Path
from typing import List, Tuple

SAMPLE_RATE = 48000
TARGET_PEAK_DBFS = -2.0
TARGET_PEAK = int(round(32767 * (10 ** (TARGET_PEAK_DBFS / 20.0))))


def _biquad_bandpass_process(
    samples: List[float],
    freqs: List[float],
    q: float,
) -> List[float]:
    """Time-varying biquad bandpass filter (Direct Form I)."""
    out: List[float] = [0.0] * len(samples)
    x1 = x2 = y1 = y2 = 0.0
    two_pi_over_fs = 2.0 * math.pi / SAMPLE_RATE
    for i, x0 in enumerate(samples):
        fc = max(40.0, min(SAMPLE_RATE * 0.45, freqs[i]))
        w0 = two_pi_over_fs * fc
        cos_w0 = math.cos(w0)
        alpha = math.sin(w0) / (2.0 * q)
        b0 = alpha
        b1 = 0.0
        b2 = -alpha
        a0 = 1.0 + alpha
        a1 = -2.0 * cos_w0
        a2 = 1.0 - alpha

        y0 = (b0 * x0 + b1 * x1 + b2 * x2 - a1 * y1 - a2 * y2) / a0
        x2, x1 = x1, x0
        y2, y1 = y1, y0
        out[i] = y0
    return out


def _apply_edge_fades(
    stereo: List[Tuple[float, float]],
    fade_in_ms: float = 4.0,
    fade_out_ms: float = 12.0,
) -> List[Tuple[float, float]]:
    n = len(stereo)
    fi = min(n, int(SAMPLE_RATE * fade_in_ms / 1000.0))
    fo = min(n, int(SAMPLE_RATE * fade_out_ms / 1000.0))
    res = list(stereo)
    for i in range(fi):
        g = 0.5 * (1.0 - math.cos(math.pi * (i / max(1, fi))))
        l, r = res[i]
        res[i] = (l * g, r * g)
    for i in range(fo):
        idx = n - 1 - i
        g = 0.5 * (1.0 - math.cos(math.pi * (i / max(1, fo))))
        l, r = res[idx]
        res[idx] = (l * g, r * g)
    return res


def _peak_normalize(stereo: List[Tuple[float, float]]) -> List[Tuple[int, int]]:
    peak = max((max(abs(l), abs(r)) for l, r in stereo), default=0.0)
    if peak <= 1e-12:
        return [(0, 0) for _ in stereo]
    scale = TARGET_PEAK / peak
    out: List[Tuple[int, int]] = []
    for l, r in stereo:
        li = max(-32767, min(32767, int(round(l * scale))))
        ri = max(-32767, min(32767, int(round(r * scale))))
        out.append((li, ri))
    return out


def _pan_stereo(mono: List[float], pans: List[float]) -> List[Tuple[float, float]]:
    """Constant-power stereo panner (-1.0 left .. +1.0 right)."""
    out: List[Tuple[float, float]] = []
    for s, pan in zip(mono, pans):
        p = max(-1.0, min(1.0, pan))
        angle = (p + 1.0) * (math.pi * 0.25)
        out.append((s * math.cos(angle), s * math.sin(angle)))
    return out


def _synth_whoosh() -> List[Tuple[int, int]]:
    """0.45s bandpass-swept filtered noise with subtle stereo pan L->R."""
    dur = 0.45
    n = int(SAMPLE_RATE * dur)
    rng = random.Random(101)
    noise = [rng.uniform(-1.0, 1.0) for _ in range(n)]
    freqs: List[float] = []
    pans: List[float] = []
    for i in range(n):
        t = i / (n - 1)
        # Exponential rise and fall sweep 240 Hz -> 2400 Hz -> 520 Hz
        bell = math.sin(math.pi * t) ** 1.35
        freqs.append(240.0 + 2200.0 * bell)
        pans.append(-0.55 + 1.10 * t)
    filtered = _biquad_bandpass_process(noise, freqs, q=2.1)
    shaped = [
        s * (math.sin(math.pi * (i / (n - 1))) ** 1.15)
        for i, s in enumerate(filtered)
    ]
    stereo = _pan_stereo(shaped, pans)
    return _peak_normalize(_apply_edge_fades(stereo, fade_in_ms=8.0, fade_out_ms=25.0))


def _synth_pop() -> List[Tuple[int, int]]:
    """0.18s rapid upward pitch-bent sine/triangle bubble pop."""
    dur = 0.18
    n = int(SAMPLE_RATE * dur)
    phase = 0.0
    stereo: List[Tuple[float, float]] = []
    for i in range(n):
        t = i / SAMPLE_RATE
        u = i / (n - 1)
        # Bubble frequency bend 290 Hz -> 980 Hz
        freq = 290.0 + 690.0 * (1.0 - math.exp(-t * 26.0))
        phase += 2.0 * math.pi * freq / SAMPLE_RATE
        sine = math.sin(phase)
        tri = (2.0 / math.pi) * math.asin(math.sin(phase))
        wave_sample = 0.72 * sine + 0.28 * tri
        env = (1.0 - math.exp(-t * 240.0)) * math.exp(-t * 22.0) * (1.0 - u ** 4)
        val = wave_sample * env
        # Slight stereo warmth
        stereo.append((val * 0.98, val * 1.02))
    return _peak_normalize(_apply_edge_fades(stereo, fade_in_ms=2.0, fade_out_ms=14.0))


def _synth_ding() -> List[Tuple[int, int]]:
    """0.60s bright harmonic bell chime (fundamental + overtones with smooth decay)."""
    dur = 0.60
    n = int(SAMPLE_RATE * dur)
    f0 = 1046.50  # C6
    partials = (
        (1.0, 1.00, 5.2),
        (2.0, 0.42, 7.8),
        (3.01, 0.20, 11.5),
        (4.12, 0.09, 16.0),
    )
    stereo: List[Tuple[float, float]] = []
    for i in range(n):
        t = i / SAMPLE_RATE
        attack = 1.0 - math.exp(-t * 420.0)
        left = 0.0
        right = 0.0
        for ratio, amp, decay in partials:
            env = attack * math.exp(-t * decay)
            w_l = math.sin(2.0 * math.pi * f0 * ratio * t)
            w_r = math.sin(2.0 * math.pi * (f0 * ratio + 0.8) * t)
            left += amp * env * w_l
            right += amp * env * w_r
        stereo.append((left, right))
    return _peak_normalize(_apply_edge_fades(stereo, fade_in_ms=2.0, fade_out_ms=35.0))


def _synth_boom() -> List[Tuple[int, int]]:
    """0.65s punchy sub-bass drop (110 Hz -> 34 Hz pitch sweep + subtle transient click)."""
    dur = 0.65
    n = int(SAMPLE_RATE * dur)
    rng = random.Random(404)
    phase = 0.0
    stereo: List[Tuple[float, float]] = []
    for i in range(n):
        t = i / SAMPLE_RATE
        freq = 34.0 + 76.0 * math.exp(-t * 14.0)
        phase += 2.0 * math.pi * freq / SAMPLE_RATE
        sub = math.sin(phase) + 0.25 * math.sin(2.0 * phase) * math.exp(-t * 10.0)
        sub_env = (1.0 - math.exp(-t * 180.0)) * math.exp(-t * 4.5)
        click = rng.uniform(-1.0, 1.0) * math.exp(-t * 160.0) * 0.28
        val = math.tanh(1.15 * (sub * sub_env + click))
        stereo.append((val, val * 0.99))
    return _peak_normalize(_apply_edge_fades(stereo, fade_in_ms=2.0, fade_out_ms=40.0))


def _synth_swoosh() -> List[Tuple[int, int]]:
    """0.35s softer airier downward-upward filtered noise sweep."""
    dur = 0.35
    n = int(SAMPLE_RATE * dur)
    rng = random.Random(505)
    noise = [rng.uniform(-1.0, 1.0) for _ in range(n)]
    freqs: List[float] = []
    pans: List[float] = []
    for i in range(n):
        t = i / (n - 1)
        # Downward then upward airy contour: 2800 -> 650 -> 3400 Hz
        dip = 4.0 * (t - 0.45) ** 2
        freqs.append(650.0 + 2300.0 * min(1.0, dip))
        pans.append(0.45 * math.cos(math.pi * t))
    filtered = _biquad_bandpass_process(noise, freqs, q=1.35)
    shaped = [
        s * (math.sin(math.pi * (i / (n - 1))) ** 0.9)
        for i, s in enumerate(filtered)
    ]
    stereo = _pan_stereo(shaped, pans)
    return _peak_normalize(_apply_edge_fades(stereo, fade_in_ms=10.0, fade_out_ms=22.0))


def _synth_shutter() -> List[Tuple[int, int]]:
    """0.20s crisp double-click mechanical camera shutter transient."""
    dur = 0.20
    n = int(SAMPLE_RATE * dur)
    rng = random.Random(606)
    noise = [rng.uniform(-1.0, 1.0) for _ in range(n)]
    freqs = [2600.0 for _ in range(n)]
    crisp_noise = _biquad_bandpass_process(noise, freqs, q=1.1)

    t1 = 0.012
    t2 = 0.068
    stereo: List[Tuple[float, float]] = []
    for i in range(n):
        t = i / SAMPLE_RATE
        c1 = 0.0
        if t >= t1:
            dt1 = t - t1
            c1 = math.exp(-dt1 * 185.0) * (
                0.65 * crisp_noise[i] + 0.35 * math.sin(2.0 * math.pi * 1650.0 * dt1)
            )
        c2 = 0.0
        if t >= t2:
            dt2 = t - t2
            c2 = math.exp(-dt2 * 210.0) * (
                0.70 * crisp_noise[i] + 0.30 * math.sin(2.0 * math.pi * 2100.0 * dt2)
            ) * 0.85
        left = c1 * 1.02 + c2 * 0.92
        right = c1 * 0.92 + c2 * 1.02
        stereo.append((left, right))
    return _peak_normalize(_apply_edge_fades(stereo, fade_in_ms=2.0, fade_out_ms=15.0))


def _synth_sparkle() -> List[Tuple[int, int]]:
    """0.55s sparkling high-register arpeggiated chime shimmer."""
    dur = 0.55
    n = int(SAMPLE_RATE * dur)
    # Bright major9 arpeggio chimes
    notes = (
        (0.00, 1318.51, -0.45),  # E6
        (0.06, 1567.98, 0.35),   # G6
        (0.12, 1975.53, -0.25),  # B6
        (0.18, 2349.32, 0.45),   # D7
        (0.24, 2637.02, 0.00),   # E7
    )
    stereo: List[Tuple[float, float]] = [(0.0, 0.0)] * n
    for onset, freq, pan in notes:
        angle = (pan + 1.0) * (math.pi * 0.25)
        pl = math.cos(angle)
        pr = math.sin(angle)
        start_idx = int(onset * SAMPLE_RATE)
        for i in range(start_idx, n):
            dt = (i - start_idx) / SAMPLE_RATE
            env = (1.0 - math.exp(-dt * 500.0)) * math.exp(-dt * 9.5)
            tone = (
                math.sin(2.0 * math.pi * freq * dt)
                + 0.30 * math.sin(2.0 * math.pi * (freq * 2.0) * dt) * math.exp(-dt * 14.0)
            )
            val = tone * env
            l0, r0 = stereo[i]
            stereo[i] = (l0 + val * pl, r0 + val * pr)
    return _peak_normalize(_apply_edge_fades(stereo, fade_in_ms=2.0, fade_out_ms=35.0))


def _write_stereo_wav(path: Path, frames: List[Tuple[int, int]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    packed = bytearray()
    for l, r in frames:
        packed += struct.pack("<hh", l, r)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(bytes(packed))


def generate_all(repo_root: Path | None = None) -> List[Path]:
    root = repo_root or Path(__file__).resolve().parent.parent
    assets_dir = root / "assets" / "sfx"
    public_dir = root / "public" / "sfx"

    synths = {
        "whoosh": _synth_whoosh,
        "pop": _synth_pop,
        "ding": _synth_ding,
        "boom": _synth_boom,
        "swoosh": _synth_swoosh,
        "shutter": _synth_shutter,
        "sparkle": _synth_sparkle,
    }

    written: List[Path] = []
    for name, fn in synths.items():
        frames = fn()
        for out_dir in (assets_dir, public_dir):
            out_path = out_dir / f"{name}.wav"
            _write_stereo_wav(out_path, frames)
            written.append(out_path)
    return written


if __name__ == "__main__":
    paths = generate_all()
    print(f"Generated {len(paths)} SFX files ({len(paths) // 2} presets).")
