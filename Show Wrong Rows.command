#!/bin/bash
# Shows the rows with a wrong address from the last probe run, without house numbers.
# It does not run the probes again. It takes a few seconds.
cd "$(dirname "$0")" || exit 1
. scripts/mac_common.sh

clear_quarantine
# Portable version: use its own Python. Normal version: use .venv.
if ! PY="$(portable_python)"; then
  PY="$VENV_PY"
fi
if [ ! -x "$PY" ]; then
  fail "Double-click \"Start Validator.command\" once first."
fi
"$PY" scripts/phase0_wrong_rows.py "$@"
status=$?
pause_close
exit $status
