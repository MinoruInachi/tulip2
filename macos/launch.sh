#!/bin/sh
# Tulip 2's bundle executable.
#
# The app is a MicroPython binary plus a tree of .py — nothing is frozen
# into the desktop build — so something has to point MICROPYPATH at the
# copy inside Resources before starting tulip mode. A shell script is a
# legal CFBundleExecutable and is the smallest thing that can.
#
# Launched from Finder the working directory is /, which does not matter:
# fs.py chdirs into the user's own directory (~/.local/share/tulipcc2) at
# boot, and every path below is absolute.
#
# Anything already in the environment wins, so
#   SURF_NATIVE=1 open -a "Tulip 2"      (via launchctl setenv)
# and running this script straight from a terminal both behave.
here=$(cd "$(dirname "$0")" && pwd)
res="$here/../Resources"
lib="$res/lib"

# `.frozen` first, then ours before surfer's: surfer ships a tulip.py of
# its own and this one has to win.
MICROPYPATH=".frozen:$lib/amy:$lib/python:$lib/apps:$lib/gen:$lib/examples"
export MICROPYPATH

# Which bundle this process came out of, for settings' Update tab: the
# in-app upgrade swaps THIS directory, and its absence is how update.py
# tells a `make run` checkout (git updates that) from the .app.
# `make run` sets TULIP_DEV: it launches build/Tulip 2.app out of a
# checkout, which git updates, and the Update tab must not offer to swap
# that bundle for a download.
if [ -z "$TULIP_DEV" ]; then
    TULIP_APP_DIR="$(cd "$here/../.." && pwd)"
    export TULIP_APP_DIR
fi

# `-c 'import tulip'`, not the path to tulip.py: run as a SCRIPT the file
# is __main__ and the name `tulip` stays free, so amy's C-API resolver
# (which does `import tulip` looking for tulipcc's C module) re-executes
# it and boots a second Tulip on top of the first. Importing it by name
# is what `make run`, the device and the web build all do.
#
# `-X heapsize=64m`: the unix port's default GC heap is 2 MiB, FIXED,
# while the device auto-grows into PSRAM and the web page passes 64 MiB
# — an unflagged mac Tulip is the smallest-heap Tulip by thirty times,
# and a World upload died tarring a folder in it. Keep in step with
# MPY_HEAP in the Makefile.
exec "$here/micropython" -X heapsize=64m -c 'import tulip' "$@"
