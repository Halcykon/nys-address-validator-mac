#!/bin/bash
# Puts a "NY Address Validator" shortcut with an icon on your desktop.
# Double-click the shortcut to start the validator.
# Admin rights are not necessary. Run this file again if you move this folder.
cd "$(dirname "$0")" || exit 1
. scripts/mac_common.sh

clear_quarantine
DIR="$(pwd -P)"
DESKTOP="${VALIDATOR_DESKTOP:-$HOME/Desktop}"
LINK="$DESKTOP/NY Address Validator.command"
[ -d "$DESKTOP" ] || fail "The Desktop folder was not found: $DESKTOP"

# The shortcut is a small launcher that starts "Start Validator.command" in this folder.
{
  echo '#!/bin/bash'
  echo '# Made by "Make Desktop Shortcut.command". Starts the NY Address Validator.'
  printf 'exec %q "$@"\n' "$DIR/Start Validator.command"
} > "$LINK" || fail "Could not write the shortcut: $LINK"
chmod +x "$LINK"

# Give the shortcut the validator icon. If macOS does not allow it, the shortcut works without it.
if command -v osascript >/dev/null 2>&1; then
  osascript -l JavaScript - "$DIR/docs/validator.ico" "$LINK" >/dev/null 2>&1 <<'JS' ||
function run(argv) {
  ObjC.import("AppKit");
  var img = $.NSImage.alloc.initWithContentsOfFile(argv[0]);
  return $.NSWorkspace.sharedWorkspace.setIconForFileOptions(img, argv[1], 0);
}
JS
    echo "Note: macOS did not let this file set the icon. The shortcut works without it."
fi

echo "Made the shortcut: $LINK"
pause_close
