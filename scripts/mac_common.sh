# Shared steps for the Mac launchers (*.command). Do not run this file directly.
# Written for the bash 3.2 that comes with macOS.

# The tested packages. If one of them does not import, the launcher installs them again.
PACKAGES_IMPORT="import duckdb, streamlit, pandas, usaddress, rapidfuzz, openpyxl, jellyfish"
VENV_PY=".venv/bin/python"

# Wait for Return before the window closes, so that the user can read the messages.
# In CI (no keyboard), do not wait.
pause_close() {
  if [ -t 0 ] && [ -z "$CI" ]; then
    echo
    read -r -p "Press Return to close this window. " _
  fi
}

# Messages go to stderr, so that they show also inside $(...).
fail() {
  echo >&2
  echo "ERROR: $1" >&2
  pause_close
  exit 1
}

# Remove the macOS "downloaded from the internet" mark from the other launchers,
# so that they open with a double-click after the user allowed this one.
# In the portable version, remove it also from the bundled Python, because
# macOS does not start a marked program that is not from the App Store.
clear_quarantine() {
  if command -v xattr >/dev/null 2>&1; then
    xattr -d com.apple.quarantine ./*.command 2>/dev/null
    if [ -d python ] && xattr -p com.apple.quarantine portable/launcher.py >/dev/null 2>&1; then
      echo "First start: allowing the bundled Python to run..."
      xattr -r -d com.apple.quarantine . 2>/dev/null
    fi
  fi
  return 0
}

# Portable version (the ZIP with its own Python in the "python" folder):
# print the path of the Python for this Mac, or nothing.
portable_python() {
  local arch
  arch="$(uname -m)"
  # In Rosetta, uname says x86_64 on an Apple Silicon Mac. Use the native Python.
  if [ "$(sysctl -n hw.optional.arm64 2>/dev/null)" = "1" ]; then
    arch=arm64
  fi
  if [ -x "python/$arch/bin/python3" ]; then
    printf '%s' "python/$arch/bin/python3"
    return 0
  fi
  return 1
}

# Print the path of a Python 3.10 or newer, or nothing.
# Do not use /usr/bin/python3: it is Python 3.9, or a stub that opens an
# "install developer tools" dialog.
find_python() {
  local c
  for c in python3.14 python3.13 python3.12 python3.11 python3.10 \
           /Library/Frameworks/Python.framework/Versions/3.1[0-9]/bin/python3 \
           /opt/homebrew/bin/python3 /usr/local/bin/python3; do
    if command -v "$c" >/dev/null 2>&1 &&
       "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; then
      command -v "$c"
      return 0
    fi
  done
  return 1
}

# Make the .venv folder and install the packages when it is necessary.
# In the portable version, use the bundled Python instead of a .venv.
ensure_venv() {
  local pp
  if pp="$(portable_python)"; then
    VENV_PY="$pp"
    if ! "$VENV_PY" -c "$PACKAGES_IMPORT" 2>/dev/null; then
      echo "Installing the Python packages. This takes 1-3 minutes..."
      "$VENV_PY" portable/launcher.py --install ||
        fail "The package install failed. Read the messages above. See README.md."
    fi
    return 0
  fi
  # A .venv from a Python that was removed or upgraded does not start. Make it again.
  if [ -e "$VENV_PY" ] && ! "$VENV_PY" -c "pass" 2>/dev/null; then
    echo "The .venv folder does not work with the installed Python. Making it again..."
    rm -rf .venv
  fi
  if [ ! -x "$VENV_PY" ]; then
    local py
    py="$(find_python)" || fail "Python 3.10 or newer was not found. Install it from https://www.python.org/downloads/macos/ (see README.md, Setup step 1). Then start this file again."
    echo "First start: setting up with $py. This takes 1-2 minutes..."
    "$py" -m venv .venv || fail "Could not make the .venv folder. Read the messages above."
  fi
  # Install or repair the packages each time one of them is missing,
  # for example after an install that stopped before it was complete.
  if ! "$VENV_PY" -c "$PACKAGES_IMPORT" 2>/dev/null; then
    echo "Installing the Python packages into .venv. This takes 1-2 minutes..."
    "$VENV_PY" -m pip install --upgrade pip
    "$VENV_PY" -m pip install --no-cache-dir -r requirements.txt ||
      fail "The package install failed. Read the messages above. See README.md."
  fi
}

# Make the small synthetic sample database if there is no database yet.
ensure_sample_db() {
  if [ ! -f data/ny_addresses.duckdb ] && [ ! -f data/sample.duckdb ]; then
    echo "No reference data yet. Building the small SYNTHETIC sample for a demo..."
    if ! "$VENV_PY" scripts/build_reference.py sample/sample_reference.csv --out data/sample.duckdb ||
       ! "$VENV_PY" scripts/build_pad.py sample/sample_pad_bobaadr.txt --db data/sample.duckdb; then
      rm -f data/sample.duckdb
      fail "Building the sample database failed. Read the messages above."
    fi
  fi
}

# Clean a path that the user dragged into the Terminal window.
# Terminal writes "/Users/me/My\ File.csv " (backslashes before spaces,
# a space at the end). Some apps put quotes around the path.
clean_path() {
  local p="$1"
  # Remove spaces at the start and at the end.
  p="${p#"${p%%[![:space:]]*}"}"
  p="${p%"${p##*[![:space:]]}"}"
  # Remove one pair of quotes around the path.
  case "$p" in
    \'*\') p="${p#\'}"; p="${p%\'}" ;;
    \"*\") p="${p#\"}"; p="${p%\"}" ;;
    *) p="$(printf '%s' "$p" | sed -e 's/\\\(.\)/\1/g')" ;;
  esac
  case "$p" in
    "~/"*) p="$HOME/${p#\~/}" ;;
  esac
  printf '%s' "$p"
}

# Ask for a file. Use the first argument if there is one.
# $1 = text of the question, $2 = argument from the command line (can be empty).
ask_path() {
  local answer
  if [ -n "$2" ]; then
    answer="$2"
  else
    echo "$1" >&2
    echo "Then press Return." >&2
    read -r -p "> " answer
    answer="$(clean_path "$answer")"
  fi
  [ -n "$answer" ] || fail "You did not give a file."
  [ -e "$answer" ] || fail "This file does not exist: $answer"
  printf '%s' "$answer"
}
