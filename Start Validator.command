#!/bin/bash
# Starts the NY Address Validator in your browser. No admin rights needed.
# Double-click this file in Finder. To stop the validator, close this window.
# In Terminal you can also give CSV files: ./Start\ Validator.command a.csv b.csv
# Make the paths of the given files complete before the "cd" below.
ARGS=()
for f in "$@"; do
  case "$f" in
    /*|-*) ARGS+=("$f") ;;
    *) ARGS+=("$PWD/$f") ;;
  esac
done
cd "$(dirname "$0")" || exit 1
set -- "${ARGS[@]}"
. scripts/mac_common.sh

clear_quarantine

# Portable version (the ZIP with its own Python in the "python" folder):
# the launcher shows a setup page with Install and Download buttons.
if PORTABLE_PY="$(portable_python)"; then
  "$PORTABLE_PY" portable/launcher.py "$@"
  status=$?
  if [ $status -ne 0 ]; then
    pause_close
  fi
  exit $status
fi

# Normal version: uses the Python that is installed on the Mac.
ensure_venv
ensure_sample_db

# For automatic tests: stop after the setup.
if [ -n "$VALIDATOR_SETUP_ONLY" ]; then
  echo "Setup is complete."
  exit 0
fi

URL="http://localhost:8501"
# The loading page shows a progress bar and opens the validator when it is ready.
if [ -z "$VALIDATOR_NO_BROWSER" ]; then
  open "scripts/loading.html"
fi

echo
echo "Starting the validator. Your browser shows the progress."
echo "To stop the validator, close this window (click Terminate if Terminal asks)."
echo
# CSV files given to this file (for example in Terminal) open in the validator.
"$VENV_PY" -m streamlit run app.py --server.headless true -- "$@"
