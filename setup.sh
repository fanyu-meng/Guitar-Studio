#!/usr/bin/env bash
# One-time setup (macOS with Homebrew, or Linux with ffmpeg already installed).
set -euo pipefail
cd "$(dirname "$0")"
if ! command -v ffmpeg >/dev/null; then
  if command -v brew >/dev/null; then
    brew install ffmpeg
  else
    echo "Install ffmpeg first (macOS: https://brew.sh then 'brew install ffmpeg'; Linux: your package manager)."
    exit 1
  fi
fi
python3 -m venv .venv
.venv/bin/pip install -q --upgrade pip
.venv/bin/pip install -q -e ".[publish,dev]"
# capture first: `grep -q` closing the pipe early would trip pipefail and print a false warning
filters="$(ffmpeg -hide_banner -filters 2>/dev/null || true)"
grep -q zscale <<<"$filters" || echo "!! your ffmpeg lacks zscale (needed for iPhone HDR footage)"
[ -f config/local.yaml ] || echo "-- copy config/local.example.yaml to config/local.yaml for your accounts and settings"
if [ "$(uname)" = "Darwin" ] && [ ! -x /Applications/REAPER.app/Contents/MacOS/REAPER ]; then
  echo "-- REAPER not found in /Applications: fine if you use stems; else set reaper.binary in config/local.yaml"
fi
echo "OK. Use:  .venv/bin/gcs --help"
