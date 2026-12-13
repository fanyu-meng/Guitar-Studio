# Contributing · 参与开发

Issues and pull requests are welcome, in English or Chinese. 欢迎用中文或英文提 issue 和 PR。

* Set up: `./setup.sh` (macOS) or `python3 -m venv .venv && .venv/bin/pip install -e ".[publish,dev]"`.
* Run the tests before sending a change: `.venv/bin/pytest -q`. They need `ffmpeg` on the PATH;
  the Accelerate tests run only on macOS.
* Keep song-specific choices (times, crops, fonts, captions) in song files and `config/`,
  not in code. A feature that only one song needs belongs in that song's yaml.
* Never commit personal data: account names, `config/local.yaml`, media, exports, `~/.gcs`.
* Platform uploaders (`gcs/publish/platforms.py`) depend on each site's page structure.
  When a site changes, keep the old selectors as fallbacks next to the new ones.
* A new upload platform is a subclass of `Uploader` registered in `UPLOADERS`, plus an
  entry under `platforms:` in `config/defaults.yaml` and its caption rules in `gcs/meta.py`.
