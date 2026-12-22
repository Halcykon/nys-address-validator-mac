#!/bin/bash
# Updates the program files to the newest version from GitHub.
# Keeps your data, .venv and python folders. Git and admin rights are not necessary.
# Close the validator first. Then double-click this file in Finder.
# To use a ZIP that you downloaded yourself, run in Terminal:
#   ./Update\ Validator.command /path/to/the.zip
cd "$(dirname "$0")" || exit 1
. scripts/mac_common.sh

clear_quarantine
if PY="$(portable_python)"; then
  :
elif [ -x "$VENV_PY" ] && "$VENV_PY" -c "pass" 2>/dev/null; then
  PY="$VENV_PY"
else
  PY="$(find_python)" || fail "Python was not found. Double-click \"Start Validator.command\" once first. See README.md."
fi
# A folder from an older ZIP does not have the update program yet: get it first.
if [ ! -f scripts/update_tool.py ]; then
  echo "Getting the update program from GitHub..."
  "$PY" -c "import urllib.request as u; u.urlretrieve('https://raw.githubusercontent.com/Halcykon/nys-address-validator-mac/main/scripts/update_tool.py', 'scripts/update_tool.py')" ||
    fail "Cannot reach GitHub. Check the internet connection."
fi
# bash reads a script while it runs, and the update can replace this file.
# So the rest is in one block: bash reads the whole block before it starts.
{
  if [ -n "$1" ]; then
    "$PY" scripts/update_tool.py --zip "$1"
  else
    "$PY" scripts/update_tool.py
  fi
  status=$?
  pause_close
  exit $status
}
