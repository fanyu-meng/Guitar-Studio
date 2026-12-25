"""Minimal REAPER .RPP reader / writer.

What we need from a project:
  * the list of tracks (name, mute/solo, volume, items)
  * every item's position / length / source-offset / source file, so we can
    build *analysis* stems in Python (no plugins) for sync + fade detection
  * the ability to write a modified copy (extra volume envelope on the guitar
    track, render settings) that REAPER itself then renders with all FX.
"""
from __future__ import annotations

import base64
import re
import shlex
from dataclasses import dataclass, field
from pathlib import Path


# --------------------------------------------------------------------------
# tokenising / tree
# --------------------------------------------------------------------------

def tokenize(line: str) -> list[str]:
    """Split an RPP line. REAPER quotes with ", ' or ` ."""
    out, i, s = [], 0, line.strip()
    while i < len(s):
        c = s[i]
        if c.isspace():
            i += 1
            continue
        if c in "\"'`":
            j = s.find(c, i + 1)
            if j < 0:
                j = len(s)
            out.append(s[i + 1:j])
            i = j + 1
        else:
            j = i
            while j < len(s) and not s[j].isspace():
                j += 1
            out.append(s[i:j])
            i = j
    return out


@dataclass
class Node:
    tag: str
    head: list[str]                       # tokens after the tag on the "<TAG ..." line
    children: list = field(default_factory=list)   # str (raw line) or Node
    raw_head: str = ""

    # convenience -------------------------------------------------------
    def nodes(self, tag: str | None = None):
        return [c for c in self.children if isinstance(c, Node) and (tag is None or c.tag == tag)]

    def lines(self):
        return [c for c in self.children if isinstance(c, str)]

    def get(self, key: str) -> list[str] | None:
        for c in self.children:
            if isinstance(c, str):
                t = tokenize(c)
                if t and t[0] == key:
                    return t[1:]
        return None

    def set_line(self, key: str, value: str):
        for i, c in enumerate(self.children):
            if isinstance(c, str):
                t = tokenize(c)
                if t and t[0] == key:
                    indent = c[: len(c) - len(c.lstrip())]
                    self.children[i] = f"{indent}{key} {value}"
                    return
        self.children.insert(0, f"  {key} {value}")

    def dump(self, indent: int = 0) -> str:
        pad = "  " * indent
        out = [pad + "<" + (self.raw_head or self.tag)]
        for c in self.children:
            if isinstance(c, Node):
                out.append(c.dump(indent + 1))
            else:
                out.append(pad + "  " + c.strip())
        out.append(pad + ">")
        return "\n".join(out)


def parse(text: str) -> Node:
    root = Node("ROOT", [])
    stack = [root]
    for line in text.splitlines():
        st = line.strip()
        if not st:
            continue
        if st.startswith("<"):
            toks = tokenize(st[1:])
            n = Node(toks[0] if toks else "", toks[1:], raw_head=st[1:])
            stack[-1].children.append(n)
            stack.append(n)
        elif st == ">":
            if len(stack) > 1:
                stack.pop()
        else:
            stack[-1].children.append(st)
    if len(root.children) == 1 and isinstance(root.children[0], Node):
        return root.children[0]
    return root


# --------------------------------------------------------------------------
# model
# --------------------------------------------------------------------------

@dataclass
class Item:
    position: float
    length: float
    soffs: float
    source: Path | None
    volume: float = 1.0
    muted: bool = False
    playrate: float = 1.0
    fadein: float = 0.0
    fadeout: float = 0.0
    source_kind: str = ""


@dataclass
class Track:
    index: int
    name: str
    node: Node
    muted: bool
    solo: bool
    volume: float
    items: list[Item]
    folder_depth: int = 0

    @property
    def end(self) -> float:
        return max((i.position + i.length for i in self.items), default=0.0)


def _f(tokens, i, default=0.0):
    try:
        return float(tokens[i])
    except (TypeError, IndexError, ValueError):
        return default


def _active_take_source(item: Node) -> tuple[Node | None, float, float]:
    """Return (SOURCE node, take SOFFS, take volume) of the active take.

    Takes after the first are introduced by a bare `TAKE` (or `TAKE SEL`) line;
    lines/nodes following it belong to that take.
    """
    takes: list[dict] = [{"src": None, "soffs": None, "vol": None, "sel": False}]
    for c in item.children:
        if isinstance(c, str):
            t = tokenize(c)
            if not t:
                continue
            if t[0] == "TAKE":
                takes.append({"src": None, "soffs": None, "vol": None, "sel": "SEL" in t[1:]})
            elif t[0] == "SOFFS":
                takes[-1]["soffs"] = _f(t, 1)
            elif t[0] == "VOLPAN" and len(takes) == 1:
                # item VOLPAN: item-vol pan take-vol panlaw (take-vol is take 1's)
                takes[-1]["vol"] = _f(t, 3, 1.0)
            elif t[0] == "TAKEVOLPAN":
                # later takes: pan vol panlaw
                takes[-1]["vol"] = _f(t, 2, 1.0)
        elif isinstance(c, Node) and c.tag == "SOURCE" and takes[-1]["src"] is None:
            takes[-1]["src"] = c
    sel = next((t for t in takes if t["sel"]), takes[0])
    return sel["src"], sel["soffs"] or 0.0, sel["vol"] if sel["vol"] is not None else 1.0


def _source_file(src: Node | None, base: Path) -> tuple[Path | None, str, float]:
    """Resolve the media file of a SOURCE node (descends into SECTION sources)."""
    extra_offset = 0.0
    while src is not None:
        kind = src.head[0] if src.head else ""
        if kind == "SECTION":
            extra_offset += _f(src.get("STARTPOS"), 0)
            inner = src.nodes("SOURCE")
            src = inner[0] if inner else None
            continue
        f = src.get("FILE")
        if not f:
            return None, kind, extra_offset
        p = Path(f[0])
        if not p.is_absolute():
            p = base / p
        return p, kind, extra_offset
    return None, "", extra_offset


class Project:
    is_rpp = True

    def __init__(self, path: str | Path):
        self.path = Path(path).expanduser()
        self.text = self.path.read_text(encoding="utf-8", errors="replace")
        self.root = parse(self.text)
        self.base = self.path.parent
        self.tracks = self._read_tracks()

    # ------------------------------------------------------------------
    def _read_tracks(self) -> list[Track]:
        tracks = []
        depth = 0
        for idx, tn in enumerate(self.root.nodes("TRACK")):
            name = (tn.get("NAME") or [""])[0] or f"Track {idx + 1}"
            ms = tn.get("MUTESOLO") or ["0", "0", "0"]
            vp = tn.get("VOLPAN") or ["1", "0"]
            isbus = tn.get("ISBUS") or ["0", "0"]
            items = []
            for itn in tn.nodes("ITEM"):
                src, take_soffs, take_vol = _active_take_source(itn)
                f, kind, extra = _source_file(src, self.base)
                vp_i = itn.get("VOLPAN") or ["1", "0", "1"]
                items.append(Item(
                    position=_f(itn.get("POSITION"), 0),
                    length=_f(itn.get("LENGTH"), 0),
                    soffs=take_soffs + extra,
                    source=f,
                    volume=_f(vp_i, 0, 1.0) * take_vol,
                    muted=(itn.get("MUTE") or ["0"])[0] == "1",
                    playrate=_f(itn.get("PLAYRATE"), 0, 1.0),
                    fadein=_f(itn.get("FADEIN"), 1),
                    fadeout=_f(itn.get("FADEOUT"), 1),
                    source_kind=kind,
                ))
            tracks.append(Track(idx, name, tn, ms[0] == "1", ms[1] not in ("0", ""),
                                _f(vp, 0, 1.0), items, depth))
            depth += int(_f(isbus, 1, 0))
        return tracks

    @property
    def end(self) -> float:
        return max((t.end for t in self.tracks), default=0.0)

    @property
    def srate(self) -> int:
        s = self.root.get("SAMPLERATE")
        return int(_f(s, 0, 48000)) or 48000

    def audible_tracks(self) -> list[Track]:
        any_solo = any(t.solo for t in self.tracks)
        return [t for t in self.tracks if not t.muted and (t.solo or not any_solo)]

    def find_tracks(self, patterns: list[str]) -> list[Track]:
        rx = [re.compile(p, re.I) for p in patterns]
        return [t for t in self.tracks if any(r.search(t.name) for r in rx)]

    def summary(self) -> str:
        rows = [f"{self.path.name}  (end {self.end:.2f}s, {self.srate} Hz)"]
        for t in self.tracks:
            flags = ("M" if t.muted else "-") + ("S" if t.solo else "-")
            rows.append(f"  [{t.index:2d}] {flags} {t.name!r:28} vol={t.volume:.2f} "
                        f"items={len(t.items)} end={t.end:.2f}s")
            for it in t.items:
                rows.append(f"        @{it.position:8.3f}s len={it.length:7.3f}s "
                            f"{(it.source.name if it.source else it.source_kind or '?')}"
                            f"{' (muted)' if it.muted else ''}")
        return "\n".join(rows)


# --------------------------------------------------------------------------
# writing render copies
# --------------------------------------------------------------------------

# 'evaw' + 24 bit + flags : WAV, 24-bit PCM (what REAPER itself writes)
WAV24_CFG = base64.b64encode(b"evaw\x18\x00\x01").decode()


def volume_envelope(points: list[tuple[float, float]]) -> Node:
    """Track volume envelope (post-FX, linear amplitude, linear shape)."""
    env = Node("VOLENV2", [], raw_head="VOLENV2")
    env.children += ["ACT 1 -1", "VIS 1 1 1", "LANEHEIGHT 0 0", "ARM 0", "DEFSHAPE 0 -1 -1"]
    env.children += [f"PT {t:.6f} {max(v, 0.0):.8f} 0" for t, v in points]
    return env


def write_render_copy(project: Project, out_rpp: Path, render_dir: Path, render_name: str,
                      guitar_tracks: list[Track] | None = None,
                      guitar_gain: list[tuple[float, float]] | None = None,
                      mute_tracks: list[Track] | None = None,
                      srate: int = 48000, guitar_volume: float = 1.0,
                      master_volume: float = 1.0) -> Path:
    """Write a copy of the project that renders the whole project to WAV.

    The copy must live next to the original so relative media paths resolve.
    `guitar_gain` (time, linear gain) is written as an extra volume envelope on
    each guitar track (replacing an existing post-FX volume envelope).
    `guitar_volume` scales the guitar tracks' fader, `master_volume` the master
    fader (headroom, so the fixed-point render file never clips).
    """
    root = parse(project.text)
    tracks = root.nodes("TRACK")
    for tr in mute_tracks or []:
        n = tracks[tr.index]
        ms = n.get("MUTESOLO") or ["0", "0", "0"]
        ms[0] = "1"
        n.set_line("MUTESOLO", " ".join(ms))
    if guitar_volume != 1.0:
        for tr in guitar_tracks or []:
            n = tracks[tr.index]
            vp = n.get("VOLPAN") or ["1", "0", "-1", "-1", "1"]
            vp[0] = f"{_f(vp, 0, 1.0) * guitar_volume:.8f}"
            n.set_line("VOLPAN", " ".join(vp))
    if master_volume != 1.0:
        mv = root.get("MASTER_VOLUME") or ["1", "0", "-1", "-1", "1"]
        mv[0] = f"{_f(mv, 0, 1.0) * master_volume:.8f}"
        root.set_line("MASTER_VOLUME", " ".join(mv))
    if guitar_gain:
        for tr in guitar_tracks or []:
            n = tracks[tr.index]
            n.children = [c for c in n.children if not (isinstance(c, Node) and c.tag == "VOLENV2")]
            env = volume_envelope(guitar_gain)
            first_item = next((i for i, c in enumerate(n.children)
                               if isinstance(c, Node) and c.tag == "ITEM"), len(n.children))
            n.children.insert(first_item, env)

    render_dir.mkdir(parents=True, exist_ok=True)
    root.set_line("RENDER_FILE", _q(str(render_dir)))
    root.set_line("RENDER_PATTERN", _q(render_name))
    root.set_line("RENDER_FMT", "0 2 0")
    root.set_line("RENDER_1X", "0")
    root.set_line("RENDER_RANGE", "1 0 0 0 1000")     # entire project
    root.set_line("RENDER_RESAMPLE", "3 0 1")
    root.set_line("RENDER_ADDTOPROJ", "0")
    root.set_line("RENDER_STEMS", "0")                 # master mix
    root.set_line("RENDER_DITHER", "0")
    root.set_line("RENDER_SRATE", str(srate))
    root.children = [c for c in root.children if not (isinstance(c, Node) and c.tag == "RENDER_CFG")]
    cfg = Node("RENDER_CFG", [], raw_head="RENDER_CFG")
    cfg.children.append(WAV24_CFG)
    root.children.insert(0, cfg)
    out_rpp.write_text(root.dump() + "\n", encoding="utf-8")
    return out_rpp


def _q(s: str) -> str:
    for q in ('"', "'", "`"):
        if q not in s:
            return f"{q}{s}{q}"
    return shlex.quote(s)
