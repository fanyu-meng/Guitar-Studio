"""Audio input without REAPER: stems exported from any DAW.

    stems:
      guitar: guitar.wav          # your part, already processed (amp sim, EQ, ...)
      backing: backing.wav        # everything else (or several entries)
      # click: click.wav          # any other key is treated as backing

All stems must start at the same moment (export them from bar 1 / t=0 of the
session). Relative paths are resolved against the song yaml. The final mix is
the sum of the stems, so it already has every plugin effect: no preview-only
compromise as with `--no-reaper`.
"""
from __future__ import annotations

from pathlib import Path

from .rpp import Item, Track


class StemsProject:
    """Duck-types rpp.Project for the parts the pipeline uses."""

    is_rpp = False

    def __init__(self, stems: dict, base: Path):
        from .audio import duration_of
        if not stems or "guitar" not in stems:
            raise SystemExit("stems: needs at least a `guitar` entry")
        self.base = base
        self.tracks: list[Track] = []
        for idx, (name, path) in enumerate(stems.items()):
            p = Path(path).expanduser()
            if not p.is_absolute():
                p = base / p
            if not p.exists():
                raise FileNotFoundError(f"stem {name!r} not found: {p}")
            length = duration_of(p)
            self.tracks.append(Track(idx, str(name), None, False, False, 1.0,
                                     [Item(position=0.0, length=length, soffs=0.0, source=p)]))
        self.path = self.tracks[0].items[0].source

    @property
    def end(self) -> float:
        return max(t.end for t in self.tracks)

    @property
    def srate(self) -> int:
        return 48000

    def audible_tracks(self) -> list[Track]:
        return list(self.tracks)

    def find_tracks(self, patterns: list[str]) -> list[Track]:
        # the stem keys are the roles: `guitar` is the guitar, whatever the patterns say
        return [t for t in self.tracks if t.name == "guitar"]

    def summary(self) -> str:
        return "\n".join([f"stems (end {self.end:.2f}s)"] +
                         [f"  {t.name:10} {t.items[0].source} ({t.end:.2f}s)" for t in self.tracks])
