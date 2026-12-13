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


def _spectral_frames(x: np.ndarray, sr: int, hop: int) -> np.ndarray:
    """Whitened log spectra at 10 ms intervals. Silent frames have zero weight."""
    m = x.mean(axis=1) if x.ndim == 2 else x
    size = round(0.1 * sr)
    if len(m) < size:
        return np.empty((0, 0), np.float32)
    frames = np.lib.stride_tricks.sliding_window_view(m, size)[::hop]
    win = np.hanning(size).astype(np.float32)
    lo, hi = np.searchsorted(np.fft.rfftfreq(size, 1 / sr), [100, 4000])
    z = np.empty((len(frames), hi - lo), np.float32)
    for i in range(0, len(frames), 256):
        fft = np.fft.rfft(frames[i:i + 256] * win, axis=1)
        z[i:i + 256] = np.abs(fft[:, lo:hi])
    level = np.linalg.norm(z, axis=1)
    active = level > level.max() * 0.015  # reject quiet handling noise (~-36 dB)
    if not active.any():
        return np.empty((0, 0), np.float32)

    # Suppress the noise floor, then remove frame gain and fixed mic/amp colour.
    np.log(z + 0.2 * z[active].mean(axis=0) + 1e-5, out=z)
    z -= z.mean(axis=1, keepdims=True)
    z -= z[active].mean(axis=0)
    z /= z[active].std(axis=0) + 0.01
    z[~active] = 0
    z /= np.maximum(np.linalg.norm(z, axis=1, keepdims=True), 1e-6)
    return z


def _spectral_match(a: np.ndarray, b: np.ndarray, step: float, origin: int,
                    max_lag: float | None) -> tuple[float, float]:
    """Sum cosine similarities for each lag, without building a frame-pair matrix."""
    nfft = 1 << (len(a) + len(b) - 2).bit_length()
    cross = np.zeros(nfft // 2 + 1, np.complex128)
    for i in range(0, a.shape[1], 32):
        x = np.fft.rfft(a[:, i:i + 32], nfft, axis=0)
        y = np.fft.rfft(b[:, i:i + 32], nfft, axis=0)
        cross += np.sum(x * y.conj(), axis=1)
    lags = np.arange(1 - len(b), len(a))
    scores = np.fft.irfft(cross, nfft)[lags]
    times = (lags + origin) * step
    if max_lag is not None:
        scores[np.abs(times) > max_lag] = -np.inf
    i = int(np.argmax(scores))
    peak = scores[i]
    # Unrelated clips can have a large ratio between two negligible peaks.
    if peak < 0.05 * max(1, np.count_nonzero(b.any(axis=1))):
        return 0.0, 0.0
    competitors = scores[np.abs(lags - lags[i]) * step > 0.25]
    second = competitors.max(initial=0.0)
    confidence = float(peak / second) if second > 0 else 0.0
    offset = times[i]
    if 0 < i < len(scores) - 1:
        left, right = scores[i - 1], scores[i + 1]
        curvature = 2 * peak - left - right
        if np.isfinite(curvature) and curvature > 0:
            offset += step * (right - left) / (2 * curvature)
    return float(offset), confidence


def find_spectral_offset(video_audio: np.ndarray, ref: np.ndarray, sr: int,
                         max_lag: float | None = None) -> SyncResult:
    """Cross-check onset sync using the note sequence, including held notes.

    Use the project-aligned guitar stem, not the untrimmed source take.
    Local offsets are (project time, video minus project time, peak ratio)
    in five-second windows searched within 2.5 seconds of the global match.
    """
    hop = max(1, round(sr * 0.01))
    step = hop / sr
    a = _spectral_frames(video_audio, sr, hop)
    b = _spectral_frames(ref, sr, hop)
    if not len(a) or not len(b):
        return SyncResult(0.0, 0.0, local_offsets=[])
    offset, confidence = _spectral_match(a, b, step, 0, max_lag)
    result = SyncResult(offset, confidence, local_offsets=[])
    active = np.flatnonzero(b.any(axis=1))
    if not confidence or not len(active):
        return result
    lag, radius, width = round(offset / step), round(2.5 / step), round(5 / step)
    first = round(int(active[0] * step) / step)
    points = []
    for start in range(first, active[-1] + 1, width):
        stop = min(start + width, active[-1] + 1)
        lo, hi = max(0, start + lag - radius), min(len(a), stop + lag + radius)
        if hi <= lo or np.count_nonzero(b[start:stop].any(axis=1)) * step < 1:
            continue
        local, ratio = _spectral_match(a[lo:hi], b[start:stop], step, lo - start, max_lag)
        if ratio > 0:
            points.append((start * step, local, ratio))
    result.local_offsets = points
    reliable = [(t, o) for t, o, r in points if r > 1.3 and abs(o - offset) < 0.05]
    if len(reliable) >= 3:
        times, offsets = zip(*reliable)
        result.drift_ppm = float(np.polyfit(times, offsets, 1)[0] * 1e6)
    return result
