#!/usr/bin/env bash
# Record the GIF of one run: ./record.sh RUN_DIR OUTPUT.gif
# RUN_DIR contains the model's skyline.py and the Go clone at ./go.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
run_dir="$(cd "$1" && pwd)"
out="$2"
tape="$(mktemp -t skyline).tape"
sed -e "s|@OUTPUT@|$out|" -e "s|@WORKDIR@|$run_dir|" "$here/record.tape.tmpl" > "$tape"
# warm uv's cache so the recording does not show dependency downloads
(cd "$run_dir" && timeout 60 uv run skyline.py go --until 2012-03-29 --duration 1 --plain > /dev/null 2>&1 || true)
vhs "$tape"
rm -f "$tape"
