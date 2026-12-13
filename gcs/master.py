"""Loudness mastering for social video / podcast platforms.

Target (configurable): -14 LUFS integrated, true peak <= -1.5 dBTP.
That is what YouTube, Instagram, Bilibili, 小红书 and 视频号 normalise towards
(and Spotify podcasts); Apple Podcasts asks -16, which you get by setting
loudness.integrated: -16.

Method: measure (EBU R128) -> static gain -> 4x oversampled peak limiter ->
re-measure, repeat until within 0.3 LU. No dynamic loudnorm pumping.
"""
from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from pathlib import Path


@dataclass
class Loudness:
    integrated: float
    lra: float
    true_peak: float

    def __str__(self):
        return f"{self.integrated:.1f} LUFS, LRA {self.lra:.1f} LU, true peak {self.true_peak:.1f} dBTP"


def measure(path: str | Path, af_pre: str = "") -> Loudness:
    af = (af_pre + "," if af_pre else "") + "ebur128=peak=true:framelog=quiet"
    r = subprocess.run(["ffmpeg", "-nostats", "-hide_banner", "-i", str(path), "-af", af,
                        "-f", "null", "-"], capture_output=True, text=True)
    txt = r.stderr[r.stderr.rfind("Summary:"):]
    i = float(re.search(r"I:\s+(-?[\d.]+|-inf) LUFS", txt).group(1))
    lra = float(re.search(r"LRA:\s+(-?[\d.]+) LU", txt).group(1))
    tp = re.search(r"True peak:\s+Peak:\s+(-?[\d.]+|-inf) dBFS", txt, re.S)
    return Loudness(i, lra, float(tp.group(1)) if tp else 0.0)


def master(src: Path, dst: Path, duration: float, target_lufs: float = -14.0,
           true_peak: float = -1.5, fade_in: float = 0.5, fade_out: float = 1.0,
           highpass: float = 25.0, iterations: int = 4) -> Loudness:
    """Trim to [0, duration], fade, HPF, normalise and true-peak limit."""
    pre = (f"atrim=0:{duration:.4f},asetpts=PTS-STARTPTS,"
           f"highpass=f={highpass}:poles=2,"
           f"afade=t=in:st=0:d={fade_in},afade=t=out:st={max(duration - fade_out, 0):.4f}:d={fade_out}")
    m = measure(src, pre)
    gain = target_lufs - m.integrated
    limit = 10 ** (true_peak / 20)
    for _ in range(iterations):
        chain = (f"{pre},volume={gain:.3f}dB,aresample=192000,"
                 f"alimiter=limit={limit:.5f}:attack=1:release=60:level=false:asc=1,"
                 f"aresample=48000")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(src), "-af", chain,
                        "-ar", "48000", "-c:a", "pcm_s24le", str(dst)], check=True)
        out = measure(dst)
        if abs(out.integrated - target_lufs) <= 0.3:
            break
        gain += target_lufs - out.integrated
    return out
