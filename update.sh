#!/bin/bash
DIR="$(cd "$(dirname "$0")" && pwd)"
VENV="$DIR/.venv"
echo "Updating FlipDot Mirror from GitHub..."
cd "$DIR"
git fetch origin
git reset --hard origin/main
"$VENV/bin/pip" install --quiet -r requirements.txt
launchctl kickstart -k "gui/$(id -u)/com.flipdot.mirror" 2>/dev/null \
  && echo "Done — service restarted" \
  || echo "Done — service not installed; start with ./start.sh or ./install.sh"
