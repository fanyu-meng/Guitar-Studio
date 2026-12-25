import numpy as np
import pytest

from gcs import audio, meta, rpp, sync

SR = 48000

RPP = """<REAPER_PROJECT 0.1 "7.27/macOS-arm64" 1734100000
  SAMPLERATE 48000 0 0
  <TRACK {A}
    NAME "Backing Track"
    VOLPAN 0.8 0 -1 -1 1
    MUTESOLO 0 0 0
    <ITEM
      POSITION 1.5
      LENGTH 10
      VOLPAN 0.5 0 1 -1
      SOFFS 2
      <SOURCE WAVE
        FILE "media/backing.wav"
      >
    >
  >
  <TRACK {B}
    NAME "Gtr DI"
    MUTESOLO 1 0 0
    <ITEM
      POSITION 0
      LENGTH 4
      <SOURCE WAVE
        FILE "/abs/g.wav"
      >
      TAKE SEL
      SOFFS 1
      TAKEVOLPAN 0 0.25 -1
      <SOURCE WAVE
        FILE "g2.wav"
      >
    >
  >
>
"""


def test_tokenize():
    assert rpp.tokenize('NAME "My Track" 1 `a "b"`') == ["NAME", "My Track", "1", 'a "b"']


def test_parse_project(tmp_path):
    p = tmp_path / "x.RPP"
    p.write_text(RPP)
    pr = rpp.Project(p)
    assert [t.name for t in pr.tracks] == ["Backing Track", "Gtr DI"]
    b, g = pr.tracks
    assert b.volume == pytest.approx(0.8) and not b.muted and g.muted
    it = b.items[0]
    assert (it.position, it.length, it.soffs, it.volume) == (1.5, 10, 2, 0.5)
    assert it.source == tmp_path / "media/backing.wav"
    gi = g.items[0]                       # selected 2nd take
    assert gi.source == tmp_path / "g2.wav" and gi.soffs == 1 and gi.volume == pytest.approx(0.25)
    assert pr.end == pytest.approx(11.5)
    assert pr.find_tracks(["gtr"]) == [g]


def test_render_copy_roundtrip(tmp_path):
    p = tmp_path / "x.RPP"
    p.write_text(RPP)
    pr = rpp.Project(p)
    out = rpp.write_render_copy(pr, tmp_path / "y.RPP", tmp_path / "r", "mix",
                                guitar_tracks=[pr.tracks[1]], guitar_gain=[(0, 1), (2, 0.5), (3, 0)])
    pr2 = rpp.Project(out)
    assert [t.name for t in pr2.tracks] == ["Backing Track", "Gtr DI"]
    assert pr2.root.get("RENDER_PATTERN") == ["mix"]
    env = pr2.tracks[1].node.nodes("VOLENV2")
    assert env and len([c for c in env[0].children if c.startswith("PT ")]) == 3
    assert pr2.root.nodes("RENDER_CFG")[0].children == [rpp.WAV24_CFG]
    assert len(pr2.tracks[0].items) == 1


def test_render_copy_guitar_and_master_volume(tmp_path):
    p = tmp_path / "x.RPP"
    p.write_text(RPP)
    pr = rpp.Project(p)
    out = rpp.write_render_copy(pr, tmp_path / "y.RPP", tmp_path / "r", "mix", guitar_tracks=[pr.tracks[1]],
                                guitar_volume=2.0, master_volume=0.5)
    pr2 = rpp.Project(out)
    assert pr2.tracks[1].volume == pytest.approx(2 * pr.tracks[1].volume)
    assert pr2.tracks[0].volume == pytest.approx(pr.tracks[0].volume)      # backing untouched
    assert float(pr2.root.get("MASTER_VOLUME")[0]) == pytest.approx(0.5)


def _song(seconds=40, fade=(28.0, 34.0)):
    t = np.arange(int(seconds * SR)) / SR
    x = 0.2 * np.sin(2 * np.pi * 220 * t) * (1 + 0.3 * np.sin(2 * np.pi * 2 * t))
    g = np.clip(1 - (t - fade[0]) / (fade[1] - fade[0]), 0, 1)
    return np.stack([x * g, x * g], 1).astype(np.float32), t


def test_detect_fade():
    x, _ = _song()
    f = audio.detect_fade_out(x, SR)
    assert f is not None
    assert 27.5 < f.start < 29.5            # linear-amplitude fade: -1 dB point a bit after 28
    assert 32.0 < f.end < 34.5
    assert f.gain_at(np.array([10.0]))[0] == pytest.approx(1.0)
    assert f.gain_at(np.array([f.end + 1]))[0] < 0.002


def test_no_fade_detected_for_hard_ending():
    t = np.arange(30 * SR) / SR
    x = (0.2 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)[:, None].repeat(2, 1)
    assert audio.detect_fade_out(x, SR) is None


def test_last_sound():
    x = np.zeros((10 * SR, 2), np.float32)
    x[2 * SR: 6 * SR] = 0.3
    assert 5.8 < audio.last_sound(x, SR) < 6.2


def test_sync_offset():
    rng = np.random.default_rng(0)
    n = 30 * SR
    clicks = np.zeros(n, np.float32)
    for p in rng.uniform(1, 29, 80):
        i = int(p * SR)
        clicks[i: i + 400] += rng.normal(0, 0.5, 400) * np.exp(-np.arange(400) / 80)
    offset = 3.217
    video = np.concatenate([rng.normal(0, 0.01, int(offset * SR)).astype(np.float32), clicks * 0.1])
    video = video + rng.normal(0, 0.005, len(video)).astype(np.float32)
    r = sync.find_offset(video, clicks, SR)
    # 5 ms hop + 43 ms window: ~10 ms accuracy, i.e. < 1/3 of a 30 fps frame
    assert r.offset == pytest.approx(offset, abs=0.012)
    assert r.confidence > 1.5


def test_posts_limits():
    job = {"song": "黄昏", "artist": "周传雄", "song_en": "Huang Hun", "artist_en": "Steve Chou",
           "caption": {"title": "黄昏 - 周传雄｜吉他🎸solo", "body": "暴露年龄的歌"},
           "tags_extra": ["暴露年龄", "华语 经典"]}
    cfg = {"hashtags": {"base_zh": ["电吉他", "电吉他solo", "摇滚"], "base_en": ["electricguitar"]},
           "platforms": {"bilibili": {}, "youtube": {}}, "locale": "zh"}
    p = meta.posts(job, cfg)
    assert p["xiaohongshu"]["topics"][:5] == ["电吉他", "电吉他solo", "摇滚", "周传雄", "黄昏"]
    assert "华语经典" in p["xiaohongshu"]["topics"]             # spaces stripped
    assert len(p["xiaohongshu"]["title"]) <= 20
    assert 6 <= len(p["channels"]["short_title"]) <= 16
    assert len(p["bilibili"]["tags"]) <= 10
    assert len(p["youtube"]["title"]) <= 100
    assert p["instagram"]["caption"].count("#") <= 30


def test_posts_english_song_in_chinese_locale():
    job = {"song": "I'm Still Standing", "artist": "Elton John", "song_en": "I'm Still Standing",
           "artist_en": "Elton John", "caption": {"title": "I'm Still Standing - Elton John｜吉他🎸solo"},
           "short_title": "Still Standing吉他"}
    cfg = {"hashtags": {"base_zh": ["电吉他"], "base_en": ["electricguitar", "guitarsolo"]},
           "platforms": {"bilibili": {}, "youtube": {}}, "locale": "zh"}
    p = meta.posts(job, cfg)
    assert p["youtube"]["title"] == "I'm Still Standing - Elton John｜吉他🎸solo"     # no English repeat
    assert p["xiaohongshu"]["title"] == "I'm Still Standing"                         # not cut mid-title
    assert p["channels"]["short_title"] == "Still Standing吉他"
    tags = [w for w in p["youtube"]["description"].split() if w.startswith("#")]
    assert len(tags) == len({t.lower() for t in tags})                                # no repeated hashtags
    job.pop("short_title")
    assert meta.posts(job, cfg)["channels"]["short_title"] == "I m Still"             # whole words only


def test_posts_english_locale_without_caption():
    job = {"song": "Hotel California", "artist": "Eagles", "tags_extra_en": ["classic rock"]}
    cfg = {"hashtags": {"base_zh": ["电吉他"], "base_en": ["electricguitar", "guitarsolo"]},
           "platforms": {"bilibili": {}, "youtube": {}}, "locale": "en",
           "caption": {"title": {"en": "{song} - {artist} | Guitar Solo", "zh": "{song}｜吉他"}}}
    p = meta.posts(job, cfg)
    assert p["youtube"]["title"] == "Hotel California - Eagles | Guitar Solo"
    assert "电吉他" not in p["youtube"]["tags"] and "HotelCalifornia" in p["youtube"]["tags"]
    assert "#electricguitar" in p["instagram"]["caption"] and "电吉他" not in p["instagram"]["caption"]
    md = meta.as_markdown(p, {"youtube": "me"}, "en")
    assert md.startswith("# Post text per platform") and "(account: me)" in md


def test_localized_defaults(tmp_path):
    from gcs import pipeline
    song = tmp_path / "s.yaml"
    song.write_text("song: A\nartist: B\nrpp: x.RPP\n", encoding="utf-8")
    job, cfg = pipeline.load_job(song)
    assert cfg["locale"] in ("en", "zh")
    assert pipeline.localized(cfg["platforms"]["order"], "en") == ["youtube", "instagram"]
    assert "电吉他" in pipeline.localized(cfg["video"]["subtitle"], "zh")
    song.write_text("song: A\nartist: B\nrpp: x.RPP\nlocale: fr\n", encoding="utf-8")
    with pytest.raises(SystemExit):
        pipeline.load_job(song)


def test_custom_platform_gets_generic_post_and_uploader(tmp_path, monkeypatch):
    from gcs.publish import uploader_class
    job = {"song": "Song", "artist": "Band", "caption": {"title": "Song - Band", "body": "hi"}}
    cfg = {"hashtags": {"base_zh": [], "base_en": ["guitar"]}, "locale": "en",
           "platforms": {"order": {"en": ["tiktok"]}, "bilibili": {}, "youtube": {},
                         "tiktok": {"variant": "9x16", "uploader": "my_up:TikTok", "max_tags": 3}}}
    p = meta.posts(job, cfg)
    assert p["tiktok"]["title"] == "Song - Band" and p["tiktok"]["tags"][0] == "guitar"
    assert "order" not in p
    (tmp_path / "my_up.py").write_text("class TikTok:\n    name = 'tiktok'\n")
    monkeypatch.syspath_prepend(str(tmp_path))
    assert uploader_class("tiktok", cfg["platforms"]["tiktok"], {}).__name__ == "TikTok"
    assert uploader_class("youtube", {}, {"youtube": int}) is int
    with pytest.raises(SystemExit):
        uploader_class("myspace", {}, {})
