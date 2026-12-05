#!/usr/bin/env python3
"""交付文件电平自检：整轨响度 / 真峰值 / 分声道峰值 / 逐秒 RMS。

用法：
    python tools/check_levels.py out_714.wav [--lufs -18] [--window 1.0]

判读：
  * 整轨 LUFS 应 ≈ 目标值（默认 −18）。偏离说明归一化没生效。
  * 逐秒 RMS 若出现固定周期（约 1.3 s 或 2.5 s）的起伏 → 分离端分块不一致。
  * 各声道峰值应大致均衡；LFE 一家独大说明 LFE 没校准（应 −10 dB）。
"""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys

import numpy as np
import soundfile as sf

LAYOUTS = {12: "7.1.4", 8: "7.1", 6: "5.1", 2: "stereo", 1: "mono"}
NAMES_714 = ["FL", "FR", "FC", "LFE", "BL", "BR", "SL", "SR",
             "TFL", "TFR", "TBL", "TBR"]
NAMES_51 = ["FL", "FR", "FC", "LFE", "SL", "SR"]

_I_RE = re.compile(r"\bI:\s*(-?\d+(?:\.\d+)?)\s*LUFS")
_TP_RE = re.compile(r"Peak:\s*(-?\d+(?:\.\d+)?)\s*dBFS")


def db(x: float) -> float:
    return 20.0 * np.log10(max(float(x), 1e-12))


def measure(path: str, layout: str) -> tuple[float, float] | None:
    exe = shutil.which("ffmpeg")
    if exe is None:
        return None
    cmd = [exe, "-hide_banner", "-nostats", "-i", path,
           "-af", f"aformat=channel_layouts={layout},ebur128=peak=true",
           "-f", "null", "-"]
    res = subprocess.run(cmd, capture_output=True, text=True)
    lufs, tp = _I_RE.findall(res.stderr), _TP_RE.findall(res.stderr)
    if not lufs or not tp:
        return None
    return float(lufs[-1]), float(tp[-1])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("wav")
    ap.add_argument("--lufs", type=float, default=-18.0, help="目标响度")
    ap.add_argument("--window", type=float, default=1.0, help="RMS 统计窗长（秒）")
    args = ap.parse_args()

    audio, sr = sf.read(args.wav, dtype="float64", always_2d=True)
    n, ch = audio.shape
    layout = LAYOUTS.get(ch, "stereo")
    names = NAMES_714 if ch == 12 else NAMES_51 if ch == 6 else [f"ch{i}" for i in range(ch)]

    print(f"file      : {args.wav}")
    print(f"format    : {ch} ch ({layout}) / {sr} Hz / {n / sr:.1f} s")

    peak_all = float(np.max(np.abs(audio)))
    print(f"sample pk : {db(peak_all):6.1f} dBFS")

    measured = measure(args.wav, layout)
    if measured:
        lufs, tp = measured
        print(f"loudness  : {lufs:6.1f} LUFS   (target {args.lufs:+.1f})")
        print(f"true peak : {tp:6.1f} dBTP")
        if abs(lufs - args.lufs) > 1.0:
            print("  ! 偏离开目标 >1 dB：检查 loudness_normalize 是否真的跑了")
        if tp > -1.0 + 1e-6:
            print("  ! 真峰值超过 −1 dBTP")
    else:
        print("loudness  : FFmpeg 不可用，跳过")

    print("\nper-channel peak / RMS (dBFS)")
    ch_peak = np.array([db(np.max(np.abs(audio[:, i]))) for i in range(ch)])
    ch_rms = np.array([db(np.sqrt(np.mean(audio[:, i] ** 2))) for i in range(ch)])
    for i, name in enumerate(names):
        flag = "  <-- 峰值最高" if i == int(np.argmax(ch_peak)) else ""
        print(f"  {name:<4} peak {ch_peak[i]:6.1f}   rms {ch_rms[i]:6.1f}{flag}")
    if ch == 12 and int(np.argmax(ch_peak)) == 3:
        print("  ! 峰值落在 LFE：lfe_trim_db 可能没生效")

    # 逐窗 RMS（不含 LFE，避免低频把曲线带偏）
    keep = [i for i in range(ch) if not (ch >= 6 and i == 3)]
    mono = audio[:, keep].mean(axis=1)
    win = max(1, int(args.window * sr))
    n_win = len(mono) // win
    if n_win < 2:
        return 0
    frames = mono[: n_win * win].reshape(n_win, win)
    rms = 10.0 * np.log10(np.mean(frames ** 2, axis=1) + 1e-12)

    print(f"\nper-{args.window:g}s RMS: min {rms.min():.1f}  max {rms.max():.1f}  "
          f"spread {rms.max() - rms.min():.1f} dB")

    # 逐窗曲线：有周期性起伏时，这条曲线会呈规律波浪
    blocks = "▁▂▃▄▅▆▇█"
    step = max(1, n_win // 80)
    lo, hi = rms.min(), rms.max()
    span = max(hi - lo, 1e-9)
    line = "".join(
        blocks[min(len(blocks) - 1, int((v - lo) / span * (len(blocks) - 1)))]
        for v in rms[::step]
    )
    print(f"  {line}")

    jump = np.abs(np.diff(rms))
    for i in np.argsort(jump)[-3:][::-1]:
        if jump[i] >= 3.0:
            print(f"  跳变 {jump[i]:.1f} dB @ {i * args.window:.1f}s "
                  f"({rms[i]:.1f} → {rms[i + 1]:.1f})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
