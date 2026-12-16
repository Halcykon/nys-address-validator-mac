#!/bin/bash
# Large accuracy test: 3000 test addresses for each kind of ordinary error (probe C).
# It changes nothing. It can take a long time. The window shows the progress.
# Output folder: phase0_output_large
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
"$PY" scripts/phase0_probes.py --ordinary-cases 3000 --out phase0_output_large "$@"
status=$?
pause_close
exit $status
