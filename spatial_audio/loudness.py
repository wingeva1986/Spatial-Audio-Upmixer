"""Loudness (BS.1770 / EBU R128) measurement and delivery normalization.

Peak normalization — what the mixer used to do — sets the gain from the single
loudest sample of the whole file.  The delivered loudness therefore depends on
the crest factor of the material: a bass-heavy or transient-heavy song ends up
several dB quieter than a dense one, and any section containing a big
low-frequency peak (the LFE bus, typically) drags the entire track down.  That
is what makes a folder of converted tracks jump around in level.

This module measures integrated loudness and true peak through FFmpeg's
``ebur128`` filter (the same measurement a mastering chain uses) and applies
one constant gain, so every delivered file sits at the same loudness, and the
true peak never exceeds the ceiling.

FFmpeg is already a hard dependency of the encoder, so no extra package is
required.  If FFmpeg is missing the caller gets a peak-normalized fallback.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile

import numpy as np
import soundfile as sf

_LOUDNESS_RE = re.compile(r"\bI:\s*(-?\d+(?:\.\d+)?)\s*LUFS")
_TRUE_PEAK_RE = re.compile(r"Peak:\s*(-?\d+(?:\.\d+)?)\s*dBFS")

_LAYOUT_BY_CHANNELS = {12: "7.1.4", 8: "7.1", 6: "5.1", 2: "stereo", 1: "mono"}


def ffmpeg_path() -> str | None:
    """Return the FFmpeg executable if it is on PATH."""
    return shutil.which("ffmpeg")


def _guess_layout(n_channels: int) -> str:
    return _LAYOUT_BY_CHANNELS.get(n_channels, "stereo" if n_channels == 2 else "mono")


def measure_loudness(
    audio: np.ndarray,
    sample_rate: int,
    layout: str | None = None,
) -> tuple[float, float] | None:
    """Measure integrated loudness and true peak.

    Returns ``(integrated_lufs, true_peak_dbtp)``, or ``None`` when FFmpeg is
    unavailable or the material is silent (loudness ``-inf``).
    """
    exe = ffmpeg_path()
    if exe is None:
        return None

    audio = np.asarray(audio, dtype=np.float64)
    n_channels = 1 if audio.ndim == 1 else audio.shape[1]
    layout = layout or _guess_layout(n_channels)

    tmp_dir = tempfile.mkdtemp(prefix="spatial_loud_")
    tmp_wav = os.path.join(tmp_dir, "probe.wav")
    try:
        # FLOAT keeps the measurement bit-exact with the in-memory mix.
        sf.write(tmp_wav, audio, sample_rate, subtype="FLOAT")
        cmd = [
            exe, "-hide_banner", "-nostats",
            "-i", tmp_wav,
            "-af", f"aformat=channel_layouts={layout},ebur128=peak=true",
            "-f", "null", "-",
        ]
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=900)
        if result.returncode != 0:
            return None

        loudness = _LOUDNESS_RE.findall(result.stderr)
        peaks = _TRUE_PEAK_RE.findall(result.stderr)
        if not loudness or not peaks:
            return None
        return float(loudness[-1]), float(peaks[-1])
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def loudness_normalize(
    audio: np.ndarray,
    sample_rate: int,
    target_lufs: float = -18.0,
    ceiling_dbtp: float = -1.0,
    fallback_peak_dbfs: float = -1.0,
    layout: str | None = None,
    log=None,
) -> np.ndarray:
    """Apply one constant gain so *audio* hits *target_lufs* without overs.

    The gain is the smaller of "reach the loudness target" and "stay under the
    true-peak ceiling", so the result is never clipped and never limited on a
    per-sample basis (a limiter is content-dependent by nature, which is what
    we are trying to get rid of).
    """
    audio = np.asarray(audio, dtype=np.float64)
    peak = float(np.max(np.abs(audio))) if audio.size else 0.0
    if peak < 1e-10:
        return audio

    measured = measure_loudness(audio, sample_rate, layout=layout)
    if measured is None:
        if log:
            log("  Loudness measurement unavailable (FFmpeg missing) — peak fallback")
        return audio * (10.0 ** (fallback_peak_dbfs / 20.0) / peak)

    lufs, true_peak = measured
    gain_db = target_lufs - lufs
    gain_db = min(gain_db, ceiling_dbtp - true_peak)

    if log:
        log(
            f"  Loudness: {lufs:.1f} LUFS / {true_peak:.1f} dBTP "
            f"→ {gain_db:+.1f} dB (target {target_lufs:.1f} LUFS)"
        )

    return audio * (10.0 ** (gain_db / 20.0))
