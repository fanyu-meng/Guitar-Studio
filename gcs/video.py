"""ffmpeg video assembly: sync trim, HDR->SDR, clean-up, fades, titles."""
from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from pathlib import Path


@dataclass
class VideoInfo:
    width: int
    height: int
    fps: float
    duration: float
    transfer: str
    rotation: int
    audio_streams: list[int]

    @property
    def hdr(self) -> bool:
        return self.transfer in ("arib-std-b67", "smpte2084")

    @property
    def display_size(self) -> tuple[int, int]:
        return (self.height, self.width) if self.rotation in (90, 270) else (self.width, self.height)


def probe(path: str | Path) -> VideoInfo:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json",
                          str(path)], capture_output=True, text=True, check=True).stdout
    j = json.loads(out)
    v = next(s for s in j["streams"] if s["codec_type"] == "video")
    num, den = (v.get("avg_frame_rate") or v.get("r_frame_rate") or "30/1").split("/")
    rot = 0
    for sd in v.get("side_data_list", []):
        if "rotation" in sd:
            rot = int(sd["rotation"]) % 360
    rot = int(v.get("tags", {}).get("rotate", rot)) % 360
    # only streams ffmpeg can decode (iPhone adds an 'apac' spatial track)
    auds = [s["index"] for s in j["streams"]
            if s["codec_type"] == "audio" and s.get("codec_name") not in (None, "none", "apac")]
    return VideoInfo(int(v["width"]), int(v["height"]), float(num) / float(den or 1),
                     float(j["format"]["duration"]), v.get("color_transfer", ""), abs(rot), auds)


def color_chain(info: VideoInfo, cfg: dict) -> str:
    """HDR (iPhone HLG / Dolby Vision 8.4) -> SDR BT.709.

    Phones record HDR by default; most platforms (and phone players inside
    WeChat / 小红书) show HDR uploads washed-out or inconsistent, so we deliver
    a properly tone-mapped SDR master instead.
    """
    if not info.hdr or not cfg.get("tonemap", True):
        return "format=yuv420p"
    tin = info.transfer
    npl = cfg.get("tonemap_npl", 180)
    algo = cfg.get("tonemap_algo", "mobius")
    param = cfg.get("tonemap_param")
    p = f":param={param}" if param is not None else ""
    return (f"zscale=tin={tin}:min=bt2020nc:pin=bt2020:rin=tv:t=linear:npl={npl},"
            f"format=gbrpf32le,zscale=p=bt709,tonemap=tonemap={algo}{p}:desat=0,"
            f"zscale=t=bt709:m=bt709:r=tv,format=yuv420p")


def enhance_chain(cfg: dict) -> str:
    parts = []
    dn = cfg.get("denoise", "hqdn3d=1.5:1.2:5:4")
    if dn:
        parts.append(dn)
    eq = cfg.get("eq", "eq=contrast=1.04:saturation=1.10:gamma=1.0")
    if eq:
        parts.append(eq)
    sh = cfg.get("sharpen", "cas=strength=0.45")
    if sh:
        parts.append(sh)
    return ",".join(parts)


ENCODE = ["-c:v", "libx264", "-preset", "medium", "-crf", "17", "-profile:v", "high",
          "-pix_fmt", "yuv420p", "-maxrate", "20M", "-bufsize", "40M", "-g", "60",
          "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
          "-color_range", "tv", "-c:a", "aac", "-b:a", "320k", "-ar", "48000",
          "-movflags", "+faststart"]


def _base(info: VideoInfo, offset: float, dur: float, vcfg: dict) -> tuple[list[str], str]:
    """Input args + filter prefix that yields synced, graded frames of length dur."""
    ss = max(offset, 0.0)
    pad_start = max(-offset, 0.0)
    available = info.duration - ss
    pad_end = max(dur - pad_start - available, 0.0) + 0.1
    fps = vcfg.get("fps") or round(info.fps)
    chain = [color_chain(info, vcfg)]
    enh = enhance_chain(vcfg)
    if enh:
        chain.append(enh)
    chain.append(f"fps={fps}")
    if pad_start > 0:
        chain.append(f"tpad=start_duration={pad_start:.3f}:color=black")
    chain.append(f"tpad=stop_mode=clone:stop_duration={pad_end:.3f}")
    chain.append(f"trim=0:{dur:.3f},setpts=PTS-STARTPTS")
    return ["-ss", f"{ss:.3f}"], ",".join(chain)


def render_landscape(src: Path, info: VideoInfo, offset: float, dur: float, audio: Path,
                     title_png: Path | None, out: Path, vcfg: dict, size=(1920, 1080)):
    fi, fo = vcfg.get("fade_in", 1.0), vcfg.get("fade_out", 2.0)
    t_in, t_hold = vcfg.get("title_in", 1.0), vcfg.get("title_hold", 4.5)
    ss_args, base = _base(info, offset, dur, vcfg)
    w, h = size
    fc = (f"[0:v]{base},scale={w}:{h}:flags=lanczos:force_original_aspect_ratio=decrease,"
          f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1[base]")
    inputs = [*ss_args, "-i", str(src), "-i", str(audio)]
    if title_png:
        inputs += ["-loop", "1", "-t", f"{dur:.3f}", "-i", str(title_png)]
        fc += (f";[2:v]format=rgba,fade=t=in:st={t_in}:d=0.8:alpha=1,"
               f"fade=t=out:st={t_in + 0.8 + t_hold}:d=0.8:alpha=1[ttl]"
               f";[base][ttl]overlay=0:0:format=auto[v0]")
    else:
        fc += ";[base]null[v0]"
    fc += f";[v0]fade=t=in:st=0:d={fi},fade=t=out:st={dur - fo:.3f}:d={fo},format=yuv420p[v]"
    _run(inputs, fc, dur, out)


def render_vertical(src: Path, info: VideoInfo, offset: float, dur: float, audio: Path,
                    header_png: Path | None, out: Path, vcfg: dict, size=(1080, 1920)) -> int:
    """9:16 with blurred fill; returns the y of the picture (for the header)."""
    fi, fo = vcfg.get("fade_in", 1.0), vcfg.get("fade_out", 2.0)
    ss_args, base = _base(info, offset, dur, vcfg)
    w, h = size
    dw, dh = info.display_size
    fg_h = int(round(w * dh / dw / 2)) * 2
    top = (h - fg_h) // 2
    fc = (f"[0:v]{base},split[a][b];"
          f"[a]scale={w // 4}:{h // 4}:force_original_aspect_ratio=increase,crop={w // 4}:{h // 4},"
          f"gblur=sigma=12,eq=brightness=-0.12:saturation=0.9,scale={w}:{h},setsar=1[bg];"
          f"[b]scale={w}:{fg_h}:flags=lanczos,setsar=1[fg];"
          f"[bg][fg]overlay=0:{top}[v0]")
    inputs = [*ss_args, "-i", str(src), "-i", str(audio)]
    if header_png:
        inputs += ["-loop", "1", "-t", f"{dur:.3f}", "-i", str(header_png)]
        fc += ";[2:v]format=rgba[hdr];[v0][hdr]overlay=0:0:format=auto[v1]"
    else:
        fc += ";[v0]null[v1]"
    fc += f";[v1]fade=t=in:st=0:d={fi},fade=t=out:st={dur - fo:.3f}:d={fo},format=yuv420p[v]"
    _run(inputs, fc, dur, out)
    return top


def _run(inputs, fc, dur, out):
    cmd = ["ffmpeg", "-v", "error", "-stats", "-y", *inputs, "-filter_complex", fc,
           "-map", "[v]", "-map", "1:a", "-map_metadata", "-1", "-t", f"{dur:.3f}", *ENCODE, str(out)]
    subprocess.run(cmd, check=True)


def grab_frame(src: Path, info: VideoInfo, t: float, out: Path, vcfg: dict):
    vf = color_chain(info, vcfg)
    enh = enhance_chain({**vcfg, "denoise": None})
    if enh:
        vf += "," + enh
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{t:.3f}", "-i", str(src),
                    "-frames:v", "1", "-vf", vf, "-map_metadata", "-1", "-q:v", "2", str(out)], check=True)


def best_frame_time(src: Path, info: VideoInfo, start: float, end: float, n: int = 12) -> float:
    """Pick the sharpest of n candidate frames (cheap Laplacian-variance proxy)."""
    import numpy as np
    best, best_t = -1.0, (start + end) / 2
    for t in np.linspace(start + 0.1 * (end - start), end - 0.1 * (end - start), n):
        raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t:.3f}", "-i", str(src), "-frames:v", "1",
                              "-vf", "scale=480:-2,format=gray", "-f", "rawvideo", "-"],
                             capture_output=True).stdout
        if not raw:
            continue
        a = np.frombuffer(raw, np.uint8).astype(float)
        a = a[: (len(a) // 480) * 480].reshape(-1, 480)
        lap = a[1:-1, 1:-1] * 4 - a[:-2, 1:-1] - a[2:, 1:-1] - a[1:-1, :-2] - a[1:-1, 2:]
        score = lap.var() * (0.5 + a.mean() / 255)
        if score > best:
            best, best_t = score, float(t)
    return best_t
