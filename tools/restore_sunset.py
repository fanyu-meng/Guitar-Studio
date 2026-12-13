"""Replace the extra GCS guitar envelope in the original 黄昏 REAPER render.

Run `python tools/restore_sunset.py` from the worktree. The unmastered
render, RPP and its original media must still be available. The restored
file keeps the full timeline for `gcs make ... --mix export/work/restored.wav`.
Use `--fast-fade` for the short guitar tail in export/v2/work/fast_fade.wav.
"""
import argparse
from pathlib import Path
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from gcs import audio, rpp, sunset  # noqa: E402

SR = 44100
PROJECT = ROOT.parent / "黄昏"
OUTPUT = ROOT / "export/work/restored.wav"
FAST_OUTPUT = ROOT / "export/v2/work/fast_fade.wav"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fast-fade", action="store_true", help="Fade the guitar to silence at 50.5 s")
    args = parser.parse_args()
    output = FAST_OUTPUT if args.fast_fade else OUTPUT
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

    # Add the difference between envelopes only to the centred guitar. No
    # division by a near-zero fade, no gain on the stereo backing.
    target = sunset.fast_fade(time) if args.fast_fade else 1.0
    mix[:n] += (lead * (target - envelope))[:, None]
    peak = np.max(np.abs(mix))
    if not np.isfinite(peak) or peak >= 1:
        raise ValueError(f"Unsafe sample peak {peak}")
    output.parent.mkdir(parents=True, exist_ok=True)
    audio.save_wav(output, mix, SR)
    print(f"{output}: {len(mix)} samples, {len(mix)/SR:.6f}s, 44.1 kHz, 24-bit")
    print(f"Alignment residual {20*np.log10(rms):.1f} dBFS RMS, peak {20*np.log10(peak):.2f} dBFS")


if __name__ == "__main__":
    main()
