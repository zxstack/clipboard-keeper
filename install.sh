#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
BIN="$HOME/.local/bin"
APPS="$HOME/.local/share/applications"
AUTO="$HOME/.config/autostart"
ICONS="$HOME/.local/share/icons/hicolor/scalable/apps"

mkdir -p "$BIN" "$APPS" "$AUTO" "$ICONS"
chmod +x "$ROOT/run.py"
ln -sfn "$ROOT/run.py" "$BIN/clipboard-keeper"
cp "$ROOT/data/icon.svg" "$ICONS/clipboard-keeper.svg"
sed "s|python3 /home/radi/Projects/clipboard-keeper/run.py|python3 $ROOT/run.py|" \
  "$ROOT/data/clipboard-keeper.desktop" > "$APPS/clipboard-keeper.desktop"
cp "$APPS/clipboard-keeper.desktop" "$AUTO/clipboard-keeper.desktop"
update-desktop-database "$APPS" >/dev/null 2>&1 || true
echo "Installed. Run: clipboard-keeper"
echo "Hotkey: Ctrl+Alt+V"
