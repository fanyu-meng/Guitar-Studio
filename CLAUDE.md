# Notes for Claude

This repo turns a REAPER project (backing track + my guitar) and a separately
recorded phone video into finished videos, then publishes them. Read README.md
for the full picture. The owner writes in Chinese; reply in Chinese.

## The standing workflow (do this every time a new song comes in)

1. Create `songs/<YYYY-MM-DD>-<歌名>.yaml` by copying the latest one. Fill in:
   - `song`, `artist`, and `song_en` / `artist_en` (look up the official English names)
   - `rpp`: usually `~/Documents/REAPER Media/<歌名>/<歌名>.RPP`
   - `video`: file name of the phone video
   - `caption.title` / `caption.body`: use the owner's text **verbatim** when given.
     Default title format: `<歌名> - <歌手>｜吉他🎸solo`
   - `tags_extra` (5–8 Chinese) and `tags_extra_en` (3–6): fun, relevant extra
     hashtags (era / mood / the song's famous line / gear like Telecaster).
     The base tags 电吉他, 电吉他solo, 摇滚 + artist + song are added automatically.
2. `gcs inspect <rpp>` and check the guitar/backing track split; if the guess is wrong,
   set `tracks.guitar` in the song yaml.
3. `gcs make songs/<file>.yaml`. Read the log: sync confidence (should be > 1.5),
   fade start/end, guitar end, loudness (-14 LUFS / ≤ -1.5 dBTP).
4. **Show the owner the result and wait for explicit confirmation**: the 16:9 and 9:16
   videos, the covers and `posts.md`. Never publish before that.
5. After the owner confirms: `gcs approve songs/<file>.yaml`, then
   `gcs publish songs/<file>.yaml` (add `--submit` only if the owner asked for fully
   automatic posting). The account check must pass for every platform. Report
   per-platform results from `export/publish_log.json`.

## Rules

- Publishing is outward-facing: never run `publish --submit` without the owner's OK
  for that specific video. `publish` refuses unapproved or changed files by design;
  don't work around it.
- The owner's `config/local.yaml` sets `locale: zh`: Chinese titles, captions and hashtags
  on all five platforms. Keep the owner's own title/body text (including `solo`) verbatim;
  add English text only when the owner asks for bilingual posts.
- Accounts live in `config/local.yaml` → `accounts` (git-ignored, never commit or push them). Abort on a mismatch, don't "fix" it.
- **所有平台上传视频都不显示定位。** 在每个平台的发布页清除预选地点，关闭自动添加或展示位置，
  选择「不显示位置」或将地点留空。提交前核对预览和位置设置，自动发布也要核对。
  成片和封面在送审前检查并去除 GPS 位置信息。
- Don't commit media, exports, `config/local.yaml` or anything under `~/.gcs`.
- Run `pytest -q` after code changes.
