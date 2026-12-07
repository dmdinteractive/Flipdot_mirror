# FlipDot Mirror

Turns the AlfaZeta flip dot wall into a live camera mirror. Visitors walk up
and see their outline (or a dithered photo, posterised image or outlines)
flip into place. When nobody has moved for a while, an attract animation
plays, and the mirror snaps back as soon as someone steps in.

This is the camera mirror that used to live in the FlipDot Console
([FlipPyDot](https://github.com/dmdinteractive/FlipPyDot)) Camera tab, split
out into its own program as of console V8.8. The picture processing is
unchanged, so the wall looks exactly the same as it did before.

## Install

On the exhibit Mac:

```bash
git clone https://github.com/dmdinteractive/Flipdot_mirror.git
cd Flipdot_mirror
./install.sh
```

Then open `http://<mac-name>.local:8081`.

The first time it runs, macOS asks for **Camera** access on the Mac's own
screen. Click Allow.

## People vs Silhouette

Two modes show just the visitors and blank out the room:

- **People** (person detection): a small neural network, Google's MediaPipe
  Selfie Segmentation model, finds the people in every frame. They stay on
  the wall when they stand still, nothing else in the room shows up, and the
  outline is smooth. Tune it with **Person Outline** (lower catches hair and
  loose clothes, higher tightens) and **Outline Steadiness** (stops
  shimmering, at the cost of lagging fast movement).
- **Silhouette** (motion): shows whatever is *moving*. Cheap and simple, but
  a visitor who stands still fades away within a few seconds, and moving
  shadows or lighting changes show up too.

People mode runs on the Mac itself (no internet), in a few milliseconds per
frame. The model file ships in `models/`; the runner is the `ai-edge-litert`
package. If either is missing, the page says so and the wall falls back to
Silhouette rather than going dark.

### Upgrading Python

People mode needs Python 3.10 or newer. macOS's built-in `python3` is 3.9,
and LiteRT's Python 3.9 build is broken on Apple Silicon. It installs, but
can't load, because it is missing one of its own library files. If the page
says People mode needs a newer Python:

1. Install the latest Python 3.13 from python.org/downloads/macos (the
   "macOS 64-bit universal2 installer").
2. In this folder, rebuild the environment:

   ```bash
   rm -rf .venv
   /usr/local/bin/python3.13 -m venv .venv
   .venv/bin/pip install --upgrade pip
   .venv/bin/pip install -r requirements.txt
   ```

`install.sh` now picks the newest Python it can find automatically, and
rebuilds an older environment when a newer Python is available.

## One program drives the wall at a time

The mirror and the console both talk to the panel over the same USB-RS485
serial port, and only one of them can do that at a time. Both lock the port
when they open it. Whichever one starts second shows "port in use" and keeps
retrying every 10 seconds, so it takes over as soon as the other one quits.

To switch the wall from the console to the mirror:

```bash
sudo launchctl bootout system/com.flipdot          # stop the console
launchctl kickstart gui/$(id -u)/com.flipdot.mirror # start the mirror
```

And back again:

```bash
launchctl bootout gui/$(id -u)/com.flipdot.mirror
sudo launchctl bootstrap system /Library/LaunchDaemons/com.flipdot.plist
```

If the console is set to start at boot, `install.sh` offers to turn that off.

## Why it starts at login, not at boot

The console runs as a LaunchDaemon, which starts at power-on before anyone
logs in. The mirror can't do that: macOS only lets programs running in a
logged-in user's session use the camera. So the mirror is installed as a
LaunchAgent, which starts when the user logs in. For an unattended exhibit,
turn on **automatic login** for that user (System Settings › Users & Groups)
so the mirror comes back after a power cut.

## How it's put together

```
app.py              Web server (Flask) and startup. Port 8081.
backend/
  settings.py       Every setting: default, web form layout, live values
  camera.py         Webcam capture thread and camera discovery
  people.py         Person detection for People mode (runs models/*.tflite)
  mirror.py         Camera frame -> dots (MirrorProcessor), the endless show
                    with idle fallback (MirrorShow), and the Runner, which is
                    the only code that writes to the panel
  idle.py           Attract animations (copied from the console's generative.py)
  display.py        Serial link to the panel, with auto-reconnect and port lock
  config.py         Reads and writes ~/.flipdot-mirror/
frontend/           The web page: index.html, js/app.js, css/style.css
models/             The person model, with its source and licence
```

What happens on each frame (about 10 per second):

1. **camera.py** keeps only the newest camera frame, so a slow panel never
   falls behind a 30 fps camera.
2. **MirrorProcessor** crops the frame to the panel's 2:1 shape, applies
   zoom/pan and mirroring. In People mode it asks the person model which
   dots are a person. In the other modes it works out what is moving with
   OpenCV's background subtractor (Silhouette lights only the moving parts).
3. **MirrorShow** checks how much of the frame is a person (People) or is
   moving (other modes). Below the Presence Threshold for `Idle After`
   seconds, it switches to the idle animation.
4. **Runner** sends the frame to the panel. It never sends faster than the
   serial link can carry (57600 baud ÷ 18 modules ≈ 10 fps) and skips
   frames that haven't changed, so an empty room doesn't keep the wire busy.

Settings are re-read on every frame, so changes on the web page show up on the
wall right away.

## Settings and files

| What | Where |
|---|---|
| Mirror settings | `~/.flipdot-mirror/settings.json` |
| Serial port, baud, module layout | `~/.flipdot-mirror/panel.json` |
| Logs | `logs/mirror.log` in the install folder |

On first run, the port, baud rate and module layout are copied from the
console's `~/.flipdot/` (including the layout the Panel Wizard built), and so
are the old Camera tab settings. The console's files are only read, never
changed. To change the layout, run the console's Panel Wizard, then delete
`~/.flipdot-mirror/panel.json` and restart the mirror.

## Day to day

```bash
./start.sh       # run in Terminal instead of as a service (Ctrl-C to quit)
./update.sh      # pull the latest from GitHub and restart
./uninstall.sh   # stop starting at login (code and settings are kept)
tail -f logs/mirror.log
```

Environment overrides: `FLIPDOT_MIRROR_PORT` (web port, default 8081),
`FLIPDOT_PORT` and `FLIPDOT_BAUD` (serial).
