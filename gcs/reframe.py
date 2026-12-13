"""Keyframed reframing edit, described as data in the song yaml under `edit:`.

Instead of one static fit per output format, every output frame is composed
from one or more *panels*. Each panel shows a crop of the source frame whose
centre and width follow keyframes, so one take can be cut like a multi-camera
edit: push in on the fretting hand, cut wide, split the portrait version into
neck + picking hand, and so on.

All times are **project seconds** (REAPER t=0), so an edit stays valid if the
audio/video sync offset is re-measured. Crop coordinates are source pixels in
display orientation, top-left origin: ``[centre_x, centre_y, crop_width]``.

Keyframes are ``[[t, value], ...]``. Values are eased (smoothstep) from one key
to the next; after the last key the last value holds. Two keys with the same
time make a hard cut. A plain number or ``[x, y, w]`` is a constant.

See examples in songs/*.yaml and README ("Keyframed edits").
"""
from __future__ import annotations

import ctypes as ct
import platform
import subprocess as sp
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image

from . import titles
from .video import ENCODE, VideoInfo, color_chain

# Full-range planar 16-bit G,B,R straight from the HLG signal (for grade: natural).
HLG_DECODE = "zscale=min=bt2020nc:pin=bt2020:m=gbr:p=bt2020,format=gbrp16le"


# --------------------------------------------------------------------------
# keyframes
# --------------------------------------------------------------------------

def ease(t: float, start: float, end: float) -> float:
    u = min(1., max(0., (t - start) / (end - start)))
    return u * u * (3 - 2 * u)


def is_keys(spec) -> bool:
    return isinstance(spec, (list, tuple)) and len(spec) > 0 and all(
        isinstance(k, (list, tuple)) and len(k) == 2 for k in spec)


def at(spec, t: float):
    """Evaluate a constant or a keyframe list at project time t."""
    if not is_keys(spec):
        return spec
    keys = spec
    if t < keys[0][0]:
        return keys[0][1]
    for (a, x), (b, y) in zip(keys, keys[1:]):
        if t < b:
            if isinstance(x, (list, tuple)):
                u = ease(t, a, b)
                return tuple(p + (q - p) * u for p, q in zip(x, y))
            return x + (y - x) * ease(t, a, b)
    return keys[-1][1]


# --------------------------------------------------------------------------
# layouts
# --------------------------------------------------------------------------

@dataclass
class Panel:
    at: tuple[int, int]
    size: tuple[int, int]
    spec: dict

    def view(self, t: float) -> tuple[float, float, float]:
        s = self.spec
        if "crop" in s:
            x, y, w = at(s["crop"], t)
        else:
            x, w = at(s["x"], t), at(s["w"], t)
            if "bottom" in s:       # crop's lower edge pinned to this source row
                y = at(s["bottom"], t) - w * self.size[1] / self.size[0] / 2
            else:
                y = at(s["y"], t)
        return float(x), float(y), float(w)


@dataclass
class Layout:
    background: tuple[int, int, int]
    panels: list[Panel]


def parse_layout(spec: dict, size: tuple[int, int]) -> Layout:
    if "panels" not in spec:            # a single full-frame panel
        spec = {"panels": [spec]}
    panels = [Panel(tuple(p.get("at", (0, 0))), tuple(p.get("size", size)), p) for p in spec["panels"]]
    return Layout(tuple(spec.get("background", (0, 0, 0))), panels)


class Variant:
    """One output format (e.g. landscape 1920x1080) with a layout timeline."""

    def __init__(self, name: str, spec: dict, layouts: dict):
        self.name = name
        self.size = tuple(spec["size"])

        def resolve(ref):
            return parse_layout(layouts[ref] if isinstance(ref, str) else ref, self.size)

        self.default = resolve(spec["layout"])
        self.segments = [(float(s["from"]), float(s["to"]), resolve(s["layout"]))
                         for s in spec.get("segments", [])]
        self.title = spec.get("title")      # {at: [x, y], width: px}

    def layout(self, t: float) -> Layout:
        for a, b, lay in self.segments:
            if a <= t < b:
                return lay
        return self.default

    def views(self, t: float):
        """Every (output size, source view) pair this variant uses at t (for checks)."""
        return [(p.size, p.view(t)) for p in self.layout(t).panels]


# --------------------------------------------------------------------------
# camera: decode, grade, crop
# --------------------------------------------------------------------------

class Camera:
    """Holds the current source frame as RGBA and cuts views out of it.

    grade "natural" (HLG input only) uses a gentle single-curve HLG->SDR
    mapping that keeps skin tones; anything else uses the ffmpeg tone-mapping
    chain from video.color_chain. On macOS both steps run through Accelerate
    (reframe.cpp); elsewhere numpy/Pillow do the same maths.
    """

    def __init__(self, info: VideoInfo, vcfg: dict, grade: str, work: Path, accel: bool | None = None):
        self.W, self.H = info.display_size
        self.natural = grade == "natural" and info.transfer == "arib-std-b67"
        if grade == "natural" and not self.natural:
            print("[gcs] grade 'natural' needs an HLG source; using the ffmpeg chain instead")
        self.decode = HLG_DECODE if self.natural else color_chain(info, vcfg) + ",format=rgba"
        self.frame_bytes = self.W * self.H * (6 if self.natural else 4)
        self.frame = np.empty((self.H, self.W, 4), np.uint8)
        self.lib = None
        if accel is None:
            accel = platform.system() == "Darwin"
        if accel:
            self.lib = _load_accel(work)

    # -- input -------------------------------------------------------------
    def develop(self, buf: bytes):
        if len(buf) != self.frame_bytes:
            raise ValueError("incomplete video frame")
        if not self.natural:
            self.frame[...] = np.frombuffer(buf, np.uint8).reshape(self.H, self.W, 4)
        elif self.lib:
            if self.lib.grade(buf, self.frame.ctypes.data, self.W, self.H):
                raise RuntimeError("vImage colour pass failed")
        else:
            self.frame[...] = grade_natural(np.frombuffer(buf, np.uint16).reshape(3, self.H, self.W))

    def at(self, movie: Path, t: float):
        raw = sp.check_output(["ffmpeg", "-v", "error", "-ss", f"{t:.5f}", "-i", str(movie),
                               "-frames:v", "1", "-vf", self.decode, "-f", "rawvideo", "-"])
        self.develop(raw)

    # -- output ------------------------------------------------------------
    def shot(self, size, view) -> Image.Image:
        w, h = size
        x, y, sw = view
        if self.lib:
            px = np.empty((h, w, 4), np.uint8)
            if self.lib.shot(self.frame.ctypes.data, self.W, self.H, px.ctypes.data, w, h, x, y, sw):
                raise RuntimeError("vImage reframing failed")
            return Image.fromarray(px)
        s = w / sw
        src = Image.fromarray(self.frame)
        return src.transform((w, h), Image.Transform.AFFINE,
                             (1 / s, 0, x - w / (2 * s), 0, 1 / s, y - h / (2 * s)),
                             resample=Image.Resampling.BICUBIC)

    def compose(self, variant: Variant, t: float) -> Image.Image:
        lay = variant.layout(t)
        if len(lay.panels) == 1 and lay.panels[0].size == variant.size and lay.panels[0].at == (0, 0):
            return self.shot(variant.size, lay.panels[0].view(t))
        im = Image.new("RGBA", variant.size, (*lay.background, 255))
        for p in lay.panels:
            im.paste(self.shot(p.size, p.view(t)), p.at)
        return im


def grade_natural(gbr: np.ndarray) -> np.ndarray:
    """numpy version of reframe.cpp grade() (same constants)."""
    g, b, r = (c.astype(np.float32) / 257 for c in gbr)
    luma = .2627 * r + .6780 * g + .0593 * b
    v = luma / 255
    grey = luma - 8 - 4 * v + 8 * v * v

    def byte(x):
        return np.clip(x + .5, 0, 255).astype(np.uint8)

    out = np.empty((*luma.shape, 4), np.uint8)
    out[..., 0] = byte(grey + 1.14 * (r - luma) + .075 * (g - b))
    out[..., 1] = byte(grey + 1.1 * (g - luma))
    out[..., 2] = byte(grey + 1.11 * (b - luma))
    out[..., 3] = 255
    return out


def _load_accel(work: Path):
    lib = work / "reframe.dylib"
    cpp = Path(__file__).with_suffix(".cpp")
    try:
        if not lib.exists() or lib.stat().st_mtime < cpp.stat().st_mtime:
            sp.run(["clang++", "-O3", "-ffast-math", "-std=c++17", "-dynamiclib", str(cpp),
                    "-framework", "Accelerate", "-o", str(lib)], check=True, capture_output=True)
        dll = ct.CDLL(str(lib.resolve()))
    except (OSError, sp.CalledProcessError, FileNotFoundError) as e:
        print(f"[gcs] Accelerate fast path unavailable ({e.__class__.__name__}); using numpy/Pillow")
        return None
    dll.grade.argtypes = [ct.c_void_p, ct.c_void_p, ct.c_int, ct.c_int]
    dll.shot.argtypes = [ct.c_void_p, ct.c_int, ct.c_int, ct.c_void_p, ct.c_int, ct.c_int,
                         ct.c_float, ct.c_float, ct.c_float]
    return dll


# --------------------------------------------------------------------------
# titles and covers
# --------------------------------------------------------------------------

class Title:
    def __init__(self, spec: dict | None, job: dict, variants: list[Variant], fonts: dict):
        self.spec = spec or {}
        self.art = {}
        if not spec:
            return
        for v in variants:
            if v.title:
                self.art[v.name] = titles.lettering(job["song"], job["artist"], v.title["width"],
                                                    self.spec, fonts)

    def draw(self, im: Image.Image, variant: Variant, t: float):
        art = self.art.get(variant.name)
        if art is None:
            return
        fi = self.spec.get("fade_in", [0.12, 1.10])
        fo = self.spec.get("fade_out", [3.8, 5.02])
        if t >= fo[1]:
            return
        opacity = ease(t, *fi) * (1 - ease(t, *fo))
        rise = self.spec.get("rise", 22)
        x, y = variant.title["at"]
        label = art.copy()
        label.putalpha(art.getchannel("A").point(lambda a: round(a * opacity)))
        im.alpha_composite(label, (x, y + round(rise * (1 - ease(t, .1, 1.6)))))


def covers(cam: Camera, src: Path, out: Path, job: dict, specs: list[dict], fonts: dict,
           title_spec: dict | None, v_offset: float, log) -> None:
    """Covers from explicit frames/crops. Times: project `t` or source-video `source_t`."""
    for c in specs:
        size = tuple(c["size"])
        ts = c["source_t"] if "source_t" in c else v_offset + c["t"]
        cam.at(src, ts)
        im = cam.shot(size, c["crop"])
        ttl = c.get("title")
        if ttl:
            x, y = ttl["at"]
            width = ttl["width"]
            shade = c.get("shade", 63)
            if shade:   # feathered dark ellipse behind the lettering, away from the hands
                yy, xx = np.ogrid[:size[1], :size[0]]
                e = np.maximum(0, 1 - ((xx - x - width * .45) / (width * 1.21)) ** 2
                               - ((yy - y - width * .47) / (width * .80)) ** 2)
                wash = Image.new("RGBA", size, (9, 10, 17))
                wash.putalpha(Image.fromarray((e * shade).astype("uint8")))
                im.alpha_composite(wash)
            im.alpha_composite(titles.lettering(job["song"], job["artist"], width, title_spec or {}, fonts),
                               (x, y))
        im.convert("RGB").save(out / f"cover_{c['name']}.jpg", quality=96, subsampling=0)
        log(f"cover_{c['name']}.jpg from source t={ts:.2f}s")


# --------------------------------------------------------------------------
# starting point for a new song
# --------------------------------------------------------------------------

def phrase_starts(x: np.ndarray, sr: int, drop_db: float = 8.0, min_rest: float = 0.1,
                  min_gap: float = 2.0) -> list[float]:
    """Project times where the guitar comes back after a breath: natural places for a cut.

    A "breath" is >= min_rest seconds more than drop_db below the median playing level.
    """
    from .audio import rms_env
    t, db = rms_env(x, sr, win=0.1, hop=0.05)
    playing = db[db > db.max() - 40]
    if not len(playing):
        return []
    level = float(np.median(playing)) - drop_db
    hop = float(t[1] - t[0]) if len(t) > 1 else 0.05
    starts, quiet = [], min_rest
    for ti, d in zip(t, db):
        if d > level:
            if quiet >= min_rest and (not starts or ti - starts[-1] >= min_gap):
                starts.append(round(float(ti), 2))
            quiet = 0.0
        else:
            quiet += hop
    return starts


def template(cuts: list[float], W: int, H: int, fps: int = 30) -> str:
    """yaml text for an `edit:` block: a full-frame landscape key at every cut and a
    centred portrait crop. Replace the crops with the framing you want."""
    lw = W
    pw = min(W, int(H * 9 / 16) - 2)        # full height minus a pixel of margin
    rows = ["edit:",
            f"  fps: {fps}",
            "  landscape:",
            "    size: [1920, 1080]",
            "    layout:",
            "      crop:   # [project s, [centre_x, centre_y, width]]: repeat a time for a hard cut"]
    times = [0.0] + [c for c in cuts if c > 0.5]
    for a, b in zip(times, times[1:] + [None]):
        rows.append(f"        - [{a}, [{W // 2}, {H // 2}, {lw}]]")
        if b is not None:
            rows.append(f"        - [{b}, [{W // 2}, {H // 2}, {lw}]]")
    rows += ["  vertical:",
             "    size: [1080, 1920]",
             "    layout:",
             f"      x: [{', '.join(f'[{a}, {W // 2}]' for a in times)}]",
             f"      w: {pw}",
             f"      bottom: {H - 1}"]
    return "\n".join(rows) + "\n"


# --------------------------------------------------------------------------
# render
# --------------------------------------------------------------------------

def encoder(path: Path, size, wav: Path, dur: float, fps: float, fade: dict):
    w, h = size
    fi = fade.get("in", 0.46)
    fo = fade.get("out", 3.14)
    tail = fade.get("black_tail", 0.26)
    filters = ("scale=out_color_matrix=bt709:out_range=tv:flags=accurate_rnd+full_chroma_int,"
               "format=yuv420p,setparams=range=tv:color_primaries=bt709:color_trc=bt709:colorspace=bt709")
    if fi:
        filters += f",fade=in:st=0:d={fi}"
    if fo:
        filters += f",fade=out:st={dur - fo - tail:.5f}:d={fo}"
    return sp.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgba",
                     "-s", f"{w}x{h}", "-r", str(fps), "-i", "-", "-i", str(wav),
                     "-filter_threads", "2", "-vf", filters, "-map", "0:v", "-map", "1:a",
                     "-map_metadata", "-1", "-t", str(dur), *ENCODE, "-threads:v", "3",
                     "-x264-params", "rc-lookahead=14:sync-lookahead=4", str(path)], stdin=sp.PIPE)


def load_spec(job: dict) -> dict:
    spec = job["edit"]
    if isinstance(spec, str):           # edit: path/to/edit.yaml (relative to the song file)
        import yaml
        p = Path(spec).expanduser()
        if not p.is_absolute():
            p = Path(job["_path"]).parent / p
        spec = yaml.safe_load(p.read_text(encoding="utf-8"))
    return spec


def variants_of(spec: dict) -> list[Variant]:
    layouts = spec.get("layouts", {})
    return [Variant(name, spec[name], layouts) for name in ("landscape", "vertical") if name in spec]


def check_views(spec: dict, info: VideoInfo, dur: float) -> list[str]:
    """Report crops that leave the source frame (would show stretched edge pixels)."""
    W, H = info.display_size
    problems = []
    for v in variants_of(spec):
        bad = []
        for i in range(0, int(dur * 10)):
            t = i / 10
            for (w, h), (cx, cy, sw) in v.views(t):
                dx, dy = sw / 2, sw / 2 * h / w
                if not (0 <= cx - dx and cx + dx <= W and 0 <= cy - dy and cy + dy <= H):
                    bad.append((t, cx, cy, sw))
                    break
        if bad:
            t, cx, cy, sw = bad[0]
            problems.append(f"{v.name}: crop leaves the {W}x{H} frame at {len(bad)} of {int(dur * 10)} checked "
                            f"times, first at t={t:.1f}s (centre {cx:.0f},{cy:.0f}, width {sw:.0f})")
    return problems


def render(src: Path, info: VideoInfo, offset: float, dur: float, mastered: Path, out: Path,
           job: dict, cfg: dict, log) -> dict[str, Path]:
    spec = load_spec(job)
    if offset < 0:
        raise ValueError("the video starts after project t=0; set timeline.start later than "
                         f"{-offset:.2f}s or use the default edit")
    fps = spec.get("fps") or round(info.fps)
    variants = variants_of(spec)
    if not variants:
        raise ValueError("edit: needs a `landscape` and/or `vertical` section")
    for p in check_views(spec, info, dur)[:5]:
        log("!! " + p)
    work = out / "work"
    work.mkdir(parents=True, exist_ok=True)
    vcfg = cfg["video"]
    fonts = {**(vcfg.get("fonts") or {}), **(spec.get("fonts") or {})}
    cam = Camera(info, vcfg, spec.get("grade", "ffmpeg"), work, accel=spec.get("accelerate"))
    title = Title(spec.get("title"), job, variants, fonts)
    if spec.get("covers"):
        covers(cam, src, out, job, spec["covers"], fonts, spec.get("title"), offset, log)
    base = f"{job['song']}-{job['artist']}"
    names = {"landscape": "16x9", "vertical": "9x16"}
    files = {v.name: out / f"{base}_{names.get(v.name, v.name)}.mp4" for v in variants}
    count = round(dur * fps)
    log(f"rendering {', '.join(files)} from {count} shared frames at {fps} fps "
        f"({'Accelerate' if cam.lib else 'numpy/Pillow'}, grade {'natural' if cam.natural else 'ffmpeg'})")
    fade = spec.get("fade", {"in": vcfg.get("fade_in", 1.0), "out": vcfg.get("fade_out", 2.0), "black_tail": 0})
    encs = {v.name: encoder(files[v.name], v.size, mastered, dur, fps, fade) for v in variants}
    with sp.Popen(["ffmpeg", "-v", "error", "-threads", "3", "-filter_threads", "2", "-ss", str(offset),
                   "-i", str(src), "-map", "0:v:0", "-vf", f"fps={fps}," + cam.decode,
                   "-frames:v", str(count), "-f", "rawvideo", "-"], stdout=sp.PIPE) as dec:
        try:
            for i in range(count):
                t = i / fps
                buf = dec.stdout.read(cam.frame_bytes)
                if len(buf) < cam.frame_bytes:      # source ran out: hold the last frame
                    log(f"!! video ends {count - i} frames early; holding the last frame")
                    buf = None
                if buf:
                    cam.develop(buf)
                for v in variants:
                    im = cam.compose(v, t)
                    title.draw(im, v, t)
                    encs[v.name].stdin.write(im.tobytes())
                if i % 150 == 0:
                    log(f"  {t:.0f} / {dur:.0f} s")
        finally:
            for e in encs.values():
                e.stdin.close()
            codes = [e.wait() for e in encs.values()]
    if dec.returncode or any(codes):
        raise RuntimeError(f"video process error {dec.returncode, codes}")
    return files
