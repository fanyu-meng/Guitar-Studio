"""End-to-end: RPP + phone video -> synced, faded, mastered, titled videos."""
from __future__ import annotations

import copy
import hashlib
import json
import shutil
import subprocess
import time
from pathlib import Path

import numpy as np
import yaml
from PIL import Image

from . import audio, covers, master, meta, rpp, sync, titles, video

REPO = Path(__file__).resolve().parent.parent
VIDEO_EXT = (".mov", ".mp4", ".m4v")


# --------------------------------------------------------------------------
# config
# --------------------------------------------------------------------------

def deep_merge(a: dict, b: dict) -> dict:
    out = copy.deepcopy(a)
    for k, v in (b or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = v
    return out


LOCALES = ("en", "zh")


def localized(value, locale: str):
    """{en: ..., zh: ...} -> the entry for `locale` (falls back to en); anything else unchanged."""
    if isinstance(value, dict) and value and set(value) <= set(LOCALES):
        return value.get(locale, value.get("en"))
    return value


def load_job(job_path: str | Path) -> tuple[dict, dict]:
    job_path = Path(job_path)
    defaults = yaml.safe_load((REPO / "config" / "defaults.yaml").read_text(encoding="utf-8"))
    local = REPO / "config" / "local.yaml"          # machine-specific, git-ignored
    if local.exists():
        defaults = deep_merge(defaults, yaml.safe_load(local.read_text(encoding="utf-8")) or {})
    job = yaml.safe_load(job_path.read_text(encoding="utf-8"))
    job["_path"] = str(job_path.resolve())
    cfg = deep_merge(defaults, {k: v for k, v in job.items() if k in defaults and isinstance(v, dict)})
    cfg["locale"] = job.get("locale") or cfg.get("locale") or "en"
    if cfg["locale"] not in LOCALES:
        raise SystemExit(f"locale must be one of {LOCALES}, not {cfg['locale']!r}")
    return job, cfg


def load_project(job: dict):
    """REAPER project (`rpp:`) or exported stems (`stems:`)."""
    if job.get("stems"):
        from .stems import StemsProject
        return StemsProject(job["stems"], Path(job["_path"]).parent)
    if not job.get("rpp"):
        raise SystemExit("the song yaml needs `rpp:` (REAPER project) or `stems:` (exported audio)")
    return rpp.Project(job["rpp"])


def project_dir(job: dict) -> Path:
    """Folder that holds the recording (video lookup, default export folder)."""
    if job.get("project_dir"):
        return Path(job["project_dir"]).expanduser()
    if job.get("rpp"):
        return Path(job["rpp"]).expanduser().parent
    return Path(job["_path"]).parent


def pick_tracks(project, cfg: dict):
    """(guitar tracks, backing tracks) by the name patterns in cfg.tracks."""
    audible = [t for t in project.audible_tracks() if t.items]
    guitar = [t for t in project.find_tracks(cfg["tracks"]["guitar"]) if t in audible]
    if cfg["tracks"].get("backing"):
        backing = [t for t in project.find_tracks(cfg["tracks"]["backing"]) if t in audible and t not in guitar]
    else:
        backing = [t for t in audible if t not in guitar]
    if not guitar:
        raise SystemExit("No guitar track found. Set tracks.guitar in the song yaml.\n" + project.summary())
    return guitar, backing


def edit_template(job_path) -> str:
    """An `edit:` skeleton: keyframes on the guitar's phrase starts, full-frame crops."""
    from . import reframe
    job, cfg = load_job(job_path)
    project = load_project(job)
    guitar, _ = pick_tracks(project, cfg)
    g = audio.mix_tracks(project, guitar, audio.SR)
    info = video.probe(resolve_video(job, project_dir(job)))
    return reframe.template(reframe.phrase_starts(g, audio.SR), *info.display_size, round(info.fps))


def resolve_video(job: dict, project_dir: Path) -> Path:
    v = job.get("video", "auto")
    if v and v != "auto":
        p = Path(v).expanduser()
        if p.is_absolute():
            return p
        for d in [project_dir, Path("~/Downloads").expanduser(), Path("~/Movies").expanduser(),
                  Path("~/Desktop").expanduser(), Path(job["_path"]).parent]:
            if (d / v).exists():
                return d / v
        raise FileNotFoundError(f"video {v!r} not found in project folder / Downloads / Movies / Desktop")
    vids = [p for p in project_dir.iterdir() if p.suffix.lower() in VIDEO_EXT]
    if not vids:
        raise FileNotFoundError(f"no video file in {project_dir}")
    return max(vids, key=lambda p: p.stat().st_mtime)


def output_dir(job: dict, project_dir: Path) -> Path:
    o = job.get("output")
    d = Path(o).expanduser() if o else project_dir / "export"
    d.mkdir(parents=True, exist_ok=True)
    return d


def log(msg: str):
    print(f"[gcs] {msg}", flush=True)


# --------------------------------------------------------------------------
# REAPER rendering
# --------------------------------------------------------------------------

def reaper_render(project: rpp.Project, cfg: dict, out_dir: Path, guitar, fade: audio.Fade | None,
                  apply_fade_to_guitar: bool, guitar_volume: float = 1.0,
                  master_volume: float = 1.0) -> Path:
    binary = Path(cfg["reaper"]["binary"])
    if not binary.exists():
        raise FileNotFoundError(f"REAPER not found at {binary}")
    name = "gcs_mix"
    target = out_dir / f"{name}.wav"
    target.unlink(missing_ok=True)
    tmp_rpp = project.path.with_name(project.path.stem + ".gcs-render.RPP")
    pts = fade.envelope_points(floor_db=cfg["fade"]["floor_db"]) if (fade and apply_fade_to_guitar) else None
    rpp.write_render_copy(project, tmp_rpp, out_dir, name, guitar_tracks=guitar, guitar_gain=pts,
                          guitar_volume=guitar_volume, master_volume=master_volume)
    log(f"rendering with REAPER ({tmp_rpp.name}) ...")
    try:
        subprocess.run([str(binary), *cfg["reaper"]["args"], str(tmp_rpp)],
                       check=False, timeout=cfg["reaper"]["timeout"])
    finally:
        tmp_rpp.unlink(missing_ok=True)
        for extra in project.path.parent.glob(tmp_rpp.name + "*"):   # .bak, -bak files
            extra.unlink(missing_ok=True)
    if not target.exists():
        cands = sorted(out_dir.glob(f"{name}*.wav"), key=lambda p: p.stat().st_mtime)
        if not cands:
            raise RuntimeError("REAPER finished but no render file appeared")
        target = cands[-1]
    return target


# --------------------------------------------------------------------------
# main pipeline
# --------------------------------------------------------------------------

def make(job_path: str | Path, no_reaper: bool = False, mix_file: str | None = None,
         only_audio: bool = False) -> dict:
    t_start = time.time()
    job, cfg = load_job(job_path)
    project = load_project(job)
    pdir = project_dir(job)
    out = output_dir(job, pdir)
    work = out / "work"
    work.mkdir(exist_ok=True)
    report: dict = {"job": job["_path"], "rpp": str(project.path)}

    # ---- tracks -----------------------------------------------------------
    guitar, backing = pick_tracks(project, cfg)
    log(f"guitar tracks: {[t.name for t in guitar]}; backing: {[t.name for t in backing]}")
    report["tracks"] = {"guitar": [t.name for t in guitar], "backing": [t.name for t in backing]}

    # ---- analysis stems (raw media, no FX) ----------------------------------
    sr = audio.SR
    mcfg = cfg.get("mix") or {}
    g_vol = 10 ** (float(mcfg.get("guitar_db", 0.0)) / 20)
    g_dry = audio.mix_tracks(project, guitar, sr) * np.float32(g_vol)
    if g_vol != 1.0:
        log(f"guitar {float(mcfg['guitar_db']):+.1f} dB against the project's balance")
    b_dry = audio.mix_tracks(project, backing, sr) if backing else np.zeros_like(g_dry)

    # ---- fade -------------------------------------------------------------------
    fcfg = cfg["fade"]
    g_last_raw = audio.last_sound(g_dry, sr, rel_db=cfg["timeline"]["guitar_end_rel_db"])
    fade = None
    if fcfg["mode"] == "curve":
        fade = audio.curve_fade(fcfg["points"], fcfg.get("slopes"))
    elif "start" in fcfg and "end" in fcfg:
        fade = audio.synthetic_fade(fcfg["start"], fcfg["end"] - fcfg["start"], fcfg["floor_db"])
        fade.detected = True
    elif fcfg["mode"] == "follow_backing" and backing:
        fade = audio.detect_fade_out(b_dry, sr, floor_db=fcfg["floor_db"])
    follow = fade is not None           # guitar-only fade (else: whole mix, fallback)
    if fade is None:
        L = fcfg["fallback_length"]
        fade = audio.synthetic_fade(max(g_last_raw - L, 0), L, fcfg["floor_db"])
    log(fade.describe())
    report["fade"] = {"start": fade.start, "end": fade.end, "mode": fcfg["mode"], "guitar_only": follow}

    # ---- where does the video end? -------------------------------------------
    t = np.arange(len(g_dry)) / sr
    g_faded = g_dry * fade.gain_at(t)[:, None].astype(np.float32)
    g_end = audio.last_sound(g_faded, sr, rel_db=cfg["timeline"]["guitar_end_rel_db"])
    start = float(cfg["timeline"]["start"])
    end_at = cfg["timeline"].get("end", "guitar")    # guitar | fade | <project seconds>
    tail_from = fade.end if end_at == "fade" else g_end if end_at == "guitar" else float(end_at)
    end = min(tail_from, project.end) + cfg["timeline"]["tail"]
    dur = end - start
    log(f"guitar ends at {g_end:.2f}s -> video {start:.2f}s .. {end:.2f}s ({dur:.1f}s)")
    report["timeline"] = {"start": start, "end": end, "guitar_end": g_end}

    # ---- final mix -------------------------------------------------------------
    if mix_file:
        mix = audio.load(mix_file, sr)
        if follow and fcfg.get("printed"):
            log(f"using {mix_file}; fade.printed: the guitar fade is already in this mix")
        else:
            log(f"using provided mix {mix_file} (fade applied to the whole mix)")
            mix = mix * fade.gain_at(np.arange(len(mix)) / sr)[:, None].astype(np.float32)
        source = "provided"
    elif not getattr(project, "is_rpp", True):
        log("mixing the exported stems")
        mix = (g_faded + b_dry) if follow else (g_dry + b_dry) * fade.gain_at(t)[:, None].astype(np.float32)
        source = "stems"
    elif not no_reaper and Path(cfg["reaper"]["binary"]).exists():
        # REAPER writes fixed-point WAV: whatever goes over 0 dBFS is cut off for good.
        # Turn the master down so the raw-media sum peaks at mix.render_peak_db (mastering
        # brings the loudness back), and render again if plugins still pushed it to full scale.
        est = float(np.abs(g_faded + b_dry if follow else g_dry + b_dry).max()) or 1.0
        target = float(mcfg.get("render_peak_db", -6.0))
        m_vol = min(1.0, 10 ** (target / 20) / est)
        for attempt in range(3):
            wav = reaper_render(project, cfg, work, guitar, fade, apply_fade_to_guitar=follow,
                                guitar_volume=g_vol, master_volume=m_vol)
            mix = audio.load(wav, sr)
            peak = float(np.abs(mix).max())
            log(f"REAPER render: master {20 * np.log10(m_vol):+.1f} dB, peak {20 * np.log10(peak + 1e-12):.1f} dBFS")
            if peak < 10 ** (-0.1 / 20):
                break
            if attempt == 2:
                raise RuntimeError("REAPER render still clips with 24 dB of headroom; check the project's FX")
            log("!! render reached full scale (plugins add gain): re-rendering 12 dB lower")
            m_vol *= 10 ** (-12 / 20)
        # safety: make sure the render starts at project t=0
        ref = g_faded + b_dry
        n = min(len(mix), len(ref), 60 * sr)
        chk = sync.find_offset(mix[:n], ref[:n], sr, max_lag=2.0)
        if abs(chk.offset) > 0.003 and chk.confidence > 1.5:
            log(f"render is shifted by {chk.offset * 1000:.1f} ms vs. the timeline, correcting")
            k = int(round(chk.offset * sr))
            mix = mix[k:] if k > 0 else np.vstack([np.zeros((-k, 2), np.float32), mix])
        source = "reaper"
        if not follow:
            mix = mix * fade.gain_at(np.arange(len(mix)) / sr)[:, None].astype(np.float32)
    else:
        log("!! REAPER not available: using a plugin-less mix of the raw media (preview quality)")
        mix = (g_faded + b_dry) if follow else (g_dry + b_dry) * fade.gain_at(t)[:, None].astype(np.float32)
        source = "python-raw"
    report["mix_source"] = source
    s0 = int(start * sr)
    mix = mix[s0: s0 + int(dur * sr)]
    if len(mix) < int(dur * sr):
        mix = np.vstack([mix, np.zeros((int(dur * sr) - len(mix), 2), np.float32)])
    peak = float(np.abs(mix).max())
    if peak > 10 ** (-1 / 20):           # keep the 24-bit intermediate below full scale
        mix = mix * np.float32(10 ** (-1 / 20) / peak)
    raw_wav = work / "mix_trimmed.wav"
    audio.save_wav(raw_wav, mix, sr)

    lc = cfg["loudness"]
    mastered = work / "mastered.wav"
    loud = master.master(raw_wav, mastered, dur, lc["integrated"], lc["true_peak"],
                         lc["fade_in"], lc["fade_out"], lc["highpass"])
    log(f"mastered: {loud}")
    report["loudness"] = loud.__dict__
    if only_audio:
        return report

    # ---- sync ------------------------------------------------------------------
    vpath = resolve_video(job, pdir)
    info = video.probe(vpath)
    log(f"video: {vpath.name} {info.width}x{info.height}@{info.fps:.0f} {info.duration:.1f}s "
        f"{'HDR ' + info.transfer if info.hdr else 'SDR'}")
    if "sync_offset" in job:
        sres = sync.SyncResult(float(job["sync_offset"]), float("inf"))
        log(f"sync: manual offset {sres.offset:+.3f}s")
    else:
        if not info.audio_streams:
            raise SystemExit("video has no audio track to sync with; set sync_offset in the song yaml")
        va = audio.load(vpath, sr, mono=True, stream=f"0:{info.audio_streams[0]}")
        cands = []
        for label, ref in [("guitar", g_dry), ("full mix", g_dry + b_dry)]:
            r = sync.find_offset(va, ref.mean(axis=1), sr)
            cands.append((r.confidence, label, r))
            log(f"  sync vs {label}: {r.describe()}")
        conf, label, sres = max(cands, key=lambda c: c[0])
        ref = (g_dry if label == "guitar" else g_dry + b_dry).mean(axis=1)
        sres = sync.check_drift(va, ref, sr, sres)
        log(f"sync: {sres.describe()} [{label}]")
        if job.get("sync_check") == "spectrum":
            check = sync.find_spectral_offset(va, g_dry, sr)
            log(f"spectrum: {check.describe()} [{len(check.local_offsets)} windows]")
            if check.confidence <= 1.5 or abs(check.offset - sres.offset) > 1/info.fps:
                raise RuntimeError("Independent sync check failed. Review the timeline offset.")
            report["onset_sync"] = {"offset": sres.offset, "confidence": sres.confidence}
            report["spectral_windows"] = check.local_offsets
            sres = check
        if sres.confidence < 1.4:
            log("!! low sync confidence. Check the preview; set sync_offset to override.")
        if sres.drift_ppm and abs(sres.drift_ppm) * dur * 1e-6 > 0.02:
            log(f"!! clock drift adds up to {abs(sres.drift_ppm) * dur * 1e-3:.0f} ms over the video")
    report["sync"] = {"offset": sres.offset, "confidence": sres.confidence, "drift_ppm": sres.drift_ppm}
    v_offset = sres.offset + start           # video time of the first output frame

    # ---- titles & covers ---------------------------------------------------------
    if job.get("edit"):
        from . import reframe
        files = reframe.render(vpath, info, v_offset, dur, mastered, out, job, cfg, log)
    else:
        files = default_videos(vpath, info, v_offset, dur, mastered, out, job, cfg, start, fade)

    # ---- post texts + state --------------------------------------------------------
    posts = meta.posts(job, cfg)
    (out / "posts.json").write_text(json.dumps(posts, ensure_ascii=False, indent=2), encoding="utf-8")
    (out / "posts.md").write_text(meta.as_markdown(posts, cfg["accounts"], cfg["locale"]), encoding="utf-8")
    report["files"] = {k: str(v) for k, v in files.items()}
    report["final_loudness"] = master.measure(files["landscape"]).__dict__
    report["elapsed_s"] = round(time.time() - t_start, 1)
    state = {"status": "rendered", "approved": False,
             "hashes": {k: file_hash(v) for k, v in files.items()}, "report": report}
    (out / "state.json").write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"done in {report['elapsed_s']}s -> {out}")
    log("REVIEW the videos, then: gcs approve <song.yaml>   (publishing is blocked until then)")
    return report


def file_hash(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def state_path(job_path) -> Path:
    job, _ = load_job(job_path)
    return output_dir(job, project_dir(job)) / "state.json"


def approve(job_path) -> dict:
    sp = state_path(job_path)
    st = json.loads(sp.read_text(encoding="utf-8"))
    st["approved"] = True
    st["approved_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    st["approved_hashes"] = {k: file_hash(Path(v)) for k, v in st["report"]["files"].items()}
    sp.write_text(json.dumps(st, ensure_ascii=False, indent=2), encoding="utf-8")
    return st


def check_approved(job_path) -> dict:
    sp = state_path(job_path)
    if not sp.exists():
        raise SystemExit("Nothing rendered yet: run `gcs make` first.")
    st = json.loads(sp.read_text(encoding="utf-8"))
    if not st.get("approved"):
        raise SystemExit("Not approved yet. Review the videos, then run `gcs approve <song.yaml>`.")
    for k, v in st["report"]["files"].items():
        if file_hash(Path(v)) != st["approved_hashes"].get(k):
            raise SystemExit(f"{v} changed after approval; review and approve again.")
    return st


def default_videos(vpath, info, v_offset, dur, mastered, out, job, cfg, start, fade):
    work = out / "work"
    vcfg = cfg["video"]
    song, artist = job["song"], job["artist"]
    subtitle = localized(vcfg["subtitle"], cfg["locale"]).format(artist=artist, song=song)
    fonts = vcfg.get("fonts") or {}
    variants = vcfg["variants"]
    lw, lh = variants["landscape"]
    vw, vh = variants["vertical"]
    style = (cfg.get("cover") or {}).get("style", "poster")
    styled = style in covers.VIDEO_TITLE_STYLES      # titles in the cover's typography
    title_png = work / "title_landscape.png"
    (covers.title_overlay(style, (lw, lh), song, artist) if styled
     else titles.title_overlay((lw, lh), song, subtitle, fonts)).save(title_png)

    dw, dh = info.display_size
    fg_h = int(round(vw * dh / dw / 2)) * 2
    top = (vh - fg_h) // 2
    header_png = work / "title_vertical.png"
    (covers.vertical_header(style, (vw, vh), top, song, artist) if styled
     else titles.vertical_header((vw, vh), top, song, subtitle, fonts)).save(header_png)

    # cover frames: given in project seconds, else the sharpest frame in the second
    # half (the solo), never the faded end. Covers show the song and the artist only.
    ccfg = cfg.get("cover") or {}
    frames_t = ccfg.get("frames") or {}
    lo = v_offset + 0.35 * dur
    hi = v_offset + (fade.start - start if fade.start - start > 0.5 * dur else 0.8 * dur)
    tf = video.best_frame_time(vpath, info, max(lo, 0), min(hi, info.duration - 0.5))
    shots = {}
    for kind in ("landscape", "portrait"):
        t = frames_t.get(kind)
        vt = tf if t is None else v_offset + float(t) - start
        frame_jpg = work / f"cover_frame_{kind}.jpg"
        video.grab_frame(vpath, info, vt, frame_jpg, vcfg)
        shots[kind] = (Image.open(frame_jpg), vt)
    focus = float((ccfg.get("focus") or {}).get("portrait", 0.5))
    for nm, im in covers.render(style, shots["landscape"][0], shots["portrait"][0], song, artist, focus).items():
        im.save(out / nm, quality=93)
    log(f"covers written: style {style}, frames at video t={shots['landscape'][1]:.1f}s / "
        f"{shots['portrait'][1]:.1f}s")

    # ---- video renders -----------------------------------------------------------
    base = f"{song}-{artist}"
    files = {}
    p = out / f"{base}_16x9.mp4"
    log(f"rendering {p.name} ...")
    video.render_landscape(vpath, info, v_offset, dur, mastered, title_png, p, vcfg, (lw, lh))
    files["landscape"] = p
    p = out / f"{base}_9x16.mp4"
    log(f"rendering {p.name} ...")
    video.render_vertical(vpath, info, v_offset, dur, mastered, header_png, p, vcfg, (vw, vh))
    files["vertical"] = p
    return files
