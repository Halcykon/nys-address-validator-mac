#!/bin/bash
# Adds the NYC PAD address file (bobaadr.txt) to data/ny_addresses.duckdb.
# Do "Build Reference.command" first. Then double-click this file in Finder,
# drag bobaadr.txt into the window and press Return.
cd "$(dirname "$0")" || exit 1
. scripts/mac_common.sh

ensure_venv
SRC="$(ask_path "Drag bobaadr.txt (from the unzipped PAD folder) into this window." "$1")" || exit 1
echo "Adding: $SRC"
"$VENV_PY" scripts/build_pad.py "$SRC"
status=$?
if [ $status -eq 0 ]; then
  echo
  echo "Done. Close the validator window and double-click \"Start Validator.command\" again."
fi
pause_close
exit $status
