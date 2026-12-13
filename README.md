# Guitar Cover Studio

**English** · [中文](README.zh-CN.md)

Turn a **DAW guitar recording** (a REAPER project, or stems from Logic, Ableton,
Cubase, GarageBand…) and a **phone video** of you playing into finished,
social-ready guitar cover videos — automatically synced, faded, loudness-normalized,
titled, in 16:9 and 9:16 — and optionally upload them to YouTube, Instagram
Reels, Bilibili, Xiaohongshu (RED) and WeChat Channels.

It replaces the manual iMovie/Premiere routine: line up the audio, fade in and
out, add a title, match loudness, export twice, write captions.

```bash
gcs make songs/my-song.yaml      # -> export/My Song-Artist_16x9.mp4, _9x16.mp4, covers, captions
```

## Features

| | |
|---|---|
| **Audio–video sync** | The phone mic mostly hears your strings. Onset cross-correlation against the clean guitar track lines them up to ~10 ms (under ⅓ of a frame), checks clock drift, and can verify itself with an independent spectral measurement (`sync_check: spectrum`). |
| **Real mix, with plugins** | For REAPER projects it renders a copy of your project headlessly, with every plugin (amp sims, reverb…). Your `.RPP` is never modified. Or give it stems from any DAW. |
| **Guitar fade-out** | Measures the backing track's fade and writes the *same* curve onto the guitar, so both fade together. Or draw your own curve in dB. |
| **Start / end** | From project t=0 to where the guitar actually stops, plus a short tail. |
| **Mastering** | -14 LUFS integrated, -1.5 dBTP true peak (the YouTube / Instagram / Spotify target) with static gain + 4× oversampled limiting, no pumping. |
| **Picture** | iPhone HDR (HLG / Dolby Vision) correctly tone-mapped to SDR BT.709, so it doesn't look washed out in apps; light denoise, contrast, sharpening. |
| **Two formats** | `_16x9.mp4` 1920×1080 (YouTube, Bilibili) and `_9x16.mp4` 1080×1920 (Shorts, Reels, TikTok-style). |
| **Keyframed edits** | Optional multi-camera feel from one take: push in on the fretting hand, cut wide, split the portrait version into neck + picking hand. Pure data in the song file — no code. |
| **Titles & covers** | Title overlay, 16:9 / 3:4 / 9:16 covers from the sharpest frame (or frames you choose). |
| **Captions** | Title, description and hashtags per platform, within each platform's limits, in English or Chinese. |
| **Publishing** | Fills in each platform's upload page in a dedicated Chrome. Nothing is posted before you run `gcs approve`, and it checks the logged-in account name first. |

## Quick start

Requirements: Python ≥ 3.10, `ffmpeg` with `zscale` (for HDR phone footage), and
REAPER only if you use `.RPP` projects.

```bash
git clone https://github.com/fanyu-meng/Guitar-Studio.git
```

```bash
cd Guitar-Studio && ./setup.sh
```

`setup.sh` uses Homebrew on macOS. On Linux: install ffmpeg (with zimg/zscale)
from your distribution, then `python3 -m venv .venv && .venv/bin/pip install -e ".[publish,dev]"`.

1. Record: backing track + your guitar in your DAW, and film yourself with a phone at the same time.
2. Write a song file, e.g. copy [`examples/stems-song.yaml`](examples/stems-song.yaml) (any DAW)
   or [`examples/rpp-song.yaml`](examples/rpp-song.yaml) (REAPER) to `songs/my-song.yaml`:

   ```yaml
   song: Hotel California
   artist: Eagles
   stems: {guitar: guitar.wav, backing: backing.wav}   # or: rpp: ~/path/to/project.RPP
   video: IMG_1234.MOV
   ```

3. Render, then **watch the result**:

   ```bash
   .venv/bin/gcs make songs/my-song.yaml
   ```

   Output goes to `export/` next to your project: both videos, three covers,
   `posts.md` (captions per platform) and `state.json` (sync offset, fade, loudness).
   Read the log: sync confidence should be above 1.5.

4. Happy with it? Unlock publishing and upload:

   ```bash
   .venv/bin/gcs approve songs/my-song.yaml
   ```

   ```bash
   .venv/bin/gcs publish songs/my-song.yaml
   ```

   By default every upload page is **filled in and left for you to press Publish**.
   `--submit` presses it for you; `-p youtube -p instagram` limits the platforms.

## Keyframed edits (optional)

Without an `edit:` section you get the full frame (and a blurred-background
portrait version). With one, every output frame is composed from panels whose
crop follows keyframes:

```yaml
edit:
  grade: natural            # gentle HLG->SDR for iPhone HDR; anything else uses ffmpeg tone mapping
  landscape:
    size: [1920, 1080]
    layout:
      crop:                 # [project seconds, [centre_x, centre_y, width]], eased in between
        - [0.0, [936, 589, 1738]]
        - [8.8, [860, 625, 1560]]
        - [8.8, [738, 716, 1104]]   # same time twice = hard cut
  vertical:
    size: [1080, 1920]
    layout: solo
    segments: [{from: 16.7, to: 20.7, layout: split}]
  layouts:
    solo:  {x: [[0, 635], [4.2, 893]], w: 579, bottom: 1078}    # any number may be keyframed
    split: {background: [11, 12, 16], panels: [
             {at: [0, 0],    size: [1080, 1048], x: 1130, y: 554, w: 703},
             {at: [0, 1056], size: [1080, 864],  x: 532,  y: 712, w: 658}]}
```

* Times are **project time** (DAW t=0), so re-measuring the sync never shifts your cuts.
  Coordinates are source pixels, top-left origin.
* `gcs edit-template songs/my-song.yaml` prints a starting point with cuts on your
  phrases (where the guitar comes back after a breath).
* `gcs make` warns with the exact time if a crop leaves the frame.
* Examples: [`examples/keyframed-edit.yaml`](examples/keyframed-edit.yaml) and a real
  one in `songs/2026-12-13-黄昏.yaml` (one iPhone take, two split-screen passages).
* Uses Apple Accelerate on macOS (`gcs/reframe.cpp`, compiled on first use) and
  numpy/Pillow elsewhere.

## Hand-drawn guitar fade

```yaml
fade:
  mode: curve
  points: [[39.5, 0], [44.5, -9], [47.0, -18], [49.0, -30], [50.5, -inf]]   # [project s, dB]
  # slopes: [...]       # optional tangents (linear gain / s); default: smooth and monotone
timeline: {end: fade}   # end the video where the fade ends (default: where the guitar stops)
```

For REAPER the curve becomes a volume envelope on the guitar track. With
`--mix` and a mix that already contains it, add `printed: true`.

## Configuration

Song files override [`config/defaults.yaml`](config/defaults.yaml); machine and
personal settings go in `config/local.yaml` (git-ignored — copy
[`config/local.example.yaml`](config/local.example.yaml)).

```yaml
locale: en                         # en | zh: language of titles/captions, default platforms
tracks: {guitar: ["^Lead Gtr$"]}   # if the guitar track isn't detected by its name
sync_offset: 5.30                  # manual: video time at which project t=0 happens
fade: {start: 58.0, end: 66.0}     # fixed guitar fade
timeline: {tail: 2.0}              # seconds kept after the guitar stops
sync_check: spectrum               # independent second sync measurement
loudness: {integrated: -16}        # e.g. -16 LUFS for Apple Podcasts
video: {title_hold: 6, sharpen: "cas=strength=0.3"}
```

`locale: en` publishes to YouTube and Instagram; `locale: zh` adds Bilibili,
Xiaohongshu and WeChat Channels and writes Chinese captions and hashtags. Set
`platforms: {order: [...]}` to choose yourself.

## Publishing

None of these platforms offers personal accounts an upload API that keeps videos
public, so uploads use browser automation in a **dedicated Chrome profile**
(`~/.gcs/chrome-profile`, a normal Chrome — Google and WeChat often refuse
automation browsers). Log in once:

```bash
.venv/bin/gcs browser --login
```

Put the account name each platform shows into `config/local.yaml` → `accounts`.
`gcs publish` compares it with the logged-in account and refuses to upload on a
mismatch or when it's missing. Check without uploading:

```bash
.venv/bin/gcs publish songs/my-song.yaml --check-accounts
```

### Other platforms

Add your own uploader without touching this repo: a subclass of
`gcs.publish.platforms.Uploader` in any importable module, then

```yaml
platforms:
  order: {en: [youtube, instagram, tiktok]}
  tiktok: {variant: 9x16, cover: cover_9x16.jpg, uploader: "my_uploaders:TikTok", max_tags: 5}
```

It receives a generic post (`title`, `description`, `tags`) in your locale.

## No REAPER?

Export stems (see Quick start) — the mix is the sum of your stems, effects
included. With only an `.RPP` and no REAPER, `--no-reaper` mixes the raw media
without plugins (preview quality), and `--mix finished.wav` uses a mix you
exported yourself.

## Known limitations

* When a platform redesigns its upload page a selector may break: that platform
  reports an error, the others continue, and you finish it in the open tab.
* Publishing runs on the machine where you logged in.
* Without a clean guitar track (DI or stem), sync falls back to the full mix.

## Development

```bash
.venv/bin/pytest -q
```

Code map: `gcs/rpp.py` (REAPER project read/write), `stems.py` (stems input),
`audio.py` (mixdown, envelopes, fades), `sync.py` (audio–video sync),
`master.py` (loudness), `video.py` (default ffmpeg edit), `reframe.py` +
`reframe.cpp` (keyframed edits), `titles.py` (titles, covers), `meta.py`
(captions, hashtags), `pipeline.py` (glue), `publish/` (uploaders).
See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

[MIT](LICENSE)
