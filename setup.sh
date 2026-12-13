#!/usr/bin/env bash
# One-time setup on the Mac.
set -euo pipefail
cd "$(dirname "$0")"
command -v brew >/dev/null || { echo "Install Homebrew first: https://brew.sh"; exit 1; }
command -v ffmpeg >/dev/null || brew install ffmpeg
python3 -m venv .venv
.venv/bin/pip install -q --upgrade pip
.venv/bin/pip install -q -e ".[publish,dev]"
ffmpeg -hide_banner -filters | grep -q zscale || echo "!! your ffmpeg lacks zscale (needed for iPhone HDR): brew reinstall ffmpeg"
[ -x /Applications/REAPER.app/Contents/MacOS/REAPER ] || echo "!! REAPER not found in /Applications (set reaper.binary in config/local.yaml)"
echo "OK. Use:  .venv/bin/gcs --help"
