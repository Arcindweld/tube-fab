#!/bin/bash
# Installs the TubeFab add-in for Fusion (current user, no admin needed).
# Double-click in Finder. If macOS blocks it: right-click > Open > Open.
set -e
HERE="$(cd "$(dirname "$0")" && pwd)"
SRC="$HERE/TubeFab"
ADDINS="$HOME/Library/Application Support/Autodesk/Autodesk Fusion 360/API/AddIns"
DEST="$ADDINS/TubeFab"
if [ "$1" = "--uninstall" ]; then
  rm -rf "$DEST"
  echo "TubeFab add-in removed. (Your die library in ~/TubeFab was kept.)"
  exit 0
fi
if [ ! -f "$SRC/TubeFab.manifest" ]; then
  echo "Can't find the TubeFab folder next to this installer. Unzip the whole download first."
  exit 1
fi
VER=$(sed -n 's/.*"version": *"\([^"]*\)".*/\1/p' "$SRC/TubeFab.manifest")
mkdir -p "$ADDINS"
rm -rf "$DEST"
cp -R "$SRC" "$DEST"
find "$DEST" -name "__pycache__" -type d -prune -exec rm -rf {} +
xattr -dr com.apple.quarantine "$DEST" 2>/dev/null || true
if pgrep -xq "Autodesk Fusion" || pgrep -q "Autodesk Fusion"; then
  echo "Fusion is running. It will pick up TubeFab the next time it starts."
fi
echo
echo "TubeFab $VER installed to:"
echo "  $DEST"
echo
echo "Start (or restart) Fusion. TubeFab loads automatically: look for the TUBEFAB panel on the"
echo "Design > Solid tab. If it does not appear: Utilities > Add-Ins > Scripts and Add-Ins >"
echo "TubeFab > Run (tick 'Run on Startup')."
