"""Procedural royalty-free sound effects (SE) generator & loader.

Generates clean, non-harsh WAV sound effects into assets/sfx/ on first run.
Users can replace any WAV file in assets/sfx/ with their own custom SE.
"""

from __future__ import annotations

import math
import random
import struct
import wave
from pathlib import Path

from src.config import ASSETS_DIR

SFX_DIR = ASSETS_DIR / "sfx"
SAMPLE_RATE = 44100


def _write_wav(path: Path, samples: list[float]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        frames = bytearray()
        for s in samples:
            clamped = max(-0.98, min(0.98, s))
            frames.extend(struct.pack("<h", int(clamped * 32767)))
        wf.writeframes(bytes(frames))
    return path


def _gen_hook_impact() -> list[float]:
    """Punchy sub-drop + bright attention chime (~0.55s) for the opening 3-second hook."""
    dur = 0.55
    n = int(SAMPLE_RATE * dur)
    out: list[float] = []
    phase_sub = 0.0
    for i in range(n):
        t = i / SAMPLE_RATE
        # Pitch-dropping sub punch (135 Hz -> 42 Hz)
        freq_sub = 42.0 + 93.0 * math.exp(-t * 14.0)
        phase_sub += 2.0 * math.pi * freq_sub / SAMPLE_RATE
        env_sub = math.exp(-t * 6.5) * min(1.0, t / 0.006)
        sub = math.sin(phase_sub) * env_sub * 0.62

        # Bright double chime (C6 + G6) for crisp scroll-stop clarity
        env_chime = math.exp(-t * 8.5) * min(1.0, t / 0.008)
        chime = (
            0.22 * math.sin(2.0 * math.pi * 1046.5 * t)
            + 0.16 * math.sin(2.0 * math.pi * 1567.98 * t)
        ) * env_chime

        out.append(sub + chime)
    return out


def _gen_whoosh() -> list[float]:
    """Smooth, gentle airy swoosh (~0.28s) for scene transitions."""
    dur = 0.28
    n = int(SAMPLE_RATE * dur)
    rng = random.Random(42)
    raw = [rng.uniform(-1.0, 1.0) for _ in range(n)]

    # Simple moving-average lowpass + bandpass shape for soft wind swoosh
    out: list[float] = []
    prev1 = 0.0
    prev2 = 0.0
    for i in range(n):
        t = i / SAMPLE_RATE
        progress = t / dur
        # Bell envelope peaking around 45%
        env = math.sin(math.pi * progress) ** 1.6
        # Sweep filter cutoff slightly
        alpha = 0.06 + 0.22 * math.sin(math.pi * progress)
        prev1 = prev1 + alpha * (raw[i] - prev1)
        prev2 = prev2 + (alpha * 0.5) * (prev1 - prev2)
        band = (prev1 - prev2) * 1.4
        # Subtle tonal sweep underneath
        tone = 0.07 * math.sin(2.0 * math.pi * (260.0 + 380.0 * progress) * t)
        out.append((band + tone) * env * 0.45)
    return out


def _gen_highlight_pop() -> list[float]:
    """Crisp two-note bright pop/chime (~0.32s) for key reveals & rankings."""
    dur = 0.32
    n = int(SAMPLE_RATE * dur)
    out: list[float] = []
    for i in range(n):
        t = i / SAMPLE_RATE
        val = 0.0
        # First crisp note (E5 = 659Hz)
        if t < 0.18:
            e1 = math.exp(-t * 18.0) * min(1.0, t / 0.005)
            val += 0.30 * math.sin(2.0 * math.pi * 659.25 * t) * e1
        # Second higher sparkle note (B5 = 987Hz) starting at 0.065s
        if t >= 0.065:
            t2 = t - 0.065
            e2 = math.exp(-t2 * 12.0) * min(1.0, t2 / 0.005)
            val += (
                0.32 * math.sin(2.0 * math.pi * 987.77 * t2)
                + 0.12 * math.sin(2.0 * math.pi * 1975.53 * t2)
            ) * e2
        out.append(val)
    return out


def ensure_default_sfx() -> dict[str, Path]:
    """Ensure default royalty-free SE WAV files exist in assets/sfx/ and return their paths."""
    SFX_DIR.mkdir(parents=True, exist_ok=True)
    specs = {
        "hook": (SFX_DIR / "hook_impact.wav", _gen_hook_impact),
        "whoosh": (SFX_DIR / "whoosh.wav", _gen_whoosh),
        "highlight": (SFX_DIR / "highlight_pop.wav", _gen_highlight_pop),
    }
    paths: dict[str, Path] = {}
    for key, (path, gen_fn) in specs.items():
        if not path.exists():
            _write_wav(path, gen_fn())
        paths[key] = path
    return paths
