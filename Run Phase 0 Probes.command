#!/bin/bash
# Runs the Phase 0 probes: checks the audit findings against the reference data.
# It changes nothing. The report opens in your browser when it is done.
# Output folder: phase0_output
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
"$PY" scripts/phase0_probes.py "$@"
status=$?
pause_close
exit $status
