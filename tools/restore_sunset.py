"""Undo the extra GCS guitar envelope in the original 黄昏 REAPER render.

Run `python tools/restore_sunset.py` from the worktree. The unmastered
render, RPP and its original media must still be available. The restored
file keeps the full timeline for `gcs make ... --mix export/work/restored.wav`.
"""
from pathlib import Path
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from gcs import audio, rpp  # noqa: E402

SR = 44100
PROJECT = ROOT.parent / "黄昏"
OUTPUT = ROOT / "export/work/restored.wav"


def main():
    project = rpp.Project(PROJECT / "黄昏.RPP")
    backing, guitar = project.tracks
    item, = guitar.items
    mix = audio.load(PROJECT / "export/work/gcs_mix.wav", SR)
    if len(mix) != round(project.end * SR) or item.position != 0:
        raise ValueError("Unexpected project bounds or guitar position")

    # GCS analysed the backing at 48 kHz, then wrote linear amplitude points
    # every 100 ms. Evaluate those same points on REAPER's 44.1 kHz grid.
    fade = audio.detect_fade_out(audio.mix_tracks(project, [backing]))
    if fade is None or abs(fade.start - 40.25) > 0.001:
        raise ValueError("Cannot reproduce the original GCS envelope")
    times, gains = zip(*fade.envelope_points(floor_db=-60))
    start = round(item.soffs * SR)
    n = round(item.length * SR)
    take = audio.load(item.source, SR, mono=True)[start:start + n, 0]
    time = np.arange(n) / SR
    envelope = np.interp(time, times, gains)
    # This project's REAPER shape 1 is quadratic. Verify it by nulling the
    # isolated centre signal against the two known fades before changing it.
    progress = np.clip((time - item.length + item.fadeout) / item.fadeout, 0, 1)
    lead = take * (item.volume * guitar.volume) * (1 - progress ** 2)
    bed = audio.mix_tracks(project, [backing], SR)[:n]
    check = slice(SR, n)  # skip the backing item's short opening fade
    error = (mix[:n] - bed).mean(axis=1) - lead * envelope
    rms = np.sqrt(np.mean(error[check] ** 2))
    if not np.isfinite(rms) or rms > 2e-5:
        raise ValueError(f"Original mix does not null against this take ({rms=})")

    # Add only the missing fraction of the centred guitar. No division by a
    # near-zero fade, no gain on the backing, no edits outside the overlap.
    mix[:n] += (lead * (1 - envelope))[:, None]
    peak = np.max(np.abs(mix))
    if not np.isfinite(peak) or peak >= 1:
        raise ValueError(f"Unsafe sample peak {peak}")
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    audio.save_wav(OUTPUT, mix, SR)
    print(f"{OUTPUT}: {len(mix)} samples, {len(mix)/SR:.6f}s, 44.1 kHz, 24-bit")
    print(f"Alignment residual {20*np.log10(rms):.1f} dBFS RMS, peak {20*np.log10(peak):.2f} dBFS")


if __name__ == "__main__":
    main()
