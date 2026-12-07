#!/bin/bash
# Installs FlipDot Mirror and sets it to start whenever the exhibit Mac logs in.
#
# Why a LaunchAgent (login session) and not a LaunchDaemon (boot) like the
# console: macOS only grants Camera permission to processes running in a
# logged-in user's session. A daemon can never get the camera. So for an
# unattended exhibit, turn on automatic login for this user
# (System Settings > Users & Groups > Automatically log in as...).
set -e
DIR="$(cd "$(dirname "$0")" && pwd)"
VENV="$DIR/.venv"
PORT="${FLIPDOT_MIRROR_PORT:-8081}"
LABEL="com.flipdot.mirror"
AGENT="$HOME/Library/LaunchAgents/$LABEL.plist"
UID_="$(id -u)"

if [ "$UID_" -eq 0 ]; then
  echo "Run this WITHOUT sudo — it installs for the logged-in user."
  exit 1
fi

echo ""
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo "  FLIPDOT MIRROR — INSTALLATION"
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

# People mode needs Python 3.10+. macOS's built-in python3 is 3.9, so look
# for a newer one first (python.org installer, Homebrew), newest first.
PY=""
for cand in python3.14 python3.13 python3.12 python3.11 python3.10; do
  for dir in /usr/local/bin /opt/homebrew/bin "/Library/Frameworks/Python.framework/Versions/${cand#python}/bin"; do
    if [ -x "$dir/$cand" ]; then PY="$dir/$cand"; break 2; fi
  done
  if command -v "$cand" >/dev/null 2>&1; then PY="$(command -v "$cand")"; break; fi
done
if [ -z "$PY" ]; then
  PY="$(command -v python3)"
  echo "  ! Only $("$PY" --version 2>&1) found. The mirror will run, but People mode"
  echo "    needs Python 3.10+. Install the latest Python from python.org, then"
  echo "    run ./install.sh again."
fi

echo "[ 1/4 ] Creating virtual environment with $("$PY" --version 2>&1)..."
if [ -d "$VENV" ] && ! "$VENV/bin/python3" -c 'import sys; sys.exit(sys.version_info < (3, 10))' 2>/dev/null \
   && "$PY" -c 'import sys; sys.exit(sys.version_info < (3, 10))'; then
  echo "        Existing environment is older than $("$PY" --version 2>&1) — rebuilding"
  rm -rf "$VENV"
fi
[ ! -d "$VENV" ] && "$PY" -m venv "$VENV" && echo "        Created" || echo "        Already exists"

echo "[ 2/4 ] Installing dependencies (OpenCV takes a minute)..."
"$VENV/bin/pip" install --quiet --upgrade pip
"$VENV/bin/pip" install --quiet -r "$DIR/requirements.txt"
echo "        Done"

echo "[ 3/4 ] Creating directories..."
mkdir -p "$DIR/logs" "$HOME/.flipdot-mirror" "$HOME/Library/LaunchAgents"
echo "        Done"

# Only one program can drive the panel. If the console is set to start at
# boot, it will hold the serial port and the mirror will wait forever.
if [ -f /Library/LaunchDaemons/com.flipdot.plist ]; then
  echo ""
  echo "  ! The FlipDot Console is installed as a boot service, and both programs"
  echo "    need the same serial port. Only one can drive the wall at a time."
  read -r -p "    Stop the console and keep it from starting at boot? [y/N] " ans
  if [[ "$ans" =~ ^[Yy]$ ]]; then
    sudo launchctl bootout system/com.flipdot 2>/dev/null || true
    sudo launchctl disable system/com.flipdot
    echo "    Console stopped and disabled. To bring it back later:"
    echo "      sudo launchctl enable system/com.flipdot"
    echo "      sudo launchctl bootstrap system /Library/LaunchDaemons/com.flipdot.plist"
  else
    echo "    Left the console alone. The mirror will show 'port in use' until the"
    echo "    console stops."
  fi
  echo ""
fi

echo "[ 4/4 ] Installing login service..."
cat > "$AGENT" << PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key>
  <array>
    <string>$VENV/bin/python3</string>
    <string>$DIR/app.py</string>
  </array>
  <key>WorkingDirectory</key><string>$DIR</string>
  <key>EnvironmentVariables</key>
  <dict>
    <key>FLIPDOT_MIRROR_PORT</key><string>$PORT</string>
    <key>PATH</key><string>/usr/bin:/bin:/usr/sbin:/sbin:/usr/local/bin</string>
  </dict>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>ThrottleInterval</key><integer>5</integer>
  <key>StandardOutPath</key><string>$DIR/logs/stdout.log</string>
  <key>StandardErrorPath</key><string>$DIR/logs/stderr.log</string>
</dict></plist>
PLIST
plutil -lint "$AGENT" > /dev/null

# bootout returns before launchd finishes tearing the job down; wait for it,
# or the bootstrap below races it and fails with EIO on every re-run.
launchctl bootout "gui/$UID_/$LABEL" 2>/dev/null || true
for _ in $(seq 1 50); do
  launchctl print "gui/$UID_/$LABEL" >/dev/null 2>&1 || break
  sleep 0.2
done
if ! launchctl bootstrap "gui/$UID_" "$AGENT"; then
  echo "        bootstrap raced — restarting existing job instead"
  launchctl kickstart -k "gui/$UID_/$LABEL"
fi
echo "        Service installed — starts at login and restarts if it crashes"

echo ""
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo "  DONE. Open http://$(scutil --get LocalHostName).local:$PORT"
echo "  Or:   http://$(ipconfig getifaddr en0 2>/dev/null || ipconfig getifaddr en1 2>/dev/null):$PORT"
echo ""
echo "  FIRST RUN: macOS should ask for Camera access on this Mac's screen."
echo "  Click Allow. If the page says the camera can't be opened, check"
echo "  System Settings > Privacy & Security > Camera, then run:"
echo "    launchctl kickstart -k gui/$UID_/$LABEL"
echo ""
echo "  Unattended exhibit: turn on automatic login for this user, or the"
echo "  mirror won't start after a power cut."
echo ""
echo "  Status:  launchctl print gui/$UID_/$LABEL | head -20"
echo "  Restart: launchctl kickstart -k gui/$UID_/$LABEL"
echo "  Logs:    tail -f $DIR/logs/mirror.log"
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
