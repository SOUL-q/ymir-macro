#!/usr/bin/env bash
# =====================================================================
#  Ymir Macro - build script for LINUX and macOS (the build.bat of those two)
#
#  Put this file next to main.py, change.md and the "image" / "guides" folders, then:
#      chmod +x build.sh
#      ./build.sh
#
#  Linux  -> dist/ymir            (one single executable)
#  macOS  -> dist/ymir.app        (+ dist/ymir-mac.zip, ready to share)
#
#  A build only runs on the system it was made on: build on Linux for Linux, on a Mac for a Mac
#  (an Apple Silicon build does not run on Intel Macs and the other way round).
# =====================================================================
set -euo pipefail
cd "$(dirname "$0")"

NAME="ymir"                 # name of the program that comes out
ENTRY="main.py"
VENV=".venv-build"          # a private python environment, so nothing is installed system-wide
PY="${PYTHON:-python3}"     # use another python with:  PYTHON=python3.12 ./build.sh

case "$(uname -s)" in
  Linux)  PLATFORM="linux" ;;
  Darwin) PLATFORM="mac" ;;
  *) echo "This script is for Linux and macOS. On Windows use build.bat."; exit 1 ;;
esac

echo "== Ymir Macro build ($PLATFORM) =="

# ---------- checks ----------
if [ ! -f "$ENTRY" ]; then
  echo "ERROR: $ENTRY not found. Run this script from the folder that has $ENTRY in it."
  exit 1
fi
if ! command -v "$PY" >/dev/null 2>&1; then
  echo "ERROR: $PY not found. Install Python 3 first."
  [ "$PLATFORM" = "mac" ] && echo "       macOS:  brew install python python-tk   (or the installer from python.org)"
  [ "$PLATFORM" = "linux" ] && echo "       Linux:  sudo apt install python3 python3-venv python3-tk"
  exit 1
fi
if ! "$PY" -c "import tkinter" >/dev/null 2>&1; then
  echo "ERROR: this Python has no tkinter (the macro window needs it)."
  if [ "$PLATFORM" = "mac" ]; then
    echo "       macOS:  brew install python-tk   (or use the python.org installer)"
  else
    echo "       Debian/Ubuntu:  sudo apt install python3-tk"
    echo "       Fedora:         sudo dnf install python3-tkinter"
    echo "       Arch:           sudo pacman -S tk"
  fi
  exit 1
fi
if ! "$PY" -c "import venv" >/dev/null 2>&1; then
  echo "ERROR: python venv is missing.   Debian/Ubuntu:  sudo apt install python3-venv"
  exit 1
fi

# ---------- private environment + packages ----------
if [ ! -d "$VENV" ]; then
  echo "-- creating the build environment ($VENV)"
  "$PY" -m venv "$VENV"
fi
# shellcheck disable=SC1091
source "$VENV/bin/activate"

echo "-- installing / updating the packages"
python -m pip install --quiet --upgrade pip
# opencv-python-headless: the macro never opens an OpenCV window, and this one needs no libGL on Linux.
# pyautogui sends the key presses and mouse clicks, pynput listens to the hotkeys (F6 / F7 / F8).
python -m pip install --quiet --upgrade pyinstaller mss opencv-python-headless numpy pyautogui pynput

# ---------- files that go inside the program ----------
DATA=()
add_data() {    # $1 = file or folder next to this script, $2 = where it goes inside the program
  if [ -e "$1" ]; then
    DATA+=(--add-data "$1:$2")
    echo "   + $1"
  else
    echo "   - $1 not found, skipped"
  fi
}
echo "-- bundling"
add_data change.md .
add_data image image
add_data guides guides

# ---------- build ----------
OPTS=(--noconfirm --clean --name "$NAME")
if [ "$PLATFORM" = "mac" ]; then
  # a proper .app (no terminal window). onedir is what PyInstaller recommends for .app bundles.
  OPTS+=(--windowed --onedir --osx-bundle-identifier "com.ymir.macro")
  OPTS+=(--hidden-import pynput.keyboard._darwin --hidden-import pynput.mouse._darwin)
  [ -f "ymir.icns" ] && OPTS+=(--icon "ymir.icns")
else
  OPTS+=(--onefile)
  OPTS+=(--hidden-import pynput.keyboard._xorg --hidden-import pynput.mouse._xorg)
fi

echo "-- building (this takes a minute)"
# ${DATA[@]+...}: keeps old bash (macOS ships 3.2) happy when nothing was bundled
pyinstaller "${OPTS[@]}" ${DATA[@]+"${DATA[@]}"} "$ENTRY"

# ---------- after the build ----------
echo
if [ "$PLATFORM" = "mac" ]; then
  APP="dist/$NAME.app"
  # ad-hoc signature: without any signature Apple Silicon Macs refuse to start the app
  codesign --force --deep --sign - "$APP" >/dev/null 2>&1 || echo "(codesign skipped)"
  ditto -c -k --sequesterRsrc --keepParent "$APP" "dist/$NAME-mac.zip"
  echo "DONE:  $APP   (and dist/$NAME-mac.zip)"
  echo
  echo "First start on macOS - allow the app in System Settings > Privacy & Security:"
  echo "   Screen Recording, Accessibility and Input Monitoring"
  echo "If macOS says the app is damaged (it was downloaded):  xattr -cr \"$APP\""
else
  chmod +x "dist/$NAME"
  echo "DONE:  dist/$NAME"
  echo
  echo "Run it with:  ./dist/$NAME"
  echo "Needs an X11 session (screen capture + global hotkeys do not work under Wayland):"
  echo "   pick \"... on Xorg\" on the login screen if the screen stays black or the hotkeys do nothing."
fi
