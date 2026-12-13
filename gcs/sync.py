"""Find where the REAPER timeline sits inside the phone video.

The phone usually hears very little (I play with headphones), mostly the pick
attack / string noise. So we don't correlate waveforms; we correlate *onset
strength* envelopes (spectral flux), which line up between the dry DI guitar
and the phone mic even when they sound completely different.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

HOP = 0.005          # 5 ms resolution
NFFT = 2048


def onset_envelope(x: np.ndarray, sr: int, fmin: float = 150.0, fmax: float = 9000.0) -> np.ndarray:
    m = x.mean(axis=1) if x.ndim == 2 else x
    m = m.astype(np.float32)
    hop = int(HOP * sr)
    n_frames = max(1 + (len(m) - NFFT) // hop, 1)
    win = np.hanning(NFFT).astype(np.float32)
    freqs = np.fft.rfftfreq(NFFT, 1 / sr)
    band = (freqs >= fmin) & (freqs <= fmax)
    prev = None
    out = np.zeros(n_frames, np.float32)
    chunk = 2048
    for s in range(0, n_frames, chunk):
        idx = np.arange(s, min(s + chunk, n_frames))
        frames = np.lib.stride_tricks.sliding_window_view(m, NFFT)[idx * hop] * win
        mag = np.log1p(1000 * np.abs(np.fft.rfft(frames, axis=1))[:, band])
        if prev is None:
            prev = mag[:1]
        d = np.diff(np.vstack([prev, mag]), axis=0)
        out[idx] = np.maximum(d, 0).sum(axis=1)
        prev = mag[-1:]
    # local normalisation: remove slow loudness trends
    k = int(1.0 / HOP)
    mean = np.convolve(out, np.ones(k) / k, mode="same")
    out = out - mean
    out = np.maximum(out, 0)
    return out / (out.std() + 1e-9)


def _xcorr(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Full cross-correlation via FFT. Result index i <-> lag (i - (len(b)-1))."""
    n = len(a) + len(b) - 1
    nfft = 1 << (n - 1).bit_length()
    # irfft(A * conj(B)) is the circular correlation r[k] = sum_i a[i+k] b[i];
    # negative lags wrap around to the end of the buffer.
    r = np.fft.irfft(np.fft.rfft(a, nfft) * np.conj(np.fft.rfft(b, nfft)), nfft)
    return np.concatenate([r[-(len(b) - 1):], r[: len(a)]]) if len(b) > 1 else r[: len(a)]


@dataclass
class SyncResult:
    offset: float          # video_time = project_time + offset
    confidence: float      # peak / second-best peak (outside +-0.25 s)
    drift_ppm: float | None = None
    local_offsets: list[tuple[float, float, float]] | None = None

    def describe(self) -> str:
        s = (f"project t=0 is at video t={self.offset:+.3f}s "
             f"(confidence {self.confidence:.2f})")
        if self.drift_ppm is not None:
            s += f", clock drift {self.drift_ppm:+.0f} ppm"
        return s


def find_offset(video_audio: np.ndarray, ref: np.ndarray, sr: int,
                max_lag: float | None = None) -> SyncResult:
    """Offset such that video_time = ref_time + offset."""
    a = onset_envelope(video_audio, sr)
    b = onset_envelope(ref, sr)
    c = _xcorr(a, b)                  # c[i] for lag = i - (len(b)-1) frames
    lags = (np.arange(len(c)) - (len(b) - 1)) * HOP
    if max_lag is not None:
        c = np.where(np.abs(lags) <= max_lag, c, -np.inf)
    i = int(np.argmax(c))
    peak = c[i]
    excl = np.abs(lags - lags[i]) > 0.25
    second = np.max(np.where(excl, c, -np.inf))
    conf = float(peak / second) if second > 0 else float("inf")
    # parabolic refinement
    if 0 < i < len(c) - 1 and np.isfinite(c[i - 1]) and np.isfinite(c[i + 1]):
        den = c[i - 1] - 2 * c[i] + c[i + 1]
        frac = 0.5 * (c[i - 1] - c[i + 1]) / den if den != 0 else 0.0
    else:
        frac = 0.0
    return SyncResult(float((i + frac - (len(b) - 1)) * HOP), conf)


def check_drift(video_audio: np.ndarray, ref: np.ndarray, sr: int, base: SyncResult,
                win: float = 15.0) -> SyncResult:
    """Re-measure the offset in windows to estimate clock drift."""
    pts = []
    dur = len(ref) / sr
    for t0 in np.arange(0, max(dur - win, 0) + 1e-6, win / 2):
        r = ref[int(t0 * sr): int((t0 + win) * sr)]
        if np.sqrt(np.mean(r ** 2)) < 1e-4:
            continue
        v0 = t0 + base.offset - 2.0
        if v0 < 0 or (v0 + win + 4) * sr > len(video_audio):
            continue
        v = video_audio[int(v0 * sr): int((v0 + win + 4) * sr)]
        res = find_offset(v, r, sr, max_lag=4.0)
        if res.confidence > 1.3:
            pts.append((float(t0), float(v0 + res.offset - t0), res.confidence))
    if pts:
        med = float(np.median([p[1] for p in pts]))
        pts = [p for p in pts if abs(p[1] - med) < 0.05]
    base.local_offsets = pts
    if len(pts) >= 3:
        t = np.array([p[0] for p in pts])
        o = np.array([p[1] for p in pts])
        slope = np.polyfit(t, o, 1)[0]
        base.drift_ppm = float(slope * 1e6)
    return base
