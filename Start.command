#!/bin/sh
set -eu
cd "$(dirname "$0")"
python3 radar.py scan || echo "Check the feed status and any file errors."
open data/out/index.html
exec python3 -u radar.py watch --hours 48
