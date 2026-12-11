#!/bin/bash
# Builds data/ny_addresses.duckdb from the NYS Address Points file.
# Double-click this file in Finder, then drag the downloaded CSV file
# (or the unzipped .gdb folder) into the window and press Return.
cd "$(dirname "$0")" || exit 1
. scripts/mac_common.sh

ensure_venv
SRC="$(ask_path "Drag the NYS Address Points CSV file (or the .gdb folder) into this window." "$1")" || exit 1
echo "Building from: $SRC"
echo "This can take several minutes. Do not close this window."
"$VENV_PY" scripts/build_reference.py "$SRC"
status=$?
if [ $status -eq 0 ]; then
  echo
  echo "Done. Close the validator window and double-click \"Start Validator.command\" again."
fi
pause_close
exit $status
