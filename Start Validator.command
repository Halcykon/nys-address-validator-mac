#!/bin/bash
# Starts the NY Address Validator in your browser. No admin rights needed.
# Double-click this file in Finder. To stop the validator, close this window.
cd "$(dirname "$0")" || exit 1
. scripts/mac_common.sh

clear_quarantine
ensure_venv
ensure_sample_db

# For automatic tests: stop after the setup.
if [ -n "$VALIDATOR_SETUP_ONLY" ]; then
  echo "Setup is complete."
  exit 0
fi

URL="http://localhost:8501"
# Open the browser when the page is ready (at most 60 seconds).
if [ -z "$VALIDATOR_NO_BROWSER" ]; then
  (
    for _ in $(seq 1 60); do
      if curl -s -o /dev/null "$URL/_stcore/health"; then
        open "$URL"
        exit 0
      fi
      sleep 1
    done
  ) &
fi

echo
echo "Opening $URL ..."
echo "To stop the validator, close this window (click Terminate if Terminal asks)."
echo
"$VENV_PY" -m streamlit run app.py --server.headless true
