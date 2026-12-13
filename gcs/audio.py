"""Audio helpers: decoding, analysis mixdown from an RPP, envelopes, fade logic."""
from __future__ import annotations

import subprocess
import wave
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .rpp import Project, Track

SR = 48000


# --------------------------------------------------------------------------
# I/O
# --------------------------------------------------------------------------

def load(path: str | Path, sr: int = SR, mono: bool = False, stream: str | None = None,
         start: float | None = None, duration: float | None = None) -> np.ndarray:
    """Decode any media file with ffmpeg -> float32 array (frames, channels)."""
    cmd = ["ffmpeg", "-v", "error", "-nostdin"]
    if start is not None:
        cmd += ["-ss", f"{start:.6f}"]
    if duration is not None:
        cmd += ["-t", f"{duration:.6f}"]
    cmd += ["-i", str(path)]
    if stream:
        cmd += ["-map", stream]
    ch = 1 if mono else 2
    cmd += ["-vn", "-ac", str(ch), "-ar", str(sr), "-f", "f32le", "-"]
    raw = subprocess.run(cmd, check=True, capture_output=True).stdout
    return np.frombuffer(raw, dtype=np.float32).reshape(-1, ch).copy()


def save_wav(path: str | Path, x: np.ndarray, sr: int = SR):
    """Write 24-bit PCM WAV (via ffmpeg to keep it simple and exact)."""
    x = np.ascontiguousarray(np.atleast_2d(x.T).T.astype(np.float32))
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(sr),
                    "-ac", str(x.shape[1]), "-i", "-", "-c:a", "pcm_s24le", str(path)],
                   input=x.tobytes(), check=True)


def duration_of(path: str | Path) -> float:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                          "-of", "csv=p=0", str(path)], capture_output=True, text=True, check=True)
    return float(out.stdout.strip())


# --------------------------------------------------------------------------
# analysis mixdown straight from the RPP (no plugins!)
# --------------------------------------------------------------------------

def mix_tracks(project: Project, tracks: list[Track], sr: int = SR,
               length: float | None = None, apply_track_volume: bool = True) -> np.ndarray:
    """Sum the raw media of `tracks` on the project timeline (stereo).

    This ignores FX (amp sims etc.), so it's only used for analysis: syncing,
    detecting the backing-track fade and where the guitar stops.
    """
    length = length or project.end
    out = np.zeros((int(length * sr) + 1, 2), np.float32)
    cache: dict[Path, np.ndarray] = {}
    for tr in tracks:
        tv = tr.volume if apply_track_volume else 1.0
        for it in tr.items:
            if it.muted or it.source is None or it.length <= 0:
                continue
            if not it.source.exists():
                print(f"  ! missing media for track {tr.name!r}: {it.source}")
                continue
            if it.source not in cache:
                cache[it.source] = load(it.source, sr)
            src = cache[it.source]
            rate = it.playrate or 1.0
            s0 = int(it.soffs * sr)
            n = int(it.length * sr)
            if abs(rate - 1.0) > 1e-6:
                idx = (s0 + np.arange(int(n)) * rate).astype(int)
                idx = idx[idx < len(src)]
                seg = src[idx]
            else:
                seg = src[s0:s0 + n]
            seg = seg.copy() * (it.volume * tv)
            fi, fo = int(it.fadein * sr), int(it.fadeout * sr)
            if fi > 1 and fi < len(seg):
                seg[:fi] *= np.linspace(0, 1, fi, dtype=np.float32)[:, None]
            if fo > 1 and fo < len(seg):
                seg[-fo:] *= np.linspace(1, 0, fo, dtype=np.float32)[:, None]
            p = int(it.position * sr)
            if p >= len(out):
                continue
            seg = seg[: len(out) - p]
            out[p:p + len(seg)] += seg
    return out


# --------------------------------------------------------------------------
# envelopes
# --------------------------------------------------------------------------

def rms_env(x: np.ndarray, sr: int = SR, win: float = 0.4, hop: float = 0.05) -> tuple[np.ndarray, np.ndarray]:
    """Short-term RMS in dBFS. Returns (times, dB)."""
    m = x.mean(axis=1) if x.ndim == 2 else x
    h, w = int(hop * sr), int(win * sr)
    p = np.square(m.astype(np.float64))
    c = np.concatenate([[0.0], np.cumsum(p)])
    starts = np.arange(0, max(len(m) - w, 1), h)
    e = (c[np.minimum(starts + w, len(m))] - c[starts]) / w
    t = (starts + w / 2) / sr
    return t, 10 * np.log10(e + 1e-12)


def smooth(y: np.ndarray, n: int) -> np.ndarray:
    if n <= 1:
        return y
    k = np.ones(n) / n
    pad = np.pad(y, (n // 2, n - 1 - n // 2), mode="edge")
    return np.convolve(pad, k, mode="valid")


def last_sound(x: np.ndarray, sr: int = SR, rel_db: float = -50.0, abs_floor: float = -70.0) -> float:
    """Time (s) after which `x` stays below max-level+rel_db (and abs floor)."""
    t, db = rms_env(x, sr, win=0.2, hop=0.02)
    if len(db) == 0:
        return 0.0
    thr = max(db.max() + rel_db, abs_floor)
    above = np.nonzero(db > thr)[0]
    return float(t[above[-1]]) if len(above) else 0.0


def first_sound(x: np.ndarray, sr: int = SR, rel_db: float = -40.0) -> float:
    t, db = rms_env(x, sr, win=0.1, hop=0.01)
    above = np.nonzero(db > db.max() + rel_db)[0]
    return float(t[above[0]]) if len(above) else 0.0


# --------------------------------------------------------------------------
# fade-out detection on the backing track
# --------------------------------------------------------------------------

@dataclass
class Fade:
    start: float              # where the fade begins (s, project time)
    end: float                # where it has reached `floor_db`
    plateau_db: float         # level before the fade
    times: np.ndarray         # gain curve sample times
    gain_db: np.ndarray       # gain (<=0 dB) to apply at those times
    detected: bool = True

    def gain_at(self, t: np.ndarray) -> np.ndarray:
        g = np.interp(t, self.times, self.gain_db, left=0.0, right=self.gain_db[-1])
        return 10 ** (g / 20)

    def envelope_points(self, step: float = 0.1, floor_db: float = -80.0) -> list[tuple[float, float]]:
        """Points for a REAPER volume envelope (linear amplitude)."""
        ts = np.arange(self.start, self.end + step, step)
        pts = [(0.0, 1.0), (max(self.start - 0.001, 0.0), 1.0)]
        for t, g in zip(ts, self.gain_at(ts)):
            pts.append((float(t), float(g) if 20 * np.log10(g + 1e-12) > floor_db else 0.0))
        pts.append((float(self.end + 0.05), 0.0))
        return pts

    def describe(self) -> str:
        return (f"fade {self.start:.2f}s -> {self.end:.2f}s "
                f"({self.end - self.start:.1f}s, plateau {self.plateau_db:.1f} dBFS"
                f"{'' if self.detected else ', NOT detected: using fallback'})")


def detect_fade_out(x: np.ndarray, sr: int = SR, floor_db: float = -60.0,
                    search: float = 45.0, min_drop_db: float = 18.0,
                    min_len: float = 1.5) -> Fade | None:
    """Find the closing fade-out of a (backing) track.

    Fits "flat plateau, then decline" to the smoothed loudness of the last
    `search` seconds and returns the *measured* (monotonic) gain curve from the
    fade start, relative to the plateau. That curve can be applied 1:1 to the
    guitar so both fade identically.
    """
    t, db = rms_env(x, sr, win=0.4, hop=0.05)
    if len(db) < 20:
        return None
    end_i = int(np.nonzero(db > db.max() - 70)[0][-1])
    t, db = t[: end_i + 1], db[: end_i + 1]
    s = smooth(db, 31)                                # ~1.5 s
    lo = int(np.searchsorted(t, t[-1] - search))
    tt, ss = t[lo:], s[lo:]
    if len(tt) < 20:
        return None

    best = None
    # candidate fade starts every 0.25 s; model: plateau P before c, then a
    # straight line in dB after c. Score by squared error.
    step = max(1, int(0.25 / 0.05))
    for c in range(10, len(tt) - 10, step):
        P = float(np.median(ss[:c]))
        y = ss[c:] - P
        x_ = tt[c:] - tt[c]
        k = float(np.dot(x_, y) / (np.dot(x_, x_) + 1e-9))
        if k >= 0:
            continue
        err = np.sum((ss[:c] - P) ** 2) + np.sum((y - k * x_) ** 2)
        if best is None or err < best[0]:
            best = (err, c, P, k)
    if best is None:
        return None
    _, c, P, k = best
    # refine start: last point where the smoothed level is within 1 dB of P
    seg = ss[: c + int(3 / 0.05)]
    near = np.nonzero(seg >= P - 1.0)[0]
    c = int(near[-1]) if len(near) else c
    start = float(tt[c])
    rel = np.minimum.accumulate(np.minimum(ss[c:] - P, 0.0))
    times = tt[c:]
    below = np.nonzero(rel <= floor_db)[0]
    if len(below):
        end = float(times[below[0]])
        times, rel = times[: below[0] + 1], rel[: below[0] + 1]
    else:
        end = float(times[-1])
    rel[-1] = min(rel[-1], floor_db)
    drop = -float(rel[-1])
    if end - start < min_len or drop < min_drop_db:
        return None
    return Fade(start, end, P, np.asarray(times), np.asarray(rel))


def synthetic_fade(start: float, length: float, floor_db: float = -60.0) -> Fade:
    """Fallback fade: equal-power-ish (linear in dB) over `length` seconds."""
    times = np.linspace(start, start + length, 200)
    g = np.linspace(0, floor_db, 200)
    return Fade(start, start + length, 0.0, times, g, detected=False)


def curve_fade(points, slopes=None, step: float = 0.01) -> Fade:
    """Guitar fade drawn by hand: points [[t, dB], ...] (dB <= 0, "-inf" = silence).

    Gains are joined by cubic Hermite segments in linear amplitude, so the
    slope is continuous at every point. `slopes` (linear gain per second, one
    per point) pins the tangents; by default they come from a monotone
    (Fritsch-Carlson) estimate, flat at the first and last point.
    """
    t = np.array([float(p[0]) for p in points])
    if len(t) < 2 or np.any(np.diff(t) <= 0):
        raise ValueError("fade.points needs at least two points with increasing times")
    g = np.array([0.0 if str(p[1]).lower() in ("-inf", "-infinity") else 10 ** (float(p[1]) / 20)
                  for p in points])
    if slopes is None:
        d = np.diff(g) / np.diff(t)
        m = np.zeros_like(g)
        for i in range(1, len(g) - 1):
            if d[i - 1] * d[i] > 0:
                w1, w2 = 2 * np.diff(t)[i] + np.diff(t)[i - 1], np.diff(t)[i] + 2 * np.diff(t)[i - 1]
                m[i] = (w1 + w2) / (w1 / d[i - 1] + w2 / d[i])
    else:
        m = np.array([float(s) for s in slopes])
        if len(m) != len(g):
            raise ValueError("fade.slopes needs one value per point")
    times = np.linspace(t[0], t[-1], int(round((t[-1] - t[0]) / step)) + 1)
    return Fade(float(t[0]), float(t[-1]), 0.0, times, 20 * np.log10(np.maximum(hermite(times, t, g, m), 1e-6)))


def hermite(time: np.ndarray, knots, gains, slopes) -> np.ndarray:
    """Piecewise cubic Hermite curve; 1 before the first knot, last gain after the last."""
    curve = np.ones_like(time, dtype=float)
    for i, (start, stop) in enumerate(zip(knots, knots[1:])):
        part = slice(*np.searchsorted(time, [start, stop]))
        duration = stop - start
        x = (time[part] - start) / duration
        curve[part] = ((1 - x)**2 * ((1 + 2*x)*gains[i] + duration*x*slopes[i])
                       + x**2 * ((3 - 2*x)*gains[i+1] + duration*(x-1)*slopes[i+1]))
    curve[time >= knots[-1]] = gains[-1]
    return curve
