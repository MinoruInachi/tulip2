#!/bin/sh
# Build the Linux AppImage in Docker, from a copy of this tree.
#   sh linux/build-in-docker.sh [amd64|arm64]     (make linux-appimage)
#
# A COPY because the container's build writes micropython/ports/unix/
# build-standard and surfer/build -- the same directories this machine's
# own desktop build uses, which a Linux object must never be linked into.
# build_info.py is generated HERE, where the git history is, and carried
# in: the copy has no .git, and a build that cannot name its version is
# the release bug that fetch-depth: 0 exists to prevent.
set -e
ARCH=${1:-amd64}
cd "$(dirname "$0")/.."
SRC=build/linux-src-$ARCH
mkdir -p "$SRC"
rsync -a --delete \
    --exclude='.git' --exclude='/build/' --exclude='/.claude/' \
    --exclude='/ios/' --exclude='micropython/ports/esp32/' \
    --exclude='micropython/ports/*/build*' --exclude='surfer/build/' \
    --exclude='__pycache__' --exclude='/tools/timebandit/' \
    ./ "$SRC/"
mkdir -p "$SRC/build/gen"
cp build/gen/build_info.py "$SRC/build/gen/"      # gen_build_info keeps it

docker build -q --platform "linux/$ARCH" -t "tulip2-linux:$ARCH" linux >/dev/null
# COPIED IN AND OUT, NEVER BIND-MOUNTED. CI's checkout deletes build/ and
# makes it again every run, and Docker Desktop's file sharing went on
# serving the OLD one: every mount under it failed with "error while
# creating mount source path ... no such file or directory" on a folder
# that was there (2026-12-21, until the VM restarts). docker cp goes
# through the daemon and has no shared folder to go stale.
C=$(docker create --platform "linux/$ARCH" -w /w "tulip2-linux:$ARCH" \
    make appimage)
trap 'docker rm -f "$C" >/dev/null' EXIT
docker cp "$SRC/." "$C:/w" >/dev/null
docker start -a "$C"
rm -rf "$SRC/build/appimage"
docker cp "$C:/w/build/appimage" "$SRC/build/appimage" >/dev/null
mkdir -p build/appimage
cp "$SRC"/build/appimage/Tulip_2-*.AppImage build/appimage/
ls -la build/appimage/Tulip_2-*.AppImage
