#!/bin/bash
# Opens the setup and update page of the portable version:
# install or repair packages, get new NYS or NYC PAD data, update the tool.
# Double-click this file in Finder. To stop the tool, close this window.
cd "$(dirname "$0")" || exit 1
. scripts/mac_common.sh

clear_quarantine
PORTABLE_PY="$(portable_python)" ||
  fail "This file is only for the portable ZIP version. See README.md."
"$PORTABLE_PY" portable/launcher.py --setup "$@"
status=$?
if [ $status -ne 0 ]; then
  pause_close
fi
exit $status
