#!/bin/bash
# Stops the mirror from starting at login. Leaves the code, venv and
# ~/.flipdot-mirror settings alone.
AGENT="$HOME/Library/LaunchAgents/com.flipdot.mirror.plist"
launchctl bootout "gui/$(id -u)/com.flipdot.mirror" 2>/dev/null || true
rm -f "$AGENT"
echo "Mirror service removed — it will no longer start at login."
echo "Run it by hand with ./start.sh, or re-enable with ./install.sh"
