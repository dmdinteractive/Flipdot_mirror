#!/bin/bash
# Run the mirror in this Terminal window (Ctrl-C to quit). Useful for testing,
# and for granting Camera permission the first time.
DIR="$(cd "$(dirname "$0")" && pwd)"
VENV="$DIR/.venv"
if [ ! -d "$VENV" ]; then echo "Run ./install.sh first"; exit 1; fi
if launchctl print "gui/$(id -u)/com.flipdot.mirror" >/dev/null 2>&1; then
  echo "The mirror service is already running — stop it first with:"
  echo "  launchctl bootout gui/$(id -u)/com.flipdot.mirror"
  exit 1
fi
export FLIPDOT_MIRROR_PORT="${FLIPDOT_MIRROR_PORT:-8081}"
exec "$VENV/bin/python3" "$DIR/app.py"
