#!/bin/sh
# Build Tulip 2 for Windows in Docker, from a copy of this tree (the
# reason is linux/build-in-docker.sh's: the container's objects must not
# land where this machine's own desktop build lives).
set -e
cd "$(dirname "$0")/.."
SRC=build/windows-src
mkdir -p "$SRC"
rsync -a --delete \
    --exclude='.git' --exclude='/build/' --exclude='/.claude/' \
    --exclude='/ios/' --exclude='micropython/ports/esp32/' \
    --exclude='micropython/ports/*/build*' --exclude='surfer/build/' \
    --exclude='__pycache__' --exclude='/tools/timebandit/' \
    ./ "$SRC/"
mkdir -p "$SRC/build/gen"
cp build/gen/build_info.py "$SRC/build/gen/"      # gen_build_info keeps it
# the SDL2 package, if this machine already has it
[ -d build/windows ] && mkdir -p "$SRC/build/windows" && \
    cp -R build/windows/SDL2-* "$SRC/build/windows/" 2>/dev/null || true
docker build -q -t tulip2-windows windows >/dev/null
# copied in and out, never bind-mounted: linux/build-in-docker.sh says why
C=$(docker create -w /w tulip2-windows sh windows/build.sh)
trap 'docker rm -f "$C" >/dev/null' EXIT
docker cp "$SRC/." "$C:/w" >/dev/null
docker start -a "$C"
rm -rf "$SRC/build/windows"
docker cp "$C:/w/build/windows" "$SRC/build/windows" >/dev/null
mkdir -p build/windows
cp -R "$SRC/build/windows/SDL2-"* build/windows/ 2>/dev/null || true
cp "$SRC/build/windows/Tulip-2-windows.zip" build/windows/
ls -la build/windows/Tulip-2-windows.zip
