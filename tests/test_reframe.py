"""Keyframed edits (gcs/reframe.py), hand-drawn fades and stems input."""
import json
import shutil
import subprocess
import sys
import wave
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import yaml

from gcs import audio, reframe, titles

ROOT = Path(__file__).resolve().parents[1]
HUANGHUN = yaml.safe_load((ROOT / "songs/2026-12-13-黄昏.yaml").read_text(encoding="utf-8"))
needs_ffmpeg = pytest.mark.skipif(not all(shutil.which(x) for x in ("ffmpeg", "ffprobe")),
                                  reason="requires ffmpeg")
mac = pytest.mark.skipif(sys.platform != "darwin" or not shutil.which("clang++"),
                         reason="Accelerate fast path is macOS-only")


def info(w=1920, h=1080, transfer="arib-std-b67"):
    return SimpleNamespace(display_size=(w, h), transfer=transfer, width=w, height=h, fps=30.0,
                           rotation=0, duration=60.0, audio_streams=[1], hdr=transfer != "")


# -- keyframes -----------------------------------------------------------------

def test_keyframes_ease_hold_and_cut():
    keys = [[0, 0.0], [10, 100.0], [10, 500.0], [20, 600.0]]
    assert reframe.at(keys, -1) == 0
    assert reframe.at(keys, 5) == pytest.approx(50)          # smoothstep midpoint
    assert reframe.at(keys, 2.5) < 25                         # eases in
    assert reframe.at(keys, 9.999) == pytest.approx(100, abs=1e-3)
    assert reframe.at(keys, 10) == 500                        # repeated time = hard cut
    assert reframe.at(keys, 99) == 600                        # holds after the last key
    assert reframe.at(712, 3) == 712
    assert reframe.at([1, 2, 3], 3) == [1, 2, 3]              # a constant crop
    assert reframe.at([[0, [0, 0, 10]], [2, [10, 20, 30]]], 1) == (5, 10, 20)


def test_bottom_pinned_panel():
    p = reframe.Panel((0, 0), (1080, 1920), {"x": 500, "w": 540, "bottom": 1078})
    x, y, w = p.view(0)
    assert y + w * 1920 / 1080 / 2 == pytest.approx(1078)


# -- the 黄昏 example ---------------------------------------------------------------

def test_huanghun_crops_stay_inside_the_take():
    assert reframe.check_views(HUANGHUN["edit"], info(), 53.0) == []


@pytest.mark.parametrize("t,panels", [(8.8, 1), (16.9, 2), (20.33, 2), (22, 1),
                                      (31.63, 2), (35.77, 2), (38.9, 1), (49.55, 1)])
def test_huanghun_split_only_for_high_positions(t, panels):
    vertical = {v.name: v for v in reframe.variants_of(HUANGHUN["edit"])}["vertical"]
    tall = vertical.views(t)
    assert len(tall) == panels
    assert sum(size[1] for size, _ in tall) + (len(tall) - 1) * 8 == 1920


def test_check_views_reports_crops_outside_the_frame():
    spec = {"landscape": {"size": [1920, 1080], "layout": {"crop": [[0, [960, 540, 1920]], [1, [1500, 540, 1920]]]}}}
    assert reframe.check_views(spec, info(), 2.0)


# -- colour --------------------------------------------------------------------

def test_natural_grade_keeps_neutrals_and_warm_shadows():
    source = np.full((3, 108, 192), 120 * 257, dtype=np.uint16)
    source[:, :, :96] = np.array([64, 56, 76], dtype=np.uint16)[:, None, None] * 257   # G, B, R
    out = reframe.grade_natural(source)
    assert np.ptp(out[:, 100:, :3]) == 0
    r, g, b = map(int, out[50, 40, :3])
    assert 0 < r - g < 16 and 0 < g - b < 12


@mac
def test_accelerate_matches_numpy(tmp_path):
    cam = reframe.Camera(info(192, 108), {}, "natural", tmp_path, accel=True)
    assert cam.lib is not None
    rng = np.random.default_rng(1)
    src = rng.integers(0, 65535, size=(3, 108, 192), dtype=np.uint16)
    cam.develop(src.tobytes())
    np.testing.assert_allclose(cam.frame.astype(int), reframe.grade_natural(src).astype(int), atol=1)
    # the two croppers agree away from the edges
    a = np.asarray(cam.shot((96, 54), (96, 54, 96))).astype(int)
    cam.lib = None
    b = np.asarray(cam.shot((96, 54), (96, 54, 96))).astype(int)
    assert np.abs(a[4:-4, 4:-4] - b[4:-4, 4:-4]).mean() < 2


def test_truncated_frame_is_rejected(tmp_path):
    cam = reframe.Camera(info(64, 36, ""), {"tonemap": False}, "ffmpeg", tmp_path, accel=False)
    with pytest.raises(ValueError):
        cam.develop(b"")


# -- titles --------------------------------------------------------------------

@pytest.mark.parametrize("song,artist", [("黄昏", "周传雄"), ("Hotel California", "Eagles"), ("海阔天空", "Beyond")])
def test_lettering_any_title(song, artist):
    im = titles.lettering(song, artist, 400, {"ornament": "sun"})
    assert im.mode == "RGBA" and im.width == 400 and im.height > 50
    assert im.getchannel("A").getextrema()[1] > 200


# -- fades ---------------------------------------------------------------------

def test_curve_fade_from_the_example():
    fc = HUANGHUN["fade"]
    fade = audio.curve_fade(fc["points"], fc["slopes"])
    t = np.linspace(0, 54, 54001)
    gain = fade.gain_at(t)
    assert (fade.start, fade.end) == (39.5, 50.5)
    assert np.all(gain[t <= 39.5] == 1) and np.all(gain[t >= 50.5] < 1e-5)
    assert np.max(np.diff(gain)) <= 1e-12
    np.testing.assert_allclose(20 * np.log10(gain[[44500, 47000, 49000]]), [-9, -18, -30], atol=0.01)


def test_curve_fade_automatic_slopes_are_monotone():
    fade = audio.curve_fade([[10, 0], [12, -6], [15, -20], [16, "-inf"]])
    g = fade.gain_at(np.linspace(9, 17, 8001))
    assert np.max(np.diff(g)) <= 1e-12
    with pytest.raises(ValueError):
        audio.curve_fade([[1, 0], [1, -6]])


# -- stems + full render -------------------------------------------------------------

def _wav(path, seconds, freq, sr=48000):
    t = np.arange(int(seconds * sr)) / sr
    x = (0.3 * np.sin(2 * np.pi * freq * t) * 32767).astype(np.int16)
    with wave.open(str(path), "wb") as w:
        w.setparams((1, 2, sr, 0, "NONE", ""))
        w.writeframes(x.tobytes())


@needs_ffmpeg
def test_stems_project(tmp_path):
    from gcs.stems import StemsProject
    _wav(tmp_path / "g.wav", 3, 440)
    _wav(tmp_path / "b.wav", 4, 110)
    p = StemsProject({"guitar": "g.wav", "backing": "b.wav"}, tmp_path)
    assert [t.name for t in p.find_tracks(["anything"])] == ["guitar"]
    assert p.end == pytest.approx(4, abs=0.01)
    mix = audio.mix_tracks(p, p.audible_tracks(), 48000)
    assert np.abs(mix).max() > 0.35        # both stems summed (one alone peaks at ~0.21)


@needs_ffmpeg
def test_render_keyframed_edit_from_an_sdr_clip(tmp_path):
    from gcs import video
    clip, wav = tmp_path / "take.mp4", tmp_path / "mix.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30:duration=3",
                    "-pix_fmt", "yuv420p", str(clip)], check=True)
    _wav(wav, 2, 440)
    job = {"song": "Test", "artist": "Band", "_path": str(tmp_path / "song.yaml"), "edit": {
        "fade": {"in": 0.2, "out": 0.3, "black_tail": 0},
        "title": {"fade_in": [0, 0.2], "fade_out": [0.8, 1.0]},
        "covers": [{"name": "16x9", "size": [320, 180], "t": 0.5, "crop": [320, 180, 640],
                    "title": {"at": [10, 10], "width": 120}}],
        "landscape": {"size": [320, 180], "title": {"at": [10, 10], "width": 100},
                      "layout": {"crop": [[0, [320, 180, 640]], [1, [200, 120, 320]], [1, [440, 240, 320]]]}},
        "vertical": {"size": [180, 320], "layout": "solo", "segments": [{"from": 1, "to": 2, "layout": "split"}]},
        "layouts": {"solo": {"x": 320, "y": 180, "w": 202},
                    "split": {"background": [20, 20, 20], "panels": [
                        {"at": [0, 0], "size": [180, 156], "crop": [200, 180, 300]},
                        {"at": [0, 164], "size": [180, 156], "crop": [440, 180, 300]}]}}}}
    cfg = {"video": {"tonemap": True}}
    files = reframe.render(clip, video.probe(clip), 0.5, 2.0, wav, tmp_path, job, cfg, lambda m: None)
    assert (tmp_path / "cover_16x9.jpg").exists()
    for name, (w, h) in [("landscape", (320, 180)), ("vertical", (180, 320))]:
        out = json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-select_streams", "v:0",
                                                  "-show_streams", "-show_format", "-of", "json", str(files[name])]))
        s = out["streams"][0]
        assert (s["width"], s["height"]) == (w, h)
        assert s["color_primaries"] == "bt709"
        assert float(out["format"]["duration"]) == pytest.approx(2.0, abs=0.1)


def test_phrase_starts_and_template():
    sr = 8000
    t = np.arange(12 * sr) / sr
    x = 0.3 * np.sin(2 * np.pi * 330 * t)
    for a, b in [(0, 1.0), (3.6, 4.0), (8.1, 8.5)]:       # breaths
        x[int(a * sr):int(b * sr)] *= 0.01
    starts = reframe.phrase_starts(x[:, None].repeat(2, 1), sr)
    assert starts == pytest.approx([1.0, 4.0, 8.5], abs=0.1)
    spec = yaml.safe_load(reframe.template(starts, 1920, 1080))["edit"]
    assert reframe.check_views(spec, info(), 12.0) == []
    land = {v.name: v for v in reframe.variants_of(spec)}["landscape"]
    assert land.views(5.0)[0][1] == (960, 540, 1920)


@needs_ffmpeg
def test_make_from_stems_end_to_end(tmp_path, monkeypatch):
    """No REAPER: stems + a phone clip whose mic hears the guitar 1.25 s in."""
    from gcs import pipeline
    sr = 48000
    rng = np.random.default_rng(3)
    notes = 196 * 2 ** (rng.integers(0, 15, 24) / 12)
    seg = np.arange(sr // 4) / sr
    env = np.exp(-seg * 9)
    gtr = np.concatenate([np.zeros(sr)] + [0.4 * env * np.sin(2 * np.pi * f * seg) for f in notes] + [np.zeros(sr)])
    back = 0.1 * np.sin(2 * np.pi * 55 * np.arange(len(gtr)) / sr)
    mic = np.concatenate([np.zeros(int(1.25 * sr)), 0.2 * gtr, np.zeros(sr)])
    mic += rng.normal(0, 0.003, len(mic))
    for name, x in [("guitar.wav", gtr), ("backing.wav", back), ("mic.wav", mic)]:
        with wave.open(str(tmp_path / name), "wb") as w:
            w.setparams((1, 2, sr, 0, "NONE", ""))
            w.writeframes((np.clip(x, -1, 1) * 32767).astype(np.int16).tobytes())
    dur = len(mic) / sr
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"testsrc2=size=640x360:rate=30:duration={dur:.2f}",
                    "-i", str(tmp_path / "mic.wav"), "-shortest", "-pix_fmt", "yuv420p", "-c:a", "aac",
                    str(tmp_path / "take.mp4")], check=True)
    (tmp_path / "song.yaml").write_text(yaml.safe_dump({
        "song": "Test Song", "artist": "Test Band",
        "stems": {"guitar": "guitar.wav", "backing": "backing.wav"},
        "caption": {"title": "Test Song - Test Band", "body": "test"},
        "video": "take.mp4", "fade": {"mode": "fixed"},
        "loudness": {"fade_in": 0.1, "fade_out": 0.2},
        "timeline": {"tail": 0.3}}), encoding="utf-8")
    rep = pipeline.make(tmp_path / "song.yaml")
    assert rep["mix_source"] == "stems"
    assert rep["sync"]["offset"] == pytest.approx(1.25, abs=0.02)
    for f in rep["files"].values():
        assert Path(f).exists()
    assert rep["final_loudness"]["integrated"] == pytest.approx(-14, abs=1.0)


def test_example_edit_file_loads_by_relative_path():
    job = {"edit": "keyframed-edit.yaml", "_path": str(ROOT / "examples/stems-song.yaml")}
    spec = reframe.load_spec(job)
    assert [v.name for v in reframe.variants_of(spec)] == ["landscape", "vertical"]
    assert reframe.check_views(spec, info(), 40.0) == []
